"""The whole Claude step on the TSLA golden data, with a fake model that makes the reference
report's judgment calls (A2 = 12%, a multiple of 16, a bull case of 40% growth and a
multiple of 25).
The computed numbers must come out as the reference's; the text is written by the fake, checked by
the number validator, and the dollars are metered."""

import asyncio
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from tests.unit.golden_payload import DATA, golden_payload

from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.llm.agent_model import ModelTurn, Usage, text_turn
from app.clients.llm.fake_agent import CannedAgentModel
from app.clients.market_data.prices import MonthlyClose, PriceData, Quote
from app.clients.sec.fixture import FixtureSecClient
from app.services.ai_cost import CostTracker
from app.services.config_loader import (
    load_valuation_ai_config,
    load_valuation_history_config,
    load_valuation_model_config,
)
from app.services.history_service import history_report, prepare_history
from app.services.report_builder import AiContext, UserInputs, build_report_ai
from app.services.report_doc import Report
from app.services.report_markdown import render_markdown, shorten
from app.services.valuation_assumptions import Override

HISTORY = load_valuation_history_config()
MODEL = load_valuation_model_config()
PRICE = 400.0
BULL_REASON = "Robotaxi and Optimus succeed: 40% a year for five years, on purpose."


class ReferenceModel(CannedAgentModel):
    """Canned research, the reference report's assumption choices, and a writer that uses real
    numbers, one wrong number it then fixes, and one wrong number it never fixes."""

    def __init__(self, bull_g1: float = 0.40) -> None:
        self.bull_g1 = bull_g1
        self.writer_calls = 0
        self.stages: list[str] = []

    async def turn(
        self, system: Any, messages: Any, tools: Any = None, max_tokens: int = 4096
    ) -> ModelTurn:
        stage = system[0]["text"].split("]")[0]
        self.stages.append(stage)
        if stage == "[stage:assumptions":
            plan = {
                "adjustments": {
                    "A2": {
                        "value": 0.12,
                        "reason": "FCF has fallen since 2022 and margins eroded.",
                    },
                    "A5": {
                        "value": 16,
                        "reason": "A narrow moat, plus the energy and software parts.",
                    },
                },
                "bear": {},
                "bull": {
                    "A2": {"value": self.bull_g1, "reason": BULL_REASON},
                    "A5": {
                        "value": 25,
                        "reason": "Software-like profitability if autonomy works out.",
                    },
                },
            }
            return text_turn(json.dumps(plan), Usage(input_tokens=5000, output_tokens=800))
        if stage == "[stage:writer":
            return self._write(messages)
        return await super().turn(system, messages, tools, max_tokens)

    def _write(self, messages: list[dict[str, Any]]) -> ModelTurn:
        self.writer_calls += 1
        usage = Usage(input_tokens=20000, output_tokens=6000, cache_read_tokens=1000)
        if len(messages) > 1:  # the retry: fix block 5, leave block 6 wrong
            fix = {
                "blocks": {
                    "5": {"what_it_means": "The price is 8.0x the base-case value."},
                    "6": {"pitfall": "Still wrong: 999.99% growth."},
                }
            }
            return text_turn(json.dumps(fix), usage)
        data = json.loads(messages[0]["content"][0]["text"].split("(JSON):\n")[1])
        blocks = {
            id: {
                "what_we_do": f"What step {id} does.",
                "why": "Graham, chapter 20, asks for this.",
                "what_it_means": "It means what the result says.",
                "pitfall": "It can mislead.",
                "next": "On to the next step.",
            }
            for id in data["block_ids"]
        }
        blocks["4"]["what_it_means"] = "The base value is $49.81 per share, as the DCF says."
        blocks["5"]["what_it_means"] = "The price is 12.3 times the value."  # wrong on purpose
        blocks["6"]["pitfall"] = "Wrong: 999.99% growth."  # wrong on purpose
        reply = {
            "blocks": blocks,
            "history_paragraph": "The history shows a business that grew fast and then stalled.",
            "moat_narrative": "A narrow moat supports a multiple of 16, not more.",
            "management_narrative": "Management raised cash and kept the balance sheet strong.",
            "summary_paragraph": "The price asks for far more than the base case.",
            "assumptions_that_move": "Growth and the cash-flow base matter most.",
            "practice_questions": ["What if growth halves?", "What if shares rise?"],
            "glossary": [[t, f"{t}, defined."] for t in data["glossary_terms_available"]],
        }
        return text_turn(json.dumps(reply), usage)


