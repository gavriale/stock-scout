"""The research agent: a capped tool loop that reads the 10-K, the computed numbers and the web, and
hands back structured research (business, risks mapped to assumptions, moat, anomaly explanations).

The loop is written by hand, in plain Python, on the `AgentModel` interface: ask, run the tools the
model asked for, send the results back, repeat. Every cap is checked here and comes from config:
turns, web searches, and (in `CostTracker`) dollars. The result is stored per ticker per day.

Java/C# comparison: this is a `while` loop over a `ChatClient`, with the tools as plain functions in
a dict -- no framework. The framework version (LangGraph) is the app's separate agent.
"""

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.clients.llm.agent_model import (
    AgentModel,
    ModelTurn,
    text_system,
    with_rolling_cache_marker,
)
from app.core.exceptions import ResearchIncompleteError
from app.schemas.research import ResearchSubmission, problems_from
from app.services.ai_cost import CostTracker
from app.services.config_models import ValuationAiConfig
from app.services.history_anomalies import Anomaly
from app.services.report_filing import FilingPassages, format_passages
from app.services.report_prompts import RESEARCH_SYSTEM
from app.services.valuation_assumptions import units_for

logger = logging.getLogger(__name__)

ASSUMPTION_IDS = ("A1", "A2", "A3", "A4", "A5", "A6", "A7")
RATINGS = ("none", "narrow", "wide")
APPLIES = ("Yes", "Partly", "Weak", "No")
MIN_RATING_REASON_CHARS = 60
_LABEL = re.compile(r"\b(\d{1,2}[AB]?\.\d+)\b")
_URL = re.compile(r"https?://[^\s)\]>\"']+")

STAGE = "research"


@dataclass
class Research:
    data: dict[str, Any]
    urls: list[str] = field(default_factory=list)  # every URL a web search returned
    searches: int = 0
    turns: int = 0
    cached: bool = False
    # Why web searches returned nothing: the API's error codes (such as "unavailable"), "empty"
    # for a search that found nothing, "no_result" for one that never got an answer.
    search_errors: list[str] = field(default_factory=list)


# --- tools -------------------------------------------------------------------------------------


def _tool_definitions(
    config: ValuationAiConfig, searches_left: int, moat_sources: list[str], anomaly_ids: list[str]
) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = [
        {
            "name": "search_filing",
            "description": (
                "Search the company's latest 10-K for the passages that answer one question. "
                "Returns up to k passages from one Item, each starting with a label like [1A.14]; "
                "cite that label. Ask a specific question per call (what the company sells, a "
                "named risk, why revenue or margin moved, capital spending, liquidity)."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "A specific question or phrase."},
                    "item": {
                        "type": "string",
                        "enum": config.filing.items,
                        "description": "1 business, 1A risk factors, 7 MD&A.",
                    },
                    "k": {
                        "type": "integer",
                        "description": f"Passages to return (default {config.filing.default_k}, "
                        f"at most {config.filing.max_k}).",
                    },
                },
                "required": ["query", "item"],
            },
        },
        {
            "name": "get_computed_results",
            "description": (
                "The numbers computed by code for this company: history, rule-based assumptions, "
                "what the price implies, the anomalies found, the moat rule's proposal."
            ),
            "input_schema": {"type": "object", "properties": {}},
        },
    ]
    if searches_left > 0:
        tools.append(
            {
                "type": config.web_search_tool_type,
                "name": "web_search",
                "max_uses": min(config.limits.web_searches_per_request, searches_left),
            }
        )
    tools.append(_submit_tool(moat_sources, anomaly_ids))
    return tools


