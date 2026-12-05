"""The Claude step's parts, one by one, all on the fake model: cost, 10-K passage search, the Claude
client (over a mocked HTTP transport), the research loop and its caps, the assumption gate, the
number check. No key, no network, no money."""

import asyncio
import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.llm.agent_model import (
    FakeAgentModel,
    ModelTurn,
    Usage,
    text_system,
    text_turn,
    tool_turn,
    with_rolling_cache_marker,
)
from app.clients.llm.claude_agent import ClaudeAgentModel
from app.clients.sec.fixture import FixtureSecClient
from app.core.exceptions import (
    BudgetExceededError,
    LlmNotConfiguredError,
    ResearchIncompleteError,
    UpstreamProviderError,
)
from app.schemas.research import Business, Moat, ResearchSubmission, Risk
from app.services.ai_cost import CostTracker, usage_cost
from app.services.config_loader import (
    load_valuation_ai_config,
    load_valuation_history_config,
    load_valuation_model_config,
)
from app.services.config_models import AiValidatorConfig
from app.services.report_ai_assumptions import validate_plan
from app.services.report_filing import (
    FilingPassages,
    MemoryStore,
    Passage,
    load_filing_passages,
    passages_from_html,
    query_terms,
)
from app.services.report_research import (
    Research,
    _submit_tool,
    load_cached,
    run_research,
    save_cached,
    validate_research,
)
from app.services.report_validator import NumberChecker, collect_provided, numbers_in
from app.services.valuation_assumptions import Override

AI = load_valuation_ai_config()
MODEL = load_valuation_model_config()
HISTORY = load_valuation_history_config()


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# --- cost --------------------------------------------------------------------------------------


def test_usage_cost_prices_every_kind_of_token_and_each_search() -> None:
    usage = Usage(
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_write_tokens=1_000_000,
        cache_read_tokens=1_000_000,
        web_searches=3,
    )
    # 2.00 + 10.00 + 2.50 + 0.10 + 3 * 0.01
    assert usage_cost(usage, AI.pricing) == pytest.approx(14.63)


def test_the_tracker_reports_each_call_and_aborts_past_the_cap() -> None:
    lines: list[str] = []
    tracker = CostTracker(AI.pricing, 1.00, lines.append)

    tracker.add("research", Usage(output_tokens=50_000))  # $0.50
    assert tracker.total_usd == pytest.approx(0.50)
    assert "research" in lines[0] and "running $0.5000 of $1.00" in lines[0]

    with pytest.raises(BudgetExceededError):
        tracker.add("writer", Usage(output_tokens=60_000))  # $0.60: total 1.10 > 1.00
    assert tracker.total_usd == pytest.approx(1.10)  # the call that crossed the cap is recorded
    assert tracker.summary_lines()[-1].startswith("Claude step total: $1.1000")


# --- the 10-K passages -------------------------------------------------------------------------

EMBEDDER = FakeEmbeddingProvider()


def _item_html() -> str:
    # three Items, a few paragraphs each; enough text that the Items are recognised as real
    def item(heading: str, topic: str) -> str:
        body = "".join(
            f"<p>{topic} paragraph {i}. "
            + "Filler words to make it long enough to count. " * 20
            + "</p>"
            for i in range(1, 4)
        )
        return f"<h2>{heading}</h2>{body}"

    return (
        "<html><body>"
        + item("Item 1. Business", "The company builds robots")
        + item("Item 1A. Risk Factors", "Tariffs could raise supplier prices")
        + item(
            "Item 7. Management's Discussion and Analysis", "Revenue increased because of volume"
        )
        + item("Item 8. Financial Statements", "Statements")
        + "</body></html>"
    )


def test_a_10k_is_chunked_into_labelled_passages_for_the_searchable_items_only() -> None:
    by_item, missing = passages_from_html(_item_html(), AI.filing)

    assert set(by_item) <= set(AI.filing.items)
    assert all(p.label.startswith(f"{p.item}.") for ps in by_item.values() for p in ps)
    labels = [p.label for ps in by_item.values() for p in ps]
    assert len(labels) == len(set(labels))  # a label points at exactly one passage
    assert set(by_item) | set(missing) == set(AI.filing.items)


def test_html_with_no_items_reports_every_item_missing() -> None:
    by_item, missing = passages_from_html(
        "<html><body><p>No items here.</p></body></html>", AI.filing
    )
    assert by_item == {} and missing == AI.filing.items


