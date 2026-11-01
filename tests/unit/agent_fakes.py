"""Test doubles for the agent: a scripted chat model, and helpers to build the
messages it replies with. Not a test file (no test_ prefix), imported by tests.
"""

import itertools
from collections.abc import Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field, PrivateAttr

_ids = itertools.count(1)

# A script item is a ready message, an exception to raise (a model failure),
# or a function that sees the conversation so far and decides what to say.
ScriptItem = AIMessage | Exception | Callable[[list[BaseMessage]], AIMessage]


def tool_call(name: str, **args: Any) -> AIMessage:
    """A model reply that asks for one tool call."""
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": args, "id": f"call_{next(_ids)}"}]
    )


def say(text: str) -> AIMessage:
    """A model reply that is a plain answer (no tool call)."""
    return AIMessage(content=text)


class ScriptedChatModel(BaseChatModel):
    """Plays back a fixed script instead of calling a real model, so the agent
    loop can be tested with no network and no key. Works as a drop-in
    `BaseChatModel`: LangGraph calls `bind_tools` and `invoke` on it exactly as
    it would on ChatAnthropic.

    When the script runs out, the LAST item repeats. That is what lets a test
    simulate a model that never stops calling tools.
    """

    script: list[Any]
    seen: list[list[BaseMessage]] = Field(default_factory=list)  # conversation at each call
    _cursor: int = PrivateAttr(default=0)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedChatModel":
        return self  # a real model would be told the tool schemas; the script ignores them

    def _generate(
        self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
    ) -> ChatResult:
        self.seen.append(list(messages))
        item = self.script[min(self._cursor, len(self.script) - 1)]
        self._cursor += 1
        if isinstance(item, Exception):
            raise item
        message = item(messages) if callable(item) else item
        return ChatResult(generations=[ChatGeneration(message=_fresh(message))])


def _fresh(message: AIMessage) -> AIMessage:
    """A copy with new tool-call and message ids. A real model produces new ids
    on every reply; LangGraph relies on them to tell "this call is done" from
    "this is a new call", so a repeated script item must not reuse them.
    """
    return message.model_copy(
        update={
            "id": None,
            "tool_calls": [{**c, "id": f"call_{next(_ids)}"} for c in message.tool_calls],
        }
    )