def _submit_tool(moat_sources: list[str], anomaly_ids: list[str]) -> dict[str, Any]:
    text = {"type": "string"}
    citations = {"type": "array", "items": text}
    return {
        "name": "submit_research",
        "description": "Submit the finished research. Call it once, when you are done.",
        "input_schema": {
            "type": "object",
            "properties": {
                "business": {
                    "type": "object",
                    "properties": {
                        "what_it_does": text,
                        "how_it_makes_money": text,
                        "citations": citations,
                    },
                    "required": ["what_it_does", "how_it_makes_money", "citations"],
                },
                "risks": {
                    "type": "array",
                    "description": "3 to 5 risks",
                    "items": {
                        "type": "object",
                        "properties": {
                            "risk": text,
                            "evidence": text,
                            "assumption_id": {"type": "string", "enum": list(ASSUMPTION_IDS)},
                            "stressed_value": {"type": "number"},
                            "reason": text,
                            "citation": text,
                        },
                        "required": [
                            "risk",
                            "evidence",
                            "assumption_id",
                            "stressed_value",
                            "reason",
                            "citation",
                        ],
                    },
                },
                "moat": {
                    "type": "object",
                    "properties": {
                        "rating": {"type": "string", "enum": list(RATINGS)},
                        "rating_reason": text,
                        "sources": {
                            "type": "array",
                            "description": "one entry per moat source: " + ", ".join(moat_sources),
                            "items": {
                                "type": "object",
                                "properties": {
                                    "source": text,
                                    "applies": {"type": "string", "enum": list(APPLIES)},
                                    "evidence": text,
                                },
                                "required": ["source", "applies", "evidence"],
                            },
                        },
                        "threats": {"type": "array", "items": text},
                        "second_opinion": {
                            "description": "an independent analyst's moat rating, or null",
                            "anyOf": [
                                {"type": "null"},
                                {
                                    "type": "object",
                                    "properties": {
                                        "name": text,
                                        "rating": text,
                                        "note": text,
                                        "citation": text,
                                    },
                                    "required": ["name", "rating", "note", "citation"],
                                },
                            ],
                        },
                    },
                    "required": ["rating", "rating_reason", "sources", "threats", "second_opinion"],
                },
                "unusual_event": {
                    "description": "a material recent event, or null",
                    "anyOf": [
                        {"type": "null"},
                        {
                            "type": "object",
                            "properties": {
                                "date": text,
                                "what_happened": text,
                                "market_reaction": text,
                                "citation": text,
                            },
                            "required": ["date", "what_happened", "market_reaction", "citation"],
                        },
                    ],
                },
                "anomalies": {
                    "type": "array",
                    "description": "one entry per anomaly id: " + ", ".join(anomaly_ids),
                    "items": {
                        "type": "object",
                        "properties": {
                            "anomaly_id": text,
                            "explanation": text,
                            "citation": text,
                        },
                        "required": ["anomaly_id", "explanation", "citation"],
                    },
                },
            },
            "required": ["business", "risks", "moat", "anomalies"],
        },
    }


# --- the numbers handed to the model ---------------------------------------------------------


def anomaly_payload(anomalies: list[Anomaly]) -> list[dict[str, Any]]:
    return [
        {"id": a.id, "title": a.title, "detail": a.detail, "handling": a.handling}
        for a in anomalies
    ]


