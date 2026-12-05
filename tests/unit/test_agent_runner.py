import asyncio
import json
from pathlib import Path
from typing import Any

import anthropic
import httpx
import pytest
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from tests.unit.agent_fakes import ScriptedChatModel, say, tool_call

from app.agent.api_client import StockScoutApi
from app.agent.runner import AgentResult, run_agent

STORED = {
    "stored_at": "2026-12-04T10:00:00Z",
    "as_of": "2026-12-04",
    "ai": True,
    "customized": False,
    "report": {"ticker": "LEU", "steps": [], "notes": []},
}
BRIEF = {"ticker": "LEU", "sections": []}


def make_api(handler: Any) -> StockScoutApi:
    async def no_sleep(seconds: float) -> None:
        return None

    return StockScoutApi(
        base_url="http://test",
        api_key="k",
        max_retries=0,
        transport=httpx.MockTransport(handler),
        sleep=no_sleep,
    )


def service(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/valuation/latest"):
        return httpx.Response(200, json=STORED)
    if request.url.path.endswith("/brief"):
        return httpx.Response(200, json=BRIEF)
    return httpx.Response(404, json={"error": {"type": "NotFound", "message": "no such route"}})


def run(model: ScriptedChatModel, handler: Any = service, **kwargs: Any) -> AgentResult:
    return asyncio.run(run_agent("a question", model=model, api=make_api(handler), **kwargs))


def last_tool_text(messages: list[BaseMessage]) -> str:
    return next(str(m.content) for m in reversed(messages) if isinstance(m, ToolMessage))


def test_the_model_calls_tools_in_a_loop_and_then_answers() -> None:
    model = ScriptedChatModel(
        script=[
            tool_call("get_valuation", ticker="LEU"),
            tool_call("generate_brief", ticker="LEU"),
            say("LEU has a stored valuation and a brief."),
        ]
    )

    result = run(model)

    assert result.status == "ok"
    assert result.answer == "LEU has a stored valuation and a brief."
    assert [(c.name, c.ok) for c in result.tool_calls] == [
        ("get_valuation", True),
        ("generate_brief", True),
    ]
    assert result.model_calls == 3
    # The model's second turn was shown the first tool's result.
    assert '"stored"' in last_tool_text(model.seen[1])


def test_a_failed_tool_is_shown_to_the_model_as_a_failure_and_the_run_still_ends_cleanly() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        error = {"error": {"type": "UpstreamProviderError", "message": "SEC is down"}}
        return httpx.Response(502, json=error)

    def answer_from_what_the_tool_said(messages: list[BaseMessage]) -> AIMessage:
        seen = last_tool_text(messages)
        return say(
            "Step failed: SEC is down."
            if '"ok": false' in seen and "SEC is down" in seen
            else "WRONG"
        )

    model = ScriptedChatModel(
        script=[tool_call("generate_brief", ticker="LEU"), answer_from_what_the_tool_said]
    )

    result = run(model, broken)

    assert result.status == "ok"
    assert result.answer == "Step failed: SEC is down."
    assert result.tool_calls[0].ok is False


def test_a_model_that_never_stops_calling_tools_is_cut_off_at_max_steps() -> None:
    model = ScriptedChatModel(
        script=[tool_call("get_valuation", ticker="LEU")]
    )  # the last item repeats forever

    result = run(model, max_steps=3)

    assert result.status == "max_steps"
    # Three full rounds ran. The model then asked for a fourth call, which the
    # limit stopped before it executed (so it has no result).
    assert [c.ok for c in result.tool_calls] == [True, True, True, None]
    assert "stopped after 3 steps" in result.answer
    assert result.answer.count("get_valuation(") == 3  # only what actually ran is reported


def test_a_model_failure_is_a_result_not_a_crash() -> None:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    model = ScriptedChatModel(script=[anthropic.APIConnectionError(request=request)])

    result = run(model)

    assert result.status == "model_error"
    assert "APIConnectionError" in (result.error or "")
    assert result.tool_calls == []


def test_an_empty_final_answer_is_not_reported_as_success() -> None:
    result = run(ScriptedChatModel(script=[say("")]))

    assert result.status == "model_error"
    assert "no answer" in result.answer


def test_a_programming_error_is_not_swallowed() -> None:
    model = ScriptedChatModel(script=[ValueError("bug in our code")])

    with pytest.raises(ValueError, match="bug in our code"):
        run(model)


def test_token_usage_is_summed_over_the_run() -> None:
    first = tool_call("get_valuation", ticker="LEU")
    first.usage_metadata = {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110}
    last = say("done")
    last.usage_metadata = {"input_tokens": 150, "output_tokens": 20, "total_tokens": 170}

    result = run(ScriptedChatModel(script=[first, last]))

    assert (result.input_tokens, result.output_tokens) == (250, 30)


def test_the_run_is_traced_in_order_and_written_to_a_file(tmp_path: Path) -> None:
    model = ScriptedChatModel(script=[tool_call("get_valuation", ticker="LEU"), say("ok")])

    result = run(model, trace_dir=str(tmp_path))

    assert [(e.kind, e.name) for e in result.trace.events] == [
        ("run", "start"),
        ("model", "reply"),
        ("tool", "get_valuation"),
        ("model", "reply"),
        ("run", "finish"),
    ]
    lines = [
        json.loads(line)
        for line in (tmp_path / f"{result.trace.run_id}.jsonl").read_text().splitlines()
    ]
    assert [line["seq"] for line in lines] == [1, 2, 3, 4, 5]
    assert lines[1]["tool_calls"] == [{"name": "get_valuation", "args": {"ticker": "LEU"}}]
    assert lines[-1]["status"] == "ok"
