"""Runs the agent with the REAL ChatAnthropic class against a local stand-in for
Anthropic's HTTP API. No key, no network, no cost.

What this proves that the scripted-model tests cannot: our tool definitions
serialize into what the Anthropic API expects, the SDK parses a `tool_use`
reply into a LangChain tool call, our tool's JSON goes back as a `tool_result`,
and token usage is read from the response. What it cannot prove: how the real
model behaves (which tool it picks, what it writes). That needs a live key.
"""

import asyncio
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest
from langchain_anthropic import ChatAnthropic

from app.agent.api_client import StockScoutApi
from app.agent.runner import run_agent

THEMES = {"items": [{"id": 1, "slug": "space", "name": "Space"}], "total": 1}


def anthropic_reply(content: list[dict[str, Any]], stop_reason: str) -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-test",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 120, "output_tokens": 30},
    }


class FakeAnthropic:
    """Serves canned Messages API replies and remembers every request body."""

    def __init__(self, replies: list[dict[str, Any]]) -> None:
        self.replies = replies
        self.requests: list[dict[str, Any]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 -- name fixed by http.server
                length = int(self.headers["Content-Length"])
                outer.requests.append(json.loads(self.rfile.read(length)))
                reply = outer.replies[min(len(outer.requests) - 1, len(outer.replies) - 1)]
                body = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                return None  # keep test output quiet

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def fake_anthropic() -> Iterator[FakeAnthropic]:
    server = FakeAnthropic(
        [
            anthropic_reply(
                [
                    {"type": "text", "text": "I'll look up the themes."},
                    {"type": "tool_use", "id": "toolu_1", "name": "list_themes", "input": {}},
                ],
                "tool_use",
            ),
            anthropic_reply([{"type": "text", "text": "There is one theme: Space."}], "end_turn"),
        ]
    )
    yield server
    server.server.shutdown()


def test_the_real_chat_model_class_drives_the_agent_loop(fake_anthropic: FakeAnthropic) -> None:
    model = ChatAnthropic(
        model="claude-test",
        api_key="not-a-real-key",  # type: ignore[arg-type]
        base_url=fake_anthropic.url,
        max_tokens=256,
        max_retries=0,
    )
    api = StockScoutApi(
        base_url="http://test",
        api_key="k",
        max_retries=0,
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=THEMES)),
    )

    result = asyncio.run(run_agent("What themes exist?", model=model, api=api))

    assert result.status == "ok"
    assert result.answer == "There is one theme: Space."
    assert [(c.name, c.ok) for c in result.tool_calls] == [("list_themes", True)]
    assert (result.input_tokens, result.output_tokens) == (240, 60)  # two model calls

    first, second = fake_anthropic.requests
    # The model was offered our six tools, each with a JSON schema.
    offered = {t["name"]: t for t in first["tools"]}
    assert set(offered) == {
        "list_themes",
        "screen_theme",
        "get_company_score",
        "ingest_10k",
        "generate_brief",
        "get_valuation",
    }
    assert offered["screen_theme"]["input_schema"]["required"] == ["theme_slug"]
    assert (
        "slug" in offered["screen_theme"]["input_schema"]["properties"]["theme_slug"]["description"]
    )
    # Our system prompt reached the API.
    assert "Facts come only from tools" in json.dumps(first["system"])
    # The second request carried the tool's result back as a tool_result block.
    last_message = second["messages"][-1]
    block = last_message["content"][0]
    assert block["type"] == "tool_result"
    assert block["tool_use_id"] == "toolu_1"
    assert json.loads(block["content"])["data"]["themes"] == [{"slug": "space", "name": "Space"}]