def computed_results_json(
    history: Any, valuation: Any, moat_proposal: dict[str, Any], anomalies: list[Anomaly]
) -> str:
    """The `get_computed_results` answer: compact JSON from the computed history and valuation.
    `history` is a HistoryReport; `valuation` the rule-default Valuation."""
    columns = {
        c.label: {
            k: (None if v is None else round(v, 3))
            for k, v in {**c.inputs, **c.derived}.items()
            if k
            in {
                "revenue",
                "operating_margin_pct",
                "ocf",
                "capex",
                "fcf",
                "fcf_minus_sbc",
                "owner_earnings",
                "fcf_margin_pct",
                "roic_pct",
                "net_cash",
                "shares",
            }
        }
        for c in history.columns
    }
    ledger = {
        a.id: {"label": a.label, "value": a.value, "reason": a.reason}
        for a in valuation.ledger.items.values()
    }
    units = units_for(valuation.model)
    reverse = valuation.reverse
    payload = {
        "price": valuation.price,
        "market_cap_billion": valuation.market_cap,
        "units": history.units,
        "history_by_year": columns,
        "growth": [
            {"label": g.label, "value_pct": g.value_pct, "reason": g.reason} for g in history.growth
        ],
        # which model values this company, and what each assumption id means and is measured in
        "valuation_model": valuation.model,
        "why_this_model": valuation.model_reason,
        "assumption_definitions": {
            id: {"label": a.label, "unit": units.get(id)}
            for id, a in valuation.ledger.items.items()
        },
        "rule_default_assumptions": ledger,
        "base_value_per_share": valuation.base.value_per_share if valuation.base else None,
        "reverse_dcf_implied_growth": None
        if reverse is None or reverse.implied_growth is None
        else round(reverse.implied_growth, 4),
        "moat_rule": moat_proposal,
        "anomalies": anomaly_payload(anomalies),
    }
    return json.dumps(payload, default=str, ensure_ascii=False)


# --- validation of what the model submits ------------------------------------------------------


def validate_research(
    data: dict[str, Any],
    labels: set[str],
    urls: set[str],
    anomaly_ids: list[str],
) -> list[str]:
    """Problems with a submission, in words the model can act on. Empty means it is acceptable.

    Two layers. First the shape: `ResearchSubmission` checks every field's type, so a nested object
    that arrives as text is a problem to send back, not an exception. Then the meaning, on the typed
    object: are the citations real, are the assumption ids known, is the reasoning long enough."""
    try:
        sub = ResearchSubmission.model_validate(data)
    except ValidationError as exc:
        return problems_from(exc)

    problems: list[str] = []

    def cited(citation: str) -> bool:
        text = citation.strip()
        if text.lower().startswith("computed"):
            return True
        if any(label in labels for label in _LABEL.findall(text)):
            return True
        return any(found.rstrip(".,;") in urls for found in _URL.findall(text))

    for key in ("what_it_does", "how_it_makes_money"):
        if len(getattr(sub.business, key).strip()) < 20:
            problems.append(f"business.{key} is missing or too short.")
    if not any(cited(c) for c in sub.business.citations):
        problems.append("business.citations must include a paragraph label or a searched URL.")

    if not 3 <= len(sub.risks) <= 5:
        problems.append(f"risks must have 3 to 5 entries, not {len(sub.risks)}.")
    for i, r in enumerate(sub.risks, 1):
        if r.assumption_id not in ASSUMPTION_IDS:
            problems.append(f"risk {i}: assumption_id must be one of {', '.join(ASSUMPTION_IDS)}.")
        if not cited(r.citation):
            problems.append(
                f"risk {i}: citation must be a paragraph label shown to you, a URL one of your "
                "searches returned, or 'computed'."
            )

    if len(sub.moat.rating_reason.strip()) < MIN_RATING_REASON_CHARS:
        problems.append(
            f"moat.rating_reason needs at least {MIN_RATING_REASON_CHARS} characters of reasoning."
        )
    if sub.moat.second_opinion is not None and not cited(sub.moat.second_opinion.citation):
        problems.append(
            "moat.second_opinion needs a citation (a URL one of your searches returned)."
        )

    if sub.unusual_event is not None and not cited(sub.unusual_event.citation):
        problems.append("unusual_event needs a citation (a URL one of your searches returned).")

    explained = {a.anomaly_id for a in sub.anomalies}
    for anomaly_id in anomaly_ids:
        if anomaly_id not in explained:
            problems.append(f"anomalies: no explanation for '{anomaly_id}'.")
    return problems


def parse_submission(data: dict[str, Any]) -> dict[str, Any]:
    """An accepted submission as a plain dict with every field present (the shape the report
    builder reads). Call it only on data `validate_research` accepted."""
    return ResearchSubmission.model_validate(data).model_dump(mode="json")


# --- the loop ----------------------------------------------------------------------------------


