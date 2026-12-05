"""The server as a client sees it: connect a real MCP client session in-process (no subprocess, no
network) and ask what the server offers."""

import httpx
from mcp import Client
from tests.unit.test_mcp_server import FakeApi, sync

from app.mcp_server.api import ReadOnlyApi
from app.mcp_server.server import build_server


def _server() -> object:
    fake = FakeApi()
    api = ReadOnlyApi(
        base_url="http://api.test", api_key="k", transport=httpx.MockTransport(fake.handler)
    )
    return build_server(api)


@sync
async def test_a_client_session_sees_two_read_only_tools_one_resource_one_prompt() -> None:
    async with Client(_server()) as client:  # type: ignore[arg-type]
        tools = (await client.list_tools()).tools
        assert sorted(t.name for t in tools) == ["get_valuation_report", "list_valuations"]
        assert all(t.annotations and t.annotations.read_only_hint for t in tools)
        by_name = {t.name: t for t in tools}
        assert "SNAPSHOT" in (by_name["get_valuation_report"].description or "")
        assert "ONE row per" in (by_name["list_valuations"].description or "")

        resources = (await client.list_resources()).resources
        assert [str(r.uri) for r in resources] == ["stockscout://methodology"]
        text = (await client.read_resource("stockscout://methodology")).contents[0].text  # type: ignore[union-attr]
        assert "projection_years" in text  # the config file's own text

        prompts = (await client.list_prompts()).prompts
        assert [p.name for p in prompts] == ["review_valuation"]
        prompt = await client.get_prompt("review_valuation", {"ticker": "nvda"})
        text = prompt.messages[0].content.text  # type: ignore[union-attr]
        assert "NVDA" in text and "age in days" in text and "investment advice" in text


@sync
async def test_a_tool_call_through_the_session_returns_data_and_errors_are_flagged() -> None:
    async with Client(_server()) as client:  # type: ignore[arg-type]
        ok = await client.call_tool("get_valuation_report", {"ticker": "NVDA"})
        assert not ok.is_error and ok.structured_content["age_days"] == 2  # type: ignore[index]

        missing = await client.call_tool("get_valuation_report", {"ticker": "ZZZZ"})
        assert missing.is_error  # the model gets a readable error, the server keeps running