def build(
    tmp_path: Path,
    model: CannedAgentModel,
    user: UserInputs | None = None,
    budget: float = 2.0,
) -> tuple[Report, CostTracker]:
    price = PriceData(
        quote=Quote(PRICE, date(2026, 11, 27)),
        monthly=[MonthlyClose(date(2015, 12, 1), DATA["first_year_price_split_adjusted"])],
        splits=[],
        dividends=[],
        source="fixture",
    )
    context = prepare_history(golden_payload(), HISTORY)
    history = history_report("TSLA", "Tesla", context, HISTORY, price)
    config = load_valuation_ai_config().model_copy(update={"research_cache_dir": str(tmp_path)})
    cost = CostTracker(config.pricing, budget)
    ai = AiContext(
        model,
        cost,
        config,
        FixtureSecClient(),
        "0001065059",
        FakeEmbeddingProvider(),
        date(2026, 12, 3),
    )
    report = asyncio.run(
        build_report_ai(
            "TSLA",
            "Tesla",
            context,
            history,
            price,
            PRICE,
            price.quote.as_of,
            user or UserInputs(),
            HISTORY,
            MODEL,
            ai,
        )
    )
    return report, cost


def step(report: Report, id: str) -> Any:
    return next(s for s in report.steps if s.id == id)


@pytest.fixture(scope="module")
def result(tmp_path_factory: pytest.TempPathFactory) -> tuple[Report, CostTracker, ReferenceModel]:
    model = ReferenceModel()
    report, cost = build(tmp_path_factory.mktemp("cache"), model)
    return report, cost, model


def test_the_numbers_are_the_references_when_the_model_makes_the_references_choices(result) -> None:  # type: ignore[no-untyped-def]
    report, _, _ = result

    ledger = {row[0]: row for row in step(report, "3").blocks[0].tables[0].rows}
    assert ledger["A2"][2] == "12%" and ledger["A2"][4].startswith("model adjustment")
    assert ledger["A5"][2] == "16"
    assert ledger["A1"][2] == "6.702" and ledger["A4"][2] == "11%"

    assert step(report, "4").blocks[0].headline == "$49.81 per share"
    seven = step(report, "7").blocks[0].results
    assert seven["value_base"] == pytest.approx(49.81, abs=0.005)
    assert seven["value_bear"] == pytest.approx(17.70, abs=0.005)
    assert seven["value_bull"] == pytest.approx(315.06, abs=0.005)
    assert step(report, "6").blocks[0].results["implied_growth_pct"] == pytest.approx(
        41.59, abs=0.01
    )
    assert "model adjustment" in step(report, "3").blocks[
        0
    ].headline or "adjusted by the model" in (step(report, "3").blocks[0].headline or "")


def test_every_block_has_its_text_and_the_steps_their_paragraphs(result) -> None:  # type: ignore[no-untyped-def]
    report, _, _ = result
    for s in report.steps:
        for block in s.blocks:
            assert block.what_it_means, block.id
            assert block.pitfall and block.why and block.transition, block.id
    for step_id in ("2", "8", "9", "11"):
        assert step(report, step_id).paragraph, step_id
    bullets = step(report, "11").blocks[0].bullets
    assert "Practice questions:" in bullets and "1. What if growth halves?" in bullets
    assert (
        step(report, "7").blocks[0].tables[0].rows[0][0] == "Canned risk 1"
    )  # the research's risks


def test_numbers_are_checked_retried_once_and_the_still_wrong_one_is_marked(result) -> None:  # type: ignore[no-untyped-def]
    report, _, model = result

    assert (
        step(report, "4").blocks[0].what_it_means
        == "The base value is $49.81 per share, as the DCF says."
    )
    assert step(report, "5").blocks[0].what_it_means == "The price is 8.0x the base-case value."
    assert "[unverified" in step(report, "6").blocks[0].pitfall
    assert "999.99%" in step(report, "6").blocks[0].pitfall
    assert model.writer_calls == 2  # one call and exactly one retry
    assert any("blocks.6.pitfall" in n and "unverified" in n for n in report.notes)


