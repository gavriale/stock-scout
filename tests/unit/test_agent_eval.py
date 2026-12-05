from pathlib import Path

import yaml

from app.agent.eval import AgentEvalCase, AgentEvalFile, check_case
from app.agent.runner import AgentResult, ToolCall
from app.agent.trace import Trace


def result(tools: list[str], answer: str = "", status: str = "ok") -> AgentResult:
    return AgentResult(
        status=status,  # type: ignore[arg-type]
        answer=answer,
        model_calls=len(tools) + 1,
        tool_calls=[ToolCall(name=t, args={}, ok=True) for t in tools],
        trace=Trace("t"),
    )


def case(**fields: object) -> AgentEvalCase:
    return AgentEvalCase(question="q", **fields)  # type: ignore[arg-type]


def test_the_case_file_is_valid_and_uses_only_real_tool_names() -> None:
    parsed = AgentEvalFile.model_validate(
        yaml.safe_load(Path("data/eval/agent_questions.yaml").read_text(encoding="utf-8"))
    )
    tool_names = {
        "generate_brief",
        "get_valuation",
    }

    assert len(parsed.cases) >= 5
    for c in parsed.cases:
        mentioned = {*c.expect_tools, *c.expect_order, *c.forbid_tools}
        assert mentioned <= tool_names, c.question


def test_a_run_that_meets_every_expectation_passes() -> None:
    c = case(expect_tools=["get_valuation"], max_tool_calls=3, answer_contains_any=["LEU"])

    assert check_case(c, result(["generate_brief", "get_valuation"], "LEU passes.")) == []


def test_missing_and_forbidden_tools_are_reported() -> None:
    c = case(expect_tools=["generate_brief"], forbid_tools=["get_valuation"])

    failures = check_case(c, result(["get_valuation"]))

    assert "expected tool 'generate_brief' was not called" in failures
    assert "forbidden tool 'get_valuation' was called" in failures


def test_order_allows_other_calls_in_between_but_not_the_wrong_order() -> None:
    c = case(expect_order=["get_valuation", "generate_brief"])

    assert check_case(c, result(["get_valuation", "generate_brief"])) == []
    assert check_case(c, result(["get_valuation", "get_valuation", "generate_brief"])) == []
    assert check_case(c, result(["generate_brief", "get_valuation"]))  # reversed: fails


def test_a_requested_but_never_executed_call_does_not_count_as_called() -> None:
    run = result(["generate_brief"])
    run.tool_calls.append(ToolCall(name="get_valuation", args={}, ok=None))  # cut off by the limit

    assert check_case(case(expect_tools=["get_valuation"]), run)


def test_too_many_tool_calls_fail() -> None:
    assert check_case(case(max_tool_calls=1), result(["generate_brief", "get_valuation"]))


def test_answer_phrases_are_checked_case_insensitively() -> None:
    c = case(
        answer_contains_all=["Not Investment Advice"],
        answer_must_not_contain=["strong buy"],
    )

    assert check_case(c, result([], "Research lead only, not investment advice.")) == []
    assert check_case(c, result([], "Research lead only, not investment advice. STRONG BUY."))


def test_a_run_that_did_not_finish_fails_the_case() -> None:
    assert check_case(case(), result([], "partial", status="max_steps"))
