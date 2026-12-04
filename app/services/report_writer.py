"""The writer: Claude writes the words around the numbers the code built, and the validator checks
every number in them.

Per block: what we do, why (with the idea's origin), what it means, pitfall, next. Around the
steps: the history paragraph, the moat and management narratives, the summary, the paragraph on the
assumptions that move the result, the practice questions and the glossary.

The flow is: one call -> check every field's numbers -> one retry for the fields that failed ->
whatever still fails is kept but marked unverified. The code-built parts (formula, substitution,
result, tables) are never touched.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from app.clients.llm.agent_model import AgentModel, ModelTurn
from app.core.exceptions import UpstreamProviderError
from app.services.ai_cost import CostTracker
from app.services.ai_json import extract_json
from app.services.config_models import (
    ValuationAiConfig,
    ValuationHistoryConfig,
    ValuationModelConfig,
)
from app.services.report_doc import Block, Report, Step
from app.services.report_opening import compose_bottom_line, disclosure_text, main_risk_default
from app.services.report_prompts import WRITER_FIX, WRITER_SYSTEM
from app.services.report_validator import NumberChecker, collect_provided

logger = logging.getLogger(__name__)

STAGE = "writer"
BLOCK_FIELDS = ("what_we_do", "why", "what_it_means", "pitfall", "next")
# The opening's model-written phrases (the rest of the opening is code).
OPENING_FIELDS = (
    "graham_phrase",
    "main_risk",
    "what_company_does",
    "whats_special",
    "unusual_event",
    "disclosure_relation",
)
MIN_GLOSSARY_TERMS = 5


@dataclass
class WriterOutcome:
    fields_written: int = 0
    unverified: dict[str, list[str]] = field(default_factory=dict)  # field -> numbers not found
    retried: int = 0
    notes: list[str] = field(default_factory=list)


# --- what the model is shown -------------------------------------------------------------------


def _rounded(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {k: _rounded(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_rounded(v) for v in value]
    return value


def _table(t: Any) -> dict[str, Any]:
    return {"title": t.title, "header": t.header, "rows": t.rows, "note": t.note}


def _block(b: Block) -> dict[str, Any]:
    return {
        "id": b.id,
        "title": b.title,
        "formula": b.formula,
        "substitution": b.substitution,
        "headline": b.headline,
        "results": _rounded(b.results),
        "tables": [_table(t) for t in b.tables],
        "bullets": b.bullets,
    }


def writer_data(
    report: Report,
    research: dict[str, Any],
    plan_summary: dict[str, Any],
    moat_summary: dict[str, Any],
) -> dict[str, Any]:
    return {
        "company": f"{report.company_name} ({report.ticker})",
        "as_of": report.as_of.isoformat(),
        "bottom_line": report.opening.bottom_line,
        # what the opening is composed from; the code puts your phrases into it
        "opening_facts": {
            "numbers": report.opening.numbers,
            "step_0": report.opening.screen,
            "disclosure_required": report.opening.disclosure is not None,
        },
        "steps": [
            {
                "id": s.id,
                "title": s.title,
                "blocks": [_block(b) for b in s.blocks],
                "tables": [_table(t) for t in s.tables],
                "bullets": s.bullets,
            }
            for s in report.steps
        ],
        "assumption_changes_by_the_model": plan_summary,
        "moat": moat_summary,
        "research": {
            "business": research.get("business"),
            "risks": research.get("risks"),
            "moat": research.get("moat"),
            "unusual_event": research.get("unusual_event"),
        },
        "glossary_terms_available": [t for t, _ in report.glossary],
        "block_ids": [b.id for s in report.steps for b in s.blocks],
    }


def provided_numbers(
    report: Report,
    research: dict[str, Any],
    plan_summary: dict[str, Any],
    model: ValuationModelConfig,
    history: ValuationHistoryConfig,
) -> list[float]:
    """Every number the text may use: the report's own, the research's, the model's adjustments
    and the configured thresholds the report quotes."""
    return collect_provided(
        [
            report.opening,
            report.steps,
            report.notes,
            research,
            plan_summary,
            model.model_dump(exclude={"blocks", "glossary"}),
            history.model_dump(exclude={"metrics", "blocks"}),
        ]
    )


# --- reading and checking the reply ------------------------------------------------------------


def flatten_fields(raw: dict[str, Any]) -> dict[str, str]:
    """The reply as {field name: text}, so each field is checked and retried on its own."""
    out: dict[str, str] = {}
    blocks = raw.get("blocks")
    if isinstance(blocks, dict):
        for id, fields in blocks.items():
            if isinstance(fields, dict):
                for name in BLOCK_FIELDS:
                    text = fields.get(name)
                    if isinstance(text, str) and text.strip():
                        out[f"blocks.{id}.{name}"] = text.strip()
    opening = raw.get("opening")
    if isinstance(opening, dict):
        for name in OPENING_FIELDS:
            text = opening.get(name)
            if isinstance(text, str) and text.strip():
                out[f"opening.{name}"] = text.strip()
    for name in (
        "history_paragraph",
        "moat_narrative",
        "management_narrative",
        "summary_paragraph",
        "assumptions_that_move",
    ):
        text = raw.get(name)
        if isinstance(text, str) and text.strip():
            out[name] = text.strip()
    questions = raw.get("practice_questions")
    if isinstance(questions, list):
        for i, q in enumerate(questions[:3]):
            if isinstance(q, str) and q.strip():
                out[f"practice_questions.{i}"] = q.strip()
    glossary = raw.get("glossary")
    if isinstance(glossary, list):
        for i, entry in enumerate(glossary):
            if (
                isinstance(entry, list | tuple)
                and len(entry) == 2
                and all(isinstance(x, str) and x.strip() for x in entry)
            ):
                out[f"glossary.{i}"] = f"{entry[0].strip()}\t{entry[1].strip()}"
    return out


def _unverified_marker(bad: list[str]) -> str:
    return f" [unverified: numbers not found in the data: {', '.join(bad)}]"


# --- applying it to the report -----------------------------------------------------------------


def _step(report: Report, id: str) -> Step | None:
    return next((s for s in report.steps if s.id == id), None)


def apply_fields(
    report: Report,
    fields: dict[str, str],
    unverified: dict[str, list[str]],
    model: ValuationModelConfig,
) -> int:
    """Write the fields into the report. A field with unmatched numbers is kept, marked."""

    def text(key: str) -> str:
        return fields[key] + (_unverified_marker(unverified[key]) if key in unverified else "")

    written = _apply_opening(report, fields, unverified, model)
    blocks = {b.id: (s, b) for s in report.steps for b in s.blocks}
    for key in fields:
        if not key.startswith("blocks."):
            continue
        # a block id may hold a dot (2.1), so the key is split from the right: blocks.2.1.why
        head, name = key.rsplit(".", 1)
        id = head[len("blocks.") :]
        if id not in blocks or name not in BLOCK_FIELDS:
            continue
        step, block = blocks[id]
        value = text(key)
        if name == "what_we_do":
            block.what_we_do = value
        elif name == "why":
            block.why = value
        elif name == "what_it_means":
            block.what_it_means = value
        elif name == "pitfall":
            block.pitfall = value
        elif name == "next":
            block.transition = value
            if len(step.blocks) == 1 and step.id != "11":
                step.transition = value
        written += 1

    for key, target in (
        ("history_paragraph", "2"),
        ("moat_narrative", "8"),
        ("management_narrative", "9"),
        ("summary_paragraph", "11"),
    ):
        paragraph_step = _step(report, target)
        if key in fields and paragraph_step is not None:
            paragraph_step.paragraph = text(key)
            written += 1

    step11 = _step(report, "11")
    if step11 is not None:
        if "assumptions_that_move" in fields and step11.blocks and step11.blocks[0].tables:
            step11.blocks[0].tables[0].note = text("assumptions_that_move")
            written += 1
        questions = [text(k) for k in sorted(fields) if k.startswith("practice_questions.")]
        if questions and step11.blocks:
            block = step11.blocks[0]
            kept = [
                b
                for b in block.bullets
                if b != "Practice questions:"
                and not re.match(r"^\d+\. ", b)
                and b != model.summary.invite
            ]
            block.bullets = [
                *kept,
                "Practice questions:",
                *[f"{n}. {q}" for n, q in enumerate(questions, 1)],
                model.summary.invite,
            ]
            block.results["practice_answers"] = []  # the reference answers were for other questions
            written += len(questions)

    terms: list[tuple[str, str]] = []
    for key in sorted((k for k in fields if k.startswith("glossary.")), key=_index):
        if key in unverified:
            continue  # a definition with a stray number is dropped, not published marked
        term, _, definition = fields[key].partition("\t")
        terms.append((term, definition))
    if len(terms) >= MIN_GLOSSARY_TERMS:
        report.glossary = terms
        written += len(terms)
    return written


def _apply_opening(
    report: Report,
    fields: dict[str, str],
    unverified: dict[str, list[str]],
    model: ValuationModelConfig,
) -> int:
    """Put the model's phrases into the opening and recompose the bottom line from them.

    The bottom line and the disclosure are sentences built around numbers, so a phrase that carries
    a number the data does not have is not used (the plain default stays) instead of being
    published marked. The company lines are standalone text and are marked like any other field."""
    op = report.opening
    written = 0

    def usable(name: str) -> str | None:
        key = f"opening.{name}"
        return fields[key] if key in fields and key not in unverified else None

    def marked(name: str) -> str | None:
        key = f"opening.{name}"
        if key not in fields:
            return None
        return fields[key] + (_unverified_marker(unverified[key]) if key in unverified else "")

    for name, attribute in (
        ("what_company_does", "about"),
        ("whats_special", "special"),
        ("unusual_event", "unusual_event"),
    ):
        value = marked(name)
        if value is not None:
            setattr(op, attribute, value)
            written += 1
    graham, risk = usable("graham_phrase"), usable("main_risk")
    if (graham or risk) and op.numbers:
        op.bottom_line = compose_bottom_line(
            report.company_name,
            op.numbers,
            model,
            graham=graham,
            main_risk=risk,
            default_risk=main_risk_default(op.numbers),
        )
        written += (graham is not None) + (risk is not None)
    relation = usable("disclosure_relation")
    if relation and op.disclosure is not None:
        op.disclosure = disclosure_text(report.ticker, report.company_name, model, relation)
        written += 1
    return written


def _index(key: str) -> int:
    return int(key.rsplit(".", 1)[1])


# --- the call ----------------------------------------------------------------------------------


def _data_message(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "role": "user",
        "content": [
            {
                "type": "text",
                "text": (
                    "Write the text for this report. The data (JSON):\n"
                    + json.dumps(data, default=str, ensure_ascii=False)
                ),
                "cache_control": {"type": "ephemeral"},
            }
        ],
    }


async def write_report(
    llm: AgentModel,
    cost: CostTracker,
    config: ValuationAiConfig,
    report: Report,
    research: dict[str, Any],
    plan_summary: dict[str, Any],
    moat_summary: dict[str, Any],
    model: ValuationModelConfig,
    history: ValuationHistoryConfig,
) -> WriterOutcome:
    outcome = WriterOutcome()
    data = writer_data(report, research, plan_summary, moat_summary)
    checker = NumberChecker(
        provided_numbers(report, research, plan_summary, model, history), config.validator
    )
    system = [{"type": "text", "text": WRITER_SYSTEM, "cache_control": {"type": "ephemeral"}}]
    messages: list[dict[str, Any]] = [_data_message(data)]

    first = await llm.turn(system, messages, None, config.limits.writer_max_tokens)
    cost.add(STAGE, first.usage)
    try:
        fields = flatten_fields(extract_json(first.text))
    except (ValueError, UpstreamProviderError) as exc:
        outcome.notes.append(f"The writer's reply could not be read ({exc}); no text was added.")
        return outcome

    bad = {k: b for k, v in fields.items() if (b := checker.unmatched(_check_text(k, v)))}
    if bad:
        outcome.retried = len(bad)
        fields, bad = await _retry(
            llm, cost, config, system, messages, first, fields, bad, checker, outcome
        )
    outcome.unverified = bad
    outcome.fields_written = apply_fields(report, fields, bad, model)
    return outcome


def _check_text(key: str, text: str) -> str:
    """What the validator reads: for a glossary entry the definition only (the term is a name)."""
    return text.partition("\t")[2] if key.startswith("glossary.") else text


async def _retry(
    llm: AgentModel,
    cost: CostTracker,
    config: ValuationAiConfig,
    system: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    first: ModelTurn,
    fields: dict[str, str],
    bad: dict[str, list[str]],
    checker: NumberChecker,
    outcome: WriterOutcome,
) -> tuple[dict[str, str], dict[str, list[str]]]:
    listing = json.dumps(
        {
            k: {"text": _check_text(k, fields[k]), "numbers_not_in_the_data": b}
            for k, b in bad.items()
        },
        ensure_ascii=False,
    )
    follow_up = [
        *messages,
        {"role": "assistant", "content": [{"type": "text", "text": first.text}]},
        {"role": "user", "content": [{"type": "text", "text": WRITER_FIX + listing}]},
    ]
    second = await llm.turn(system, follow_up, None, config.limits.writer_max_tokens)
    cost.add(STAGE + "_retry", second.usage)
    try:
        fixed = flatten_fields(extract_json(second.text))
    except (ValueError, UpstreamProviderError):
        outcome.notes.append("The writer's retry could not be read; the fields stay unverified.")
        return fields, bad
    merged = dict(fields)
    still_bad: dict[str, list[str]] = {}
    for key in bad:
        candidate = fixed.get(key)
        if candidate is None:
            still_bad[key] = bad[key]
            continue
        merged[key] = candidate
        remaining = checker.unmatched(_check_text(key, candidate))
        if remaining:
            still_bad[key] = remaining
    return merged, still_bad
