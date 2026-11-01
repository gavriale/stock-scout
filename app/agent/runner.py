import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import anthropic
from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.errors import GraphRecursionError

from app.agent.api_client import StockScoutApi
from app.agent.prompt import SYSTEM_PROMPT
from app.agent.tools import build_tools
from app.agent.trace import Trace
from app.config import settings

Status = Literal["ok", "max_steps", "model_error"]


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    ok: bool | None = None  # filled in when the tool's result arrives


@dataclass
class AgentResult:
    status: Status
    answer: str
    model_calls: int
    tool_calls: list[ToolCall]
    trace: Trace
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None
    messages: list[AnyMessage] = field(default_factory=list)


def message_text(message: AnyMessage) -> str:
    """Plain text of a message. Claude returns a list of content blocks (text
    and tool_use mixed); `.text` joins just the text parts.
    """
    return message.text.strip()


async def run_agent(
    question: str,
    *,
    model: BaseChatModel,
    api: StockScoutApi,
    max_steps: int | None = None,
    trace_dir: str | None = None,
) -> AgentResult:
    """Answer one question by letting the model call the tools in a loop.

    The loop itself is LangGraph's `create_agent`: call the model, run any tools
    it asked for, feed the results back, repeat until it answers. What this
    function adds around that loop is everything that makes it safe to run:
      - a step limit (`max_steps` model->tools round trips),
      - a model failure becomes a result with status "model_error", not a crash,
      - every step is traced, live, to the log and a per-run file.
    """
    max_steps = max_steps or settings.agent_max_steps
    run_id = uuid.uuid4().hex[:8]
    trace_file = Path(trace_dir) / f"{run_id}.jsonl" if trace_dir else None
    trace = Trace(run_id, trace_file)
    tools: list[BaseTool] = build_tools(api, trace, settings.agent_tool_max_output_chars)
    agent = create_agent(model, tools, system_prompt=SYSTEM_PROMPT)

    result = AgentResult(status="ok", answer="", model_calls=0, tool_calls=[], trace=trace)
    trace.record("run", "start", question=question, max_steps=max_steps, model=_model_name(model))

    # LangGraph counts every node visit: one model step plus one tools step is
    # two. Allow `max_steps` full rounds plus the final model call that answers.
    config: Any = {"recursion_limit": 2 * max_steps + 1}
    try:
        async for update in agent.astream(
            {"messages": [HumanMessage(question)]}, config=config, stream_mode="updates"
        ):
            for node, state in update.items():
                _record_step(node, state, result)
    except GraphRecursionError:
        result.status = "max_steps"
        result.answer = (
            f"I stopped after {max_steps} steps without reaching an answer, so I cannot "
            "give you a complete one. " + _what_was_done(result)
        )
    except anthropic.AnthropicError as exc:
        result.status = "model_error"
        result.error = f"{type(exc).__name__}: {exc}"
        result.answer = (
            "I could not finish because the language model failed "
            f"({type(exc).__name__}). " + _what_was_done(result)
        )

    if result.status == "ok" and not result.answer:
        # The loop ended but the model never wrote an answer: not a success.
        result.status = "model_error"
        result.error = "The model finished without writing an answer"
        result.answer = "The language model returned no answer. " + _what_was_done(result)

    trace.record(
        "run",
        "finish",
        status=result.status,
        model_calls=result.model_calls,
        tool_calls=len(result.tool_calls),
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )
    return result


def _record_step(node: str, state: dict[str, Any], result: AgentResult) -> None:
    """One LangGraph update: the "model" node produced an AIMessage, or the
    "tools" node produced ToolMessages. Record each in the trace.
    """
    for message in state.get("messages", []):
        result.messages.append(message)
        if isinstance(message, AIMessage):
            result.model_calls += 1
            usage: dict[str, Any] = dict(message.usage_metadata or {})
            result.input_tokens += usage.get("input_tokens", 0)
            result.output_tokens += usage.get("output_tokens", 0)
            calls = [ToolCall(c["name"], c["args"]) for c in message.tool_calls]
            result.tool_calls.extend(calls)
            result.trace.record(
                "model",
                "reply",
                text=message_text(message)[:500],
                tool_calls=[{"name": c.name, "args": c.args} for c in calls],
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
            )
            if not calls:
                result.answer = message_text(message)
        elif isinstance(message, ToolMessage):
            _mark_tool_result(message, result)


def _mark_tool_result(message: ToolMessage, result: AgentResult) -> None:
    """Note on the matching ToolCall whether the tool reported success. The
    tool itself already wrote its own trace line (with timing); this keeps the
    summary on the AgentResult in step.
    """
    try:
        ok = json.loads(str(message.content)).get("ok") is True
    except (ValueError, AttributeError):
        ok = False  # a tool result that is not our JSON shape counts as failed
    for call in result.tool_calls:
        if call.name == message.name and call.ok is None:
            call.ok = ok
            return


def _what_was_done(result: AgentResult) -> str:
    # A call the model requested but the step limit stopped before running has
    # no result (ok is None); it was not done, so it is not listed.
    ran = [c for c in result.tool_calls if c.ok is not None]
    if not ran:
        return "No tools had been called."
    done = ", ".join(f"{c.name}({', '.join(map(str, c.args.values()))})" for c in ran)
    return f"Tools called so far: {done}."


def _model_name(model: BaseChatModel) -> str:
    return str(
        getattr(model, "model", None) or getattr(model, "model_name", None) or type(model).__name__
    )