def _sendable(content: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The assistant's blocks as they go back in the next request: unchanged, except that a text
    block with no text is dropped (the API rejects an empty one)."""
    kept = [
        b for b in content if not (b.get("type") == "text" and not str(b.get("text", "")).strip())
    ]
    return kept or [{"type": "text", "text": "(no text)"}]


def _urls_in(content: list[dict[str, Any]]) -> list[str]:
    found: list[str] = []
    for block in content:
        if block.get("type") == "web_search_tool_result" and isinstance(block.get("content"), list):
            found += [str(r["url"]) for r in block["content"] if r.get("url")]
    return found


def _block_summary(content: list[dict[str, Any]]) -> list[str]:
    """One short label per content block, for the log: what kinds of block a reply held, and for a
    web-search result how many results (or which error code) it carried."""
    labels: list[str] = []
    for b in content:
        kind = str(b.get("type"))
        if kind == "web_search_tool_result":
            c = b.get("content")
            if isinstance(c, list):
                kind += f"[{len(c)} results]"
            elif isinstance(c, dict):
                kind += f"[{c.get('error_code', c.get('type'))}]"
        elif kind in ("server_tool_use", "tool_use"):
            kind += f"[{b.get('name')}]"
        labels.append(kind)
    return labels


def _search_problems(turn: ModelTurn) -> list[str]:
    """What went wrong with the web searches in one reply, so a silent failure is visible."""
    calls = [
        b
        for b in turn.content
        if b.get("type") == "server_tool_use" and b.get("name") == "web_search"
    ]
    results = [b for b in turn.content if b.get("type") == "web_search_tool_result"]
    problems: list[str] = []
    for result in results:
        content = result.get("content")
        if isinstance(content, dict) and content.get("type") == "web_search_tool_result_error":
            problems.append(str(content.get("error_code", "unknown_error")))
        elif isinstance(content, list) and not content:
            problems.append("empty")
    if turn.stop_reason != "pause_turn" and len(calls) > len(results):
        problems += ["no_result"] * (len(calls) - len(results))
    return problems


def _searches_in(turn: ModelTurn) -> int:
    from_blocks = sum(
        1
        for b in turn.content
        if b.get("type") == "server_tool_use" and b.get("name") == "web_search"
    )
    return max(turn.usage.web_searches, from_blocks)


async def run_research(
    model: AgentModel,
    cost: CostTracker,
    config: ValuationAiConfig,
    ticker: str,
    company_name: str,
    filing: FilingPassages,
    computed_json: str,
    anomaly_ids: list[str],
    moat_sources: list[str],
    today: date | None = None,
) -> Research:
    limits = config.limits
    labels = filing.shown  # grows as searches return passages: only shown labels are citable
    urls: set[str] = set()
    used_searches = 0
    search_errors: list[str] = []
    submitted: dict[str, Any] | None = None
    system = text_system(RESEARCH_SYSTEM)
    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": (
                        f"Company: {company_name} ({ticker}). Today is "
                        f"{(today or date.today()).isoformat()}. Research it as instructed."
                    ),
                }
            ],
        }
    ]
    turns = 0
    for turns in range(1, limits.max_turns + 1):
        searches_left = max(limits.max_web_searches - used_searches, 0)
        tools = _tool_definitions(config, searches_left, moat_sources, anomaly_ids)
        reply = await model.turn(
            system, with_rolling_cache_marker(messages), tools, limits.research_max_tokens
        )
        cost.add(STAGE, reply.usage)
        logger.info(
            "research turn %d: stop=%s blocks=%s",
            turns,
            reply.stop_reason,
            _block_summary(reply.content),
        )
        used_searches += _searches_in(reply)
        search_errors += _search_problems(reply)
        urls.update(_urls_in(reply.content))
        messages.append({"role": "assistant", "content": _sendable(reply.content)})

        if reply.stop_reason == "pause_turn":  # a server tool needs more time: just continue
            continue
        results: list[dict[str, Any]] = []
        for call in reply.tool_uses:
            output, is_error = await run_in_threadpool(
                _run_tool, call, filing, computed_json, labels, urls, anomaly_ids, config
            )
            if call["name"] == "submit_research" and not is_error:
                submitted = parse_submission(call["input"])
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": call["id"],
                    "content": output,
                    **({"is_error": True} if is_error else {}),
                }
            )
        if submitted is not None:
            break
        content: list[dict[str, Any]] = list(results)
        hint = _hint(turns, limits.max_turns, searches_left, used_searches, limits.max_web_searches)
        if not results:
            hint = hint or "Call submit_research now with what you have."
        if hint:
            content.append({"type": "text", "text": hint})
        if not content:  # nothing to say and nothing to answer: ask for the submission
            content.append({"type": "text", "text": "Call submit_research now."})
        messages.append({"role": "user", "content": content})

    if submitted is None:
        raise ResearchIncompleteError(
            f"The research loop ended after {turns} turn(s) without a valid submission."
        )
    return Research(submitted, sorted(urls), used_searches, turns, search_errors=search_errors)


def _hint(turn: int, max_turns: int, searches_left: int, used: int, max_searches: int) -> str:
    if turn >= max_turns - 1:
        return "This is your last turn: call submit_research now with what you have."
    if turn >= max_turns - 3:
        return "Few turns remain: stop searching and call submit_research."
    if searches_left == 0 and used >= max_searches:
        return "The search limit is reached: call submit_research now."
    return ""


def _run_tool(
    call: dict[str, Any],
    filing: FilingPassages,
    computed_json: str,
    labels: set[str],
    urls: set[str],
    anomaly_ids: list[str],
    config: ValuationAiConfig,
) -> tuple[str, bool]:
    """Run one custom tool. Returns (output text, is_error). Server tools never come here."""
    name, args = call["name"], call.get("input") or {}
    if name == "search_filing":
        query, item = str(args.get("query", "")).strip(), str(args.get("item", ""))
        if not query:
            return "search_filing needs a query.", True
        if item not in config.filing.items or not filing.has_item(item):
            return f"Item {item} is not available for this filing.", True
        asked = args.get("k")
        k = asked if isinstance(asked, int) and asked > 0 else config.filing.default_k
        found = filing.search(query, item, min(k, config.filing.max_k))
        return (format_passages(found) if found else "No passage matched."), False
    if name == "get_computed_results":
        return computed_json, False
    if name == "submit_research":
        try:
            problems = validate_research(args, labels, urls, anomaly_ids)
        except Exception as exc:  # safety net: one bad answer must not end the whole build
            logger.exception("submit_research could not be checked; input=%.2000r", args)
            problems = [
                f"The submission could not be processed ({type(exc).__name__}). "
                "Resubmit it exactly in the declared format."
            ]
        if problems:
            return "Not accepted. Fix and call submit_research again:\n- " + "\n- ".join(
                problems
            ), True
        return "Accepted.", False
    return f"Unknown tool '{name}'.", True


# --- the daily cache ---------------------------------------------------------------------------


def cache_path(config: ValuationAiConfig, ticker: str, day: date) -> Path:
    return Path(config.research_cache_dir) / f"research-{ticker.upper()}-{day.isoformat()}.json"


def load_cached(config: ValuationAiConfig, ticker: str, day: date) -> Research | None:
    path = cache_path(config, ticker, day)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        ResearchSubmission.model_validate(raw["data"])  # a file of the wrong shape is not reused
        return Research(
            raw["data"], raw.get("urls", []), raw.get("searches", 0), raw.get("turns", 0), True
        )
    except (ValueError, KeyError, TypeError):  # ValidationError is a ValueError
        logger.warning("Ignoring unreadable research cache %s", path)
        return None


def save_cached(config: ValuationAiConfig, ticker: str, day: date, research: Research) -> None:
    path = cache_path(config, ticker, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(research), ensure_ascii=False, indent=1), encoding="utf-8")