def _passages() -> FilingPassages:
    by_item, missing = passages_from_html(_item_html(), AI.filing)
    return FilingPassages(MemoryStore(by_item, EMBEDDER), EMBEDDER, missing=missing)


def test_search_returns_the_best_passages_and_only_they_become_citable() -> None:
    filing = _passages()
    assert filing.shown == set()

    found = filing.search("tariffs supplier prices", "1A", 2)

    assert len(found) == 2 and all(p.item == "1A" for p in found)
    assert "Tariffs" in found[0].text  # the keyword ranking puts the matching passage first
    assert filing.shown == {p.label for p in found}  # nothing else may be cited


def test_search_in_an_item_the_filing_lacks_returns_nothing() -> None:
    assert _passages().search("anything", "9", 3) == []


def test_query_terms_drop_filler_words() -> None:
    assert query_terms("What are the principal risks of the company?") == ["principal", "risks"]


def test_the_fixture_10k_is_downloaded_and_indexed() -> None:
    filing = run(load_filing_passages(FixtureSecClient(), "0001065059", AI.filing, EMBEDDER))
    assert filing.ref is not None and "in memory" in filing.origin
    assert set(AI.filing.items) - set(filing.missing)  # at least one Item has real content


# --- the client --------------------------------------------------------------------------------


def _claude(handler: Any) -> ClaudeAgentModel:
    return ClaudeAgentModel(AI, api_key="k", transport=httpx.MockTransport(handler))


def test_the_client_sends_cache_markers_tools_effort_and_reads_the_cache_usage() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "hi"}],
                "stop_reason": "end_turn",
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 20,
                    "cache_creation_input_tokens": 300,
                    "cache_read_input_tokens": 4000,
                    "server_tool_use": {"web_search_requests": 2},
                },
            },
        )

    tools = [{"name": "t", "input_schema": {"type": "object"}}]
    reply = run(
        _claude(handler).turn(
            text_system("sys"), [{"role": "user", "content": "q"}], tools, max_tokens=99
        )
    )

    body = seen[0]
    assert body["model"] == "claude-sonnet-5-5" and body["max_tokens"] == 99
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["tools"] == tools
    assert body["output_config"] == {"effort": AI.limits.effort}
    assert reply.text == "hi"
    assert reply.usage == Usage(10, 20, 300, 4000, 2)


def test_the_client_retries_a_transient_failure_but_not_a_client_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr("app.clients.llm.claude_agent.asyncio.sleep", no_sleep)
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(529, text="overloaded")
        return httpx.Response(200, json={"content": [], "stop_reason": "end_turn"})

    assert run(_claude(flaky).turn(text_system("s"), [])).stop_reason == "end_turn"
    assert calls["n"] == 2

    bad = _claude(lambda r: httpx.Response(400, text="nope"))
    with pytest.raises(UpstreamProviderError, match="400"):
        run(bad.turn(text_system("s"), []))


def test_the_client_surfaces_a_refusal_and_needs_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    refused = _claude(lambda r: httpx.Response(200, json={"content": [], "stop_reason": "refusal"}))
    with pytest.raises(UpstreamProviderError, match="declined"):
        run(refused.turn(text_system("s"), []))

    monkeypatch.setattr("app.clients.llm.claude_agent.settings.anthropic_api_key", None)
    with pytest.raises(LlmNotConfiguredError):
        ClaudeAgentModel(AI)


def test_the_cache_marker_moves_to_the_newest_block_only() -> None:
    messages = [
        {
            "role": "user",
            "content": [{"type": "text", "text": "a", "cache_control": {"type": "x"}}],
        },
        {"role": "assistant", "content": [{"type": "text", "text": "b"}]},
        {"role": "user", "content": [{"type": "text", "text": "c"}]},
    ]
    marked = with_rolling_cache_marker(messages)
    assert "cache_control" not in marked[0]["content"][0]
    assert marked[2]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" in messages[0]["content"][0]  # the input is not changed


# --- the research loop -------------------------------------------------------------------------


def _loop_filing(shown: bool = True) -> FilingPassages:
    """A tiny 10-K whose labels are known: 1.0, 1A.1 and 7.2. By default the model has already
    been shown all of them (so a test about something else can cite freely)."""
    by_item = {
        "1": [Passage("1.0", "1", "The company makes things.")],
        "1A": [Passage("1A.1", "1A", "Risk.")],
        "7": [Passage("7.2", "7", "Results.")],
    }
    filing = FilingPassages(MemoryStore(by_item, EMBEDDER), EMBEDDER)
    if shown:
        filing.shown = {"1.0", "1A.1", "7.2"}
    return filing