def test_the_cost_is_metered_per_stage_and_written_into_the_notes(result) -> None:  # type: ignore[no-untyped-def]
    report, cost, model = result

    assert set(cost.stages) == {"research", "assumptions", "writer", "writer_retry"}
    assert cost.total_usd > 0
    assert any(n.startswith("research:") for n in report.notes)
    assert any(n.startswith("Claude step total:") for n in report.notes)
    assert "claude" in report.stages_built


def test_the_rendered_report_has_the_model_text_and_short_mode_drops_why_and_pitfall(
    result,
) -> None:  # type: ignore[no-untyped-def]
    report, _, _ = result

    full = render_markdown(report)
    assert "**What it means:** The base value is $49.81 per share" in full
    assert "Graham, chapter 20, asks for this." in full

    short = render_markdown(shorten(report))
    assert "asks for this" not in short and "It can mislead." not in short
    assert "The base value is $49.81 per share" in short


def test_a_second_run_the_same_day_reads_the_research_from_the_cache(tmp_path: Path) -> None:
    first = ReferenceModel()
    build(tmp_path, first)
    second = ReferenceModel()
    report, cost = build(tmp_path, second)

    assert "[stage:research" not in second.stages and "research" not in cost.stages
    assert any("stored copy" in n for n in report.notes)
    assert step(report, "7").blocks[0].results["value_bull"] == pytest.approx(315.06, abs=0.005)


def test_a_bull_case_below_the_base_is_dropped_and_said_so(tmp_path: Path) -> None:
    report, _ = build(tmp_path, ReferenceModel(bull_g1=0.0))

    assert any("not in order" in n for n in report.notes)
    seven = step(report, "7").blocks[0].results
    assert seven["value_bear"] <= seven["value_base"] <= seven["value_bull"]
    assert seven["value_bull"] < 100  # the rule's bull (15% growth), not the model's


def test_what_the_user_fixed_beats_the_model(tmp_path: Path) -> None:
    user = UserInputs(
        overrides={"A2": Override(0.10, "The user's own view of growth, for their own reasons.")},
        scenario_overrides={"bull": {"A2": Override(0.30, "The user's bull case, their reasons.")}},
    )
    report, _ = build(tmp_path, ReferenceModel(), user)

    ledger = {row[0]: row for row in step(report, "3").blocks[0].tables[0].rows}
    assert ledger["A2"][2] == "10%" and ledger["A2"][4].startswith("override")
    bull_g1 = step(report, "7").blocks[0].tables[1].rows[1][3]
    assert bull_g1.startswith("30%")


def test_the_run_stops_when_the_cap_is_passed_and_nothing_is_published(tmp_path: Path) -> None:
    from app.core.exceptions import BudgetExceededError

    with pytest.raises(BudgetExceededError):
        build(tmp_path, ReferenceModel(), budget=0.001)


def test_the_canned_provider_runs_the_whole_pipeline_with_no_unverified_text(
    tmp_path: Path,
) -> None:
    report, cost = build(tmp_path, CannedAgentModel())

    assert not any("[unverified" in line for line in render_markdown(report).splitlines())
    for s in report.steps:
        for block in s.blocks:
            assert block.what_it_means, block.id
    assert cost.total_usd > 0


def test_the_comparison_with_the_reference_finds_no_bug_and_catches_a_tampered_value(
    result,
) -> None:  # type: ignore[no-untyped-def]
    import dataclasses

    from app.scripts.compare_reference import compare

    report, _, _ = result
    doc = json.loads(json.dumps(dataclasses.asdict(report), default=str))

    rows = compare(doc)
    assert [r for r in rows if r[3] == "BUG"] == []
    by_item = {r[0]: r for r in rows}
    assert by_item["base value per share"][3] == "same"
    assert by_item["bull value per share"][3] == "same"
    assert by_item["reverse-DCF g %"][3] == "same"

    seven = next(s for s in doc["steps"] if s["id"] == "7")["blocks"][0]["results"]
    seven["value_base"] += 5  # an output that its own inputs do not give
    assert {r[0] for r in compare(doc) if r[3] == "BUG"} >= {"base value per share"}
