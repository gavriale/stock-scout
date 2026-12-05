"""The MCP server's tools, against a faked HTTP layer (httpx.MockTransport): no network, no model.

A tool is a plain async function registered on the server, so these tests call it through
`server.call_tool(...)`, the entry point a client's request reaches.
"""

import asyncio
import functools
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app.mcp_server.api import ReadOnlyApi
from app.mcp_server.server import build_server


def sync(test: Callable[[], Awaitable[None]]) -> Callable[[], None]:
    """Run an async test body to completion. (The repo has no async pytest plugin; its other tests
    call asyncio.run themselves. This decorator does that once, so the tests read straight.)"""

    @functools.wraps(test)
    def run() -> None:
        asyncio.run(test())

    return run


def _stored_at(days_ago: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()


def _report(ticker: str, bottom_line: str = "Worth about $100 a share.") -> dict[str, Any]:
    """The smallest JSON `ReportOut` that `report_from_dict` and the Markdown renderer accept."""
    return {
        "ticker": ticker,
        "company_name": f"{ticker} Inc.",
        "as_of": "2026-12-04",
        "opening": {"bottom_line": bottom_line, "flow": "", "disclaimer": "Not advice."},
        "steps": [],
        "glossary": [],
        "sources": [],
        "notes": [],
        "stages_built": ["1-2"],
    }


def _summary(ticker: str, days_ago: int, ai: bool = True) -> dict[str, Any]:
    return {
        "ticker": ticker,
        "company_name": f"{ticker} Inc.",
        "stored_at": _stored_at(days_ago),
        "as_of": "2026-12-04",
        "ai": ai,
        "customized": False,
    }


class FakeApi:
    """A fake Stock Scout API behind httpx.MockTransport. Records every request it receives."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.status = 200  # set to 503 or 401 to make every call fail

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"type": "X", "message": "boom"}})
        path = request.url.path
        if path == "/valuations":
            return httpx.Response(
                200, json=[_summary("OLD", 9), _summary("NVDA", 1), _summary("AMZN", 3, ai=False)]
            )
        if path == "/companies/NVDA/valuation/latest":
            body = {**_summary("NVDA", 2), "report": _report("NVDA")}
            return httpx.Response(200, json=body)
        if path == "/companies/BIG/valuation/latest":
            long_text = "word " * 400
            body = {**_summary("BIG", 0), "report": _report("BIG", bottom_line=long_text)}
            return httpx.Response(200, json=body)
        return httpx.Response(
            404,
            json={
                "error": {
                    "type": "ValuationNotStoredError",
                    "message": "No valuation yet: POST /companies/ZZZZ/valuation first.",
                }
            },
        )


def _server(fake: FakeApi, max_report_chars: int | None = None, retries: int = 0) -> Any:
    api = ReadOnlyApi(
        base_url="http://api.test",
        api_key="secret-key",
        max_retries=retries,
        backoff_seconds=0,
        transport=httpx.MockTransport(fake.handler),
    )
    return build_server(api, max_report_chars=max_report_chars)


async def _call(server: Any, tool: str, **arguments: Any) -> dict[str, Any]:
    result = await server.call_tool(tool, arguments)
    assert result.structured_content is not None
    return dict(result.structured_content)


@sync
async def test_list_valuations_newest_first_with_age_and_ai_flag() -> None:
    fake = FakeApi()
    rows = (await _call(_server(fake), "list_valuations"))["result"]

    assert [r["ticker"] for r in rows] == ["NVDA", "AMZN", "OLD"]  # newest built first
    assert rows[0]["age_days"] == 1 and rows[0]["ai_research_used"] is True
    assert rows[1]["ai_research_used"] is False
    assert set(rows[0]) == {
        "ticker", "company_name", "built_at", "as_of", "age_days", "ai_research_used", "customized",
    }  # fmt: skip


@sync
async def test_list_valuations_filters_by_ticker_and_limits() -> None:
    server = _server(FakeApi())

    only = (await _call(server, "list_valuations", ticker="nvda"))["result"]
    assert [r["ticker"] for r in only] == ["NVDA"]

    assert len((await _call(server, "list_valuations", limit=2))["result"]) == 2
    assert (await _call(server, "list_valuations", ticker="NOPE"))["result"] == []


@sync
async def test_get_valuation_report_returns_markdown_with_date_and_age() -> None:
    result = await _call(_server(FakeApi()), "get_valuation_report", ticker="nvda")

    assert result["ticker"] == "NVDA"
    assert result["age_days"] == 2 and result["built_at"] and result["as_of"] == "2026-12-04"
    assert result["truncated"] is False and "note" not in result
    assert "# NVDA" in result["report_markdown"] and "Worth about $100" in result["report_markdown"]
    assert (
        "model_type" not in result
    )  # the report has no structured field for it, so it is left out


@sync
async def test_an_unknown_ticker_is_a_clear_tool_error_that_never_suggests_building() -> None:
    with pytest.raises(ToolError) as caught:
        await _server(FakeApi()).call_tool("get_valuation_report", {"ticker": "ZZZZ"})

    message = str(caught.value)
    assert "No stored valuation for ZZZZ" in message and "read-only" in message
    assert "POST" not in message  # the API's own 404 text says to POST a build; it is not passed on


@sync
async def test_an_unreachable_api_is_a_tool_error_not_a_crash_and_does_not_leak_the_key() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    api = ReadOnlyApi(
        base_url="http://api.test", api_key="secret-key", max_retries=1, backoff_seconds=0,
        transport=httpx.MockTransport(refuse),
    )  # fmt: skip
    with pytest.raises(ToolError) as caught:
        await build_server(api).call_tool("list_valuations", {})

    assert "unreachable" in str(caught.value) and "is it running" in str(caught.value)
    assert "secret-key" not in str(caught.value)


@sync
async def test_api_errors_become_tool_errors() -> None:
    fake = FakeApi()
    fake.status = 401
    with pytest.raises(ToolError, match="unauthorized"):
        await _server(fake).call_tool("list_valuations", {})

    fake.status = 500
    with pytest.raises(ToolError, match="server_error"):
        await _server(fake).call_tool("get_valuation_report", {"ticker": "NVDA"})


@sync
async def test_a_missing_key_is_reported_without_calling_the_api() -> None:
    fake = FakeApi()
    api = ReadOnlyApi(
        base_url="http://api.test", api_key="", transport=httpx.MockTransport(fake.handler)
    )
    with pytest.raises(ToolError, match="MCP_API_KEY"):
        await build_server(api).call_tool("list_valuations", {})
    assert fake.requests == []


@sync
async def test_a_long_report_is_cut_and_says_so() -> None:
    result = await _call(
        _server(FakeApi(), max_report_chars=300), "get_valuation_report", ticker="BIG"
    )

    assert result["truncated"] is True
    assert len(result["report_markdown"]) == 300
    assert "the end is missing" in result["note"]


@sync
async def test_a_503_is_retried_and_a_404_is_not() -> None:
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503)
        return httpx.Response(200, json=[])

    api = ReadOnlyApi(
        base_url="http://api.test", api_key="k", max_retries=2, backoff_seconds=0,
        transport=httpx.MockTransport(flaky),
    )  # fmt: skip
    assert await api.get_json("/valuations") == [] and calls["n"] == 2

    fake = FakeApi()
    with pytest.raises(ToolError):
        await _server(fake, retries=2).call_tool("get_valuation_report", {"ticker": "ZZZZ"})
    assert len(fake.requests) == 1  # a 404 gives the same answer again, so it is asked once


@sync
async def test_a_ticker_that_is_not_a_plain_symbol_never_reaches_the_api() -> None:
    fake = FakeApi()
    with pytest.raises(ToolError, match="letters and digits"):
        await _server(fake).call_tool("get_valuation_report", {"ticker": "../valuation-jobs"})
    assert fake.requests == []


@sync
async def test_nothing_the_server_does_is_a_write() -> None:
    fake = FakeApi()
    server = _server(fake)
    await _call(server, "list_valuations")
    await _call(server, "get_valuation_report", ticker="NVDA")
    with pytest.raises(ToolError):
        await server.call_tool("get_valuation_report", {"ticker": "ZZZZ"})

    assert fake.requests, "the fake saw no requests, so this test proves nothing"
    assert {r.method for r in fake.requests} == {"GET"}  # no POST, PUT, PATCH or DELETE, ever
    assert not any("valuation-jobs" in r.url.path for r in fake.requests)
    assert all(r.headers["x-api-key"] == "secret-key" for r in fake.requests)
    assert json.dumps(await _call(server, "list_valuations")).count("secret-key") == 0