def good_submission(anomalies: list[str] | None = None) -> dict[str, Any]:
    risk = {
        "risk": "A risk",
        "evidence": "Evidence",
        "assumption_id": "A2",
        "stressed_value": 0.05,
        "reason": "Because.",
        "citation": "1A.1",
    }
    return {
        "business": {
            "what_it_does": "It makes things people buy.",
            "how_it_makes_money": "It sells them at a profit.",
            "citations": ["1A.1"],
        },
        "risks": [risk, risk, risk],
        "moat": {
            "rating": "narrow",
            "rating_reason": "x" * 80,
            "sources": [],
            "threats": [],
            "second_opinion": None,
        },
        "anomalies": [
            {"anomaly_id": a, "explanation": "e", "citation": "computed"} for a in anomalies or []
        ],
    }


def research_call(
    model: FakeAgentModel,
    cost: CostTracker | None = None,
    anomalies: list[str] | None = None,
    filing: FilingPassages | None = None,
) -> Research:
    return run(
        run_research(
            model,
            cost or CostTracker(AI.pricing, 2.0),
            AI,
            "TST",
            "Test Co",
            filing or _loop_filing(),
            '{"anomalies": []}',
            anomalies or [],
            ["cost advantage"],
            date(2026, 12, 3),
        )
    )


def test_the_loop_runs_the_tools_then_accepts_a_valid_submission() -> None:
    model = FakeAgentModel(
        [
            tool_turn(
                [
                    ("a", "search_filing", {"query": "risk", "item": "1A"}),
                    ("b", "search_filing", {"query": "risk", "item": "9"}),
                    ("c", "get_computed_results", {}),
                ]
            ),
            tool_turn([("d", "submit_research", good_submission())]),
        ]
    )

    research = research_call(model)

    assert research.turns == 2 and research.data["moat"]["rating"] == "narrow"
    answers = {
        b["tool_use_id"]: b
        for b in model.requests[1]["messages"][-1]["content"]
        if b["type"] == "tool_result"
    }
    assert answers["a"]["content"] == "[1A.1] Risk."
    assert answers["b"]["is_error"] is True  # an Item that is not there is an error, not a guess
    assert answers["c"]["content"] == '{"anomalies": []}'
    system_block = model.requests[0]["system"][0]
    assert system_block["cache_control"] == {"type": "ephemeral"}  # the system prompt is cached
    # the filing text rides in a message that carries the rolling cache marker
    assert model.requests[1]["messages"][-1]["content"][-1]["cache_control"]


def test_a_label_the_search_never_returned_cannot_be_cited() -> None:
    submission = good_submission()  # cites 1A.1, which exists but was never shown to the model
    model = FakeAgentModel(
        [
            tool_turn([("a", "submit_research", submission)]),
            tool_turn([("b", "search_filing", {"query": "risk", "item": "1A"})]),
            tool_turn([("c", "submit_research", submission)]),
        ]
    )

    research = research_call(model, filing=_loop_filing(shown=False))

    refused = model.requests[1]["messages"][-1]["content"][0]
    assert refused["is_error"] is True and "citation" in refused["content"]
    assert research.turns == 3  # accepted only after the passage had been shown


def test_a_bad_submission_is_sent_back_with_the_problems_and_can_be_fixed() -> None:
    bad = good_submission()
    bad["risks"] = bad["risks"][:2]
    bad["risks"][0] = {**bad["risks"][0], "citation": "made up"}
    model = FakeAgentModel(
        [
            tool_turn([("a", "submit_research", bad)]),
            tool_turn([("b", "submit_research", good_submission())]),
        ]
    )

    research = research_call(model)

    answer = model.requests[1]["messages"][-1]["content"][0]
    assert answer["is_error"] is True
    assert "3 to 5 entries" in answer["content"] and "citation" in answer["content"]
    assert research.turns == 2


# The GOOGL failure: the model sent a nested object as text and the validator raised instead of
# sending a problem back. Each wrong shape below must come back as a problem, never an exception.
WRONG_SHAPES = [
    ("moat", "The moat is wide because of CUDA."),
    ("business", "It makes chips and sells them."),
    ("risks", {"risk": "one risk, not a list"}),
    ("risks", ["a risk written as text"] * 3),
    ("anomalies", ["explained in text"]),
    ("unusual_event", "something happened"),
]


