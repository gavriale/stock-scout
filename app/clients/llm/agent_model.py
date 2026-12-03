"""A model client that speaks in turns: system blocks, tools, a message list in, content blocks and
token usage out. The valuation report's Claude step (research loop, assumptions, writer) depends on
this interface only, so every test runs on the fake and no key is needed.

Java/C# comparison: an interface with two implementations, picked by configuration -- the same
shape as `LlmClient`, but richer: the research loop needs tool calls, prompt-cache markers and the
cache's token counts, which the one-shot `LlmClient.complete(system, user)` cannot carry.
"""

import copy
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Usage:
    """What one model call billed. The API reports cached tokens separately from `input_tokens`."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    web_searches: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.web_searches + other.web_searches,
        )


@dataclass
class ModelTurn:
    """One reply. `content` is the raw list of content blocks, kept as the API returned it,
    because the next request must send the assistant's blocks back unchanged (thinking blocks and
    server-tool results included)."""

    content: list[dict[str, Any]]
    stop_reason: str
    usage: Usage = field(default_factory=Usage)

    @property
    def text(self) -> str:
        return "".join(b.get("text", "") for b in self.content if b.get("type") == "text")

    @property
    def tool_uses(self) -> list[dict[str, Any]]:
        return [b for b in self.content if b.get("type") == "tool_use"]


def text_system(text: str) -> list[dict[str, Any]]:
    """A system prompt as one block marked for the prompt cache (a prefix that never changes)."""
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


def with_rolling_cache_marker(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A copy of the messages with the cache marker only on the last block of the last message.

    Each request caches everything up to its marker; moving the marker to the newest block lets
    the next request read all the earlier turns (the filing text included) from the cache at a
    tenth of the price. Earlier markers are removed so the request never has more than the four
    the API allows."""
    out = copy.deepcopy(messages)
    for message in out:
        if isinstance(message["content"], list):
            for block in message["content"]:
                block.pop("cache_control", None)
    if out and isinstance(out[-1]["content"], list) and out[-1]["content"]:
        out[-1]["content"][-1]["cache_control"] = {"type": "ephemeral"}
    return out


class AgentModel(ABC):
    name: str

    @abstractmethod
    async def turn(
        self,
        system: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
    ) -> ModelTurn:
        """One request. Raises UpstreamProviderError if the provider fails or refuses."""


Script = Callable[[dict[str, Any]], ModelTurn]


class FakeAgentModel(AgentModel):
    """No network, no key. Give it a list of replies (one per call, in order) or a function that
    reads the request and answers. Every request is kept in `.requests` for assertions."""

    name = "fake"

    def __init__(self, replies: Sequence[ModelTurn] | Script) -> None:
        self._replies = replies
        self._index = 0
        self.requests: list[dict[str, Any]] = []

    async def turn(
        self,
        system: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
    ) -> ModelTurn:
        request = {
            "system": system,
            "messages": copy.deepcopy(messages),
            "tools": copy.deepcopy(tools or []),
            "max_tokens": max_tokens,
        }
        self.requests.append(request)
        if callable(self._replies):
            return self._replies(request)
        if self._index >= len(self._replies):
            raise AssertionError("the fake model ran out of scripted replies")
        reply = self._replies[self._index]
        self._index += 1
        return reply


def text_turn(text: str, usage: Usage | None = None) -> ModelTurn:
    return ModelTurn([{"type": "text", "text": text}], "end_turn", usage or Usage())


def tool_turn(
    calls: list[tuple[str, str, dict[str, Any]]], usage: Usage | None = None
) -> ModelTurn:
    """A reply that asks for tools: (tool_use id, tool name, input) per call."""
    content = [{"type": "tool_use", "id": i, "name": n, "input": a} for i, n, a in calls]
    return ModelTurn(content, "tool_use", usage or Usage())
