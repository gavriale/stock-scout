import asyncio
import json

import httpx
import pytest

from app.clients.llm import get_llm_client
from app.clients.llm.claude import ClaudeLlmClient
from app.clients.llm.fake import FakeLlmClient
from app.config import settings
from app.core.exceptions import LlmNotConfiguredError, UpstreamProviderError


def make_client(handler: httpx.MockTransport) -> ClaudeLlmClient:
    return ClaudeLlmClient(api_key="test-key", model="test-model", transport=handler)


def test_sends_the_prompt_and_returns_the_text_blocks() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "Hello "}, {"type": "text", "text": "there"}]
            },
        )

    client = make_client(httpx.MockTransport(handler))

    reply = asyncio.run(client.complete("be brief", "say hi"))

    assert reply.text == "Hello there"
    request = seen[0]
    assert request.headers["x-api-key"] == "test-key"
    assert request.headers["anthropic-version"] == "2023-06-01"
    body = json.loads(request.content)
    assert body["model"] == "test-model"
    assert body["system"] == "be brief"
    assert body["messages"] == [{"role": "user", "content": "say hi"}]
    assert client.name == "claude:test-model"


def test_token_usage_is_read_from_the_response() -> None:
    body = {
        "content": [{"type": "text", "text": "ok"}],
        "usage": {"input_tokens": 1234, "output_tokens": 56},
    }
    client = make_client(httpx.MockTransport(lambda r: httpx.Response(200, json=body)))

    reply = asyncio.run(client.complete("s", "u"))

    assert (reply.input_tokens, reply.output_tokens) == (1234, 56)


@pytest.mark.parametrize("usage", [None, "nope", {}, {"input_tokens": 7}])
def test_a_missing_or_odd_usage_block_counts_as_zero_and_does_not_fail_the_call(
    usage: object,
) -> None:
    body: dict[str, object] = {"content": [{"type": "text", "text": "ok"}]}
    if usage is not None:
        body["usage"] = usage
    client = make_client(httpx.MockTransport(lambda r: httpx.Response(200, json=body)))

    reply = asyncio.run(client.complete("s", "u"))

    assert reply.text == "ok"
    assert reply.output_tokens == 0


def test_http_error_status_is_a_provider_error() -> None:
    client = make_client(httpx.MockTransport(lambda r: httpx.Response(529, text="overloaded")))

    with pytest.raises(UpstreamProviderError, match="529"):
        asyncio.run(client.complete("s", "u"))


def test_network_failure_is_a_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    client = make_client(httpx.MockTransport(handler))

    with pytest.raises(UpstreamProviderError):
        asyncio.run(client.complete("s", "u"))


@pytest.mark.parametrize(
    "body", [{}, {"content": []}, {"content": [{"type": "text", "text": " "}]}]
)
def test_empty_or_unexpected_body_is_a_provider_error(body: dict[str, object]) -> None:
    client = make_client(httpx.MockTransport(lambda r: httpx.Response(200, json=body)))

    with pytest.raises(UpstreamProviderError):
        asyncio.run(client.complete("s", "u"))


def test_claude_without_an_api_key_fails_with_a_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    monkeypatch.setattr(settings, "brief_provider", "claude")

    with pytest.raises(LlmNotConfiguredError, match="ANTHROPIC_API_KEY"):
        get_llm_client()


def test_factory_picks_the_provider_from_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "brief_provider", "extractive")
    assert get_llm_client() is None

    monkeypatch.setattr(settings, "brief_provider", "fake")
    assert isinstance(get_llm_client(), FakeLlmClient)