@pytest.mark.parametrize(("field", "value"), WRONG_SHAPES)
def test_a_field_of_the_wrong_type_is_a_problem_not_an_exception(field: str, value: Any) -> None:
    data = good_submission()
    data[field] = value

    problems = validate_research(data, {"1.1", "1A.1"}, set(), [])

    assert problems and any(p.startswith(field) for p in problems)


def test_nested_fields_of_the_wrong_type_name_their_path() -> None:
    data = good_submission()
    data["moat"]["second_opinion"] = "Morningstar says narrow"
    data["moat"]["rating"] = "enormous"
    data["risks"][1]["stressed_value"] = "0.05"

    problems = validate_research(data, {"1.1", "1A.1"}, set(), [])

    joined = " ".join(problems)
    assert "moat.second_opinion" in joined and "moat.rating" in joined
    assert "risks.1.stressed_value" in joined


def test_the_loop_survives_wrong_shapes_and_ends_with_the_valid_answer() -> None:
    first = good_submission()
    first["moat"] = "A wide moat."
    second = good_submission()
    second["business"] = "It makes things."
    model = FakeAgentModel(
        [
            tool_turn([("a", "submit_research", first)]),
            tool_turn([("b", "submit_research", second)]),
            tool_turn([("c", "submit_research", good_submission())]),
        ]
    )

    research = research_call(model)

    assert research.turns == 3
    assert "moat" in model.requests[1]["messages"][-1]["content"][0]["content"]
    assert "business" in model.requests[2]["messages"][-1]["content"][0]["content"]
    assert research.data["moat"]["rating"] == "narrow"
    assert research.data["unusual_event"] is None  # every field is present after parsing


def test_an_unexpected_error_while_checking_goes_back_to_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}
    real = validate_research

    def flaky(*args: Any, **kwargs: Any) -> list[str]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")
        return real(*args, **kwargs)

    monkeypatch.setattr("app.services.report_research.validate_research", flaky)
    model = FakeAgentModel(
        [
            tool_turn([("a", "submit_research", good_submission())]),
            tool_turn([("b", "submit_research", good_submission())]),
        ]
    )

    research = research_call(model)

    assert "RuntimeError" in model.requests[1]["messages"][-1]["content"][0]["content"]
    assert research.turns == 2


def test_a_cache_file_of_the_wrong_shape_is_ignored(tmp_path: Path) -> None:
    config = AI.model_copy(update={"research_cache_dir": str(tmp_path)})
    broken = good_submission()
    broken["moat"] = "text"
    save_cached(config, "TST", date(2026, 12, 3), Research(broken, [], 0, 1))

    assert load_cached(config, "TST", date(2026, 12, 3)) is None


def test_the_declared_tool_schema_and_the_pydantic_model_agree() -> None:
    tool = _submit_tool(["cost advantage"], [])
    declared = tool["input_schema"]["properties"]
    model_fields = ResearchSubmission.model_fields
    assert set(declared) == set(model_fields)
    for name, field in (("business", Business), ("moat", Moat)):
        assert set(declared[name]["properties"]) == set(field.model_fields)
    risk = declared["risks"]["items"]
    assert set(risk["properties"]) == set(Risk.model_fields)
    # what the tool demands, the model must at least know; the model may be more lenient
    # (`anomalies` is demanded of the model but defaults to none, as the old validator allowed)
    required = tool["input_schema"]["required"]
    assert set(required) <= set(model_fields)
    assert {n for n, f in model_fields.items() if f.is_required()} <= set(required)


def test_the_turn_cap_ends_the_loop_with_an_error() -> None:
    model = FakeAgentModel(lambda request: text_turn("thinking out loud"))

    with pytest.raises(ResearchIncompleteError, match=f"after {AI.limits.max_turns} turn"):
        research_call(model)

    assert len(model.requests) == AI.limits.max_turns
    last = model.requests[-1]["messages"][-1]["content"]
    assert "last turn" in last[-1]["text"]  # the model is told to submit


