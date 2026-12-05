import asyncio
from typing import Any

import httpx
import pytest

from app.agent.api_client import StockScoutApi, ToolError


def make_api(handler: Any, max_retries: int = 2) -> tuple[StockScoutApi, list[float]]:
    """An API client over a fake transport whose "sleep" just records how long
    it was asked to wait, so retry tests run instantly."""
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    api = StockScoutApi(
        base_url="http://test",
        api_key="k",
        timeout_seconds=5,
        max_retries=max_retries,
        backoff_seconds=1.0,
        transport=httpx.MockTransport(handler),
        sleep=fake_sleep,
    )
    return api, waits


def test_success_returns_the_json_body_and_sends_the_api_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"hello": "world"})

    api, _ = make_api(handler)

    assert asyncio.run(api.get_json("/x")) == {"hello": "world"}
    assert seen[0].headers["x-api-key"] == "k"


def test_a_503_is_retried_with_growing_backoff_then_succeeds() -> None:
    answers = iter([503, 503, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        status = next(answers)
        return httpx.Response(status, json={"ok": True} if status == 200 else {})

    api, waits = make_api(handler)

    assert asyncio.run(api.get_json("/x")) == {"ok": True}
    assert len(waits) == 2
    # 1s then 2s, each with up to 25% random jitter on top.
    assert 1.0 <= waits[0] <= 1.25
    assert 2.0 <= waits[1] <= 2.5


def test_gives_up_after_max_retries_and_reports_the_failure() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            502, json={"error": {"type": "UpstreamProviderError", "message": "SEC is down"}}
        )

    api, _ = make_api(handler, max_retries=2)

    with pytest.raises(ToolError) as caught:
        asyncio.run(api.post_json("/x", idempotent=True))

    assert calls == 3  # the first try plus 2 retries
    assert caught.value.kind == "upstream"
    assert "SEC is down" in caught.value.message
    assert caught.value.retryable is True


@pytest.mark.parametrize(
    ("status", "kind"),
    [(401, "unauthorized"), (404, "not_found"), (409, "conflict"), (422, "rejected")],
)
def test_client_errors_are_never_retried(status: int, kind: str) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        body = {"error": {"type": "ValuationRequiredError", "message": "build its valuation first"}}
        return httpx.Response(status, json=body)

    api, waits = make_api(handler)

    with pytest.raises(ToolError) as caught:
        asyncio.run(api.get_json("/x"))

    assert (calls, waits) == (1, [])
    assert caught.value.kind == kind
    assert "build its valuation first" in caught.value.message  # the service's advice is kept


def test_a_timeout_is_retried_only_for_idempotent_calls() -> None:
    def make_handler(counter: list[int]) -> Any:
        def handler(request: httpx.Request) -> httpx.Response:
            counter.append(1)
            raise httpx.ReadTimeout("slow")

        return handler

    safe_calls: list[int] = []
    api, _ = make_api(make_handler(safe_calls))
    with pytest.raises(ToolError) as safe:
        asyncio.run(api.post_json("/x", idempotent=True))

    unsafe_calls: list[int] = []
    api, _ = make_api(make_handler(unsafe_calls))
    with pytest.raises(ToolError) as unsafe:
        asyncio.run(api.post_json("/x", idempotent=False))

    assert (safe.value.kind, len(safe_calls)) == ("timeout", 3)
    # After a timeout we don't know if the work happened, so a writing call is not repeated.
    assert (unsafe.value.kind, len(unsafe_calls)) == ("timeout", 1)


def test_connection_failure_is_retried_even_for_non_idempotent_calls() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError("refused")

    api, _ = make_api(handler)

    with pytest.raises(ToolError) as caught:
        asyncio.run(api.post_json("/x", idempotent=False))

    assert caught.value.kind == "unreachable"
    assert len(calls) == 3  # the request never reached the service, so repeating is safe


@pytest.mark.parametrize("body", ["not json at all", "[1, 2, 3]", ""])
def test_a_non_object_answer_is_a_bad_response(body: str) -> None:
    api, _ = make_api(lambda request: httpx.Response(200, text=body))

    with pytest.raises(ToolError) as caught:
        asyncio.run(api.get_json("/x"))

    assert caught.value.kind == "bad_response"


def test_an_unstructured_500_is_a_server_error_and_not_retried() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(500, text="Internal Server Error")

    api, _ = make_api(handler)

    with pytest.raises(ToolError) as caught:
        asyncio.run(api.get_json("/x"))

    assert caught.value.kind == "server_error"
    assert len(calls) == 1