def test_web_searches_are_capped_across_the_whole_loop() -> None:
    def search_turn() -> ModelTurn:
        searched = [{"type": "server_tool_use", "name": "web_search", "id": "s", "input": {}}]
        return ModelTurn(searched * 3, "tool_use", Usage(web_searches=3))

    model = FakeAgentModel(
        [
            search_turn(),  # 3 used: 5 left, 4 allowed per request
            search_turn(),  # 6 used: 2 left
            search_turn(),  # 9 used (the server went over): none left
            tool_turn([("z", "submit_research", good_submission())]),
        ]
    )
    # a pause_turn keeps the loop going without an answer; use text turns to move on instead
    research = research_call(model)

    def search_tool(request: dict[str, Any]) -> dict[str, Any] | None:
        return next((t for t in request["tools"] if t.get("name") == "web_search"), None)

    assert search_tool(model.requests[0])["max_uses"] == 4
    assert search_tool(model.requests[1])["max_uses"] == 4
    assert search_tool(model.requests[2])["max_uses"] == 2
    assert search_tool(model.requests[3]) is None  # the tool is gone once the cap is used
    assert research.searches == 9
    assert research.searches >= AI.limits.max_web_searches


def test_a_pause_turn_continues_without_an_answer() -> None:
    model = FakeAgentModel(
        [
            ModelTurn([{"type": "text", "text": "..."}], "pause_turn"),
            tool_turn([("a", "submit_research", good_submission())]),
        ]
    )
    research = research_call(model)
    assert research.turns == 2
    assert model.requests[1]["messages"][-1]["role"] == "assistant"


def test_the_loop_stops_when_the_money_runs_out() -> None:
    expensive = Usage(output_tokens=250_000)  # $2.50 at $10 per million
    model = FakeAgentModel([tool_turn([("a", "get_computed_results", {})], expensive)])
    cost = CostTracker(AI.pricing, 2.0)

    with pytest.raises(BudgetExceededError):
        research_call(model, cost)
    assert len(model.requests) == 1


def test_web_search_urls_become_valid_citations() -> None:
    results = {
        "type": "web_search_tool_result",
        "content": [{"type": "web_search_result", "url": "https://example.com/a"}],
    }
    submission = good_submission()
    submission["risks"][0]["citation"] = "https://example.com/a"
    model = FakeAgentModel(
        [
            ModelTurn([results], "tool_use", Usage(web_searches=1)),
            tool_turn([("a", "submit_research", submission)]),
        ]
    )
    research = research_call(model)
    assert research.urls == ["https://example.com/a"] and research.searches == 1


def test_validation_names_the_missing_anomaly_and_the_short_moat_reason() -> None:
    data = good_submission()
    data["moat"]["rating_reason"] = "short"
    problems = validate_research(data, {"1.1", "1A.1"}, set(), ["tax_benefit"])
    assert any("rating_reason" in p for p in problems)
    assert any("tax_benefit" in p for p in problems)


def test_research_is_stored_per_ticker_per_day(tmp_path: Path) -> None:
    config = AI.model_copy(update={"research_cache_dir": str(tmp_path)})
    research = Research(good_submission(), ["https://x"], 2, 5)

    assert load_cached(config, "tst", date(2026, 12, 3)) is None
    save_cached(config, "tst", date(2026, 12, 3), research)

    again = load_cached(config, "TST", date(2026, 12, 3))
    assert again is not None and again.cached and again.data == research.data
    assert load_cached(config, "TST", date(2026, 12, 4)) is None  # another day: not reused


# --- the assumption gate -----------------------------------------------------------------------


def test_the_gate_keeps_valid_changes_and_rejects_the_rest_with_a_note() -> None:
    reason = "Revenue has been flat for three years while margins fell."
    raw = {
        "adjustments": {
            "A2": {"value": 0.12, "reason": reason},  # in range: accepted
            "A4": {"value": 0.20, "reason": "short"},  # outside 7-14%, reason too short
            "A5": {
                "value": 30,
                "reason": "A software-like multiple if the autonomy business works.",
            },
            "A6": {"value": 1.0, "reason": "I would use fewer shares than the filing says."},
            "A3": {"value": 0.08},  # no reason at all
        },
        "bear": {"A1": {"value": 2.5, "reason": "The stricter cash-flow base after stock pay."}},
        "bull": {
            "A2": {"value": 0.4, "reason": "Robotaxi and Optimus succeed: 40% a year on purpose."}
        },
    }

    plan = validate_plan(raw, MODEL, {}, {})

    assert set(plan.adjustments) == {"A2", "A5"}  # A5 = 30 is outside 10-22 but has a reason
    assert plan.scenario_overrides["bear"]["A1"].value == 2.5
    assert plan.scenario_overrides["bull"]["A2"].value == 0.4  # outside the range, with a reason
    text = " ".join(plan.notes)
    assert "A4" in text and "A6" in text and "A3" in text


def test_what_the_user_fixed_is_never_replaced_by_the_model() -> None:
    raw = {
        "adjustments": {"A2": {"value": 0.10, "reason": "The model prefers ten percent growth."}},
        "bull": {"A5": {"value": 25, "reason": "A software-like business at the very top."}},
    }
    user = {"A2": Override(0.05, "The user's own view.")}
    user_scenarios = {"bull": {"A5": Override(20, "The user's own multiple.")}}

    plan = validate_plan(raw, MODEL, user, user_scenarios)

    assert plan.adjustments == {} and plan.scenario_overrides == {}
    assert sum("kept" in n for n in plan.notes) == 2


def test_a_hard_bound_is_never_crossed_even_with_a_reason() -> None:
    raw = {"adjustments": {"A1": {"value": -1.0, "reason": "A negative base, for a long reason."}}}
    plan = validate_plan(raw, MODEL, {}, {})
    assert plan.adjustments == {} and "never allowed" in plan.notes[0]


# --- the number check --------------------------------------------------------------------------

VALIDATOR = AiValidatorConfig(free_integer_max=20, year_min=1900, year_max=2100)


def checker(*data: Any) -> NumberChecker:
    return NumberChecker(collect_provided(list(data)), VALIDATOR)


def test_numbers_match_within_the_rounding_they_are_written_with() -> None:
    c = checker({"base": 49.81, "g": 0.4159, "share": 59.0, "cap": 1581.1, "mos": -703.08})

    assert c.unmatched("The base value is $49.81, or about 49.8, or roughly $50.") == []
    assert c.unmatched("The price assumes 41.6% growth, a fraction of 0.4159.") == []
    assert c.unmatched("A margin of safety of −703% means it fell 703.1%.") == []  # signs ignored
    assert c.unmatched("Market cap of $1.58 trillion.") == []  # billions to trillions
    assert c.unmatched("The base value is $52.") == ["$52"]
    assert c.unmatched("About 63.4% of the value.") == ["63.4%"]


def test_years_small_counts_ids_and_step_references_are_not_numbers() -> None:
    c = checker({"x": 1.234})
    text = (
        "In 2021 FCF fell in 3 of 10 years (Steps 3 and 7, Step 2.3). A1 and g2 feed r. "
        "Buffett's 1986 letter, Graham chapter 20, Q3."
    )
    assert c.unmatched(text) == []
    assert c.unmatched("It grew 737 times.") == ["737"]


def test_numbers_in_finds_the_tokens_and_their_decimals() -> None:
    found = [(t, d) for t, _, d, _ in numbers_in("From $1,234.50 to −5% and 7.")]
    assert found == [("$1,234.50", 2), ("−5%", 0), ("7", 0)]


def test_an_empty_text_block_is_not_sent_back_to_the_api() -> None:
    model = FakeAgentModel(
        [
            ModelTurn(
                [
                    {"type": "text", "text": " "},
                    {"type": "tool_use", "id": "a", "name": "get_computed_results", "input": {}},
                ],
                "tool_use",
            ),
            tool_turn([("b", "submit_research", good_submission())]),
        ]
    )
    research_call(model)
    assistant = model.requests[1]["messages"][1]["content"]
    assert [b["type"] for b in assistant] == ["tool_use"]


# --- web search problems are recorded, not hidden ----------------------------------------------


def _search_turn(result_content: Any) -> ModelTurn:
    blocks: list[dict[str, Any]] = [
        {"type": "server_tool_use", "id": "w1", "name": "web_search", "input": {"query": "q"}},
        {"type": "web_search_tool_result", "tool_use_id": "w1", "content": result_content},
        {"type": "tool_use", "id": "g", "name": "get_computed_results", "input": {}},
    ]
    return ModelTurn(blocks, "tool_use", Usage())


def test_a_web_search_error_code_is_kept_on_the_research() -> None:
    error = {"type": "web_search_tool_result_error", "error_code": "unavailable"}
    model = FakeAgentModel(
        [_search_turn(error), tool_turn([("s", "submit_research", good_submission())])]
    )

    research = research_call(model)

    assert research.search_errors == ["unavailable"] and research.searches == 1


def test_a_search_that_found_nothing_and_one_never_answered_are_both_recorded() -> None:
    unanswered = ModelTurn(
        [{"type": "server_tool_use", "id": "w2", "name": "web_search", "input": {}}],
        "tool_use",
        Usage(),
    )
    model = FakeAgentModel(
        [
            _search_turn([]),
            unanswered,
            tool_turn([("s", "submit_research", good_submission())]),
        ]
    )

    research = research_call(model)

    assert research.search_errors == ["empty", "no_result"]
