import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import settings


@dataclass
class ToolError(Exception):
    """A failed call to the service, described so the agent can explain it.

    `kind` is a short stable label the model (and tests) can rely on:
      unreachable   the service could not be contacted at all
      timeout       the service did not answer in time
      upstream      the service reached its own dependency (SEC, market data) and that failed
      server_error  the service itself failed
      not_found / conflict / unauthorized / rejected   a 4xx answer
      bad_response  the service answered, but not with the JSON we expect
    """

    kind: str
    message: str
    retryable: bool = False
    status_code: int | None = None

    def __str__(self) -> str:
        return f"{self.kind}: {self.message}"


_STATUS_KINDS = {401: "unauthorized", 403: "unauthorized", 404: "not_found", 409: "conflict"}
_RETRY_STATUSES = {502, 503, 504}


class StockScoutApi:
    """Async HTTP client for the Stock Scout service: the only thing the
    agent's tools use. Like the SEC and LLM clients, it is a small class so
    tests can hand it an httpx.MockTransport (or the real app via
    httpx.ASGITransport) instead of a network.

    Retry policy, deliberately conservative:
      - Connection failures and 502/503/504 answers are retried with
        exponential backoff and jitter. Either the request never reached the
        service, or the service said "my dependency failed, try again".
      - A read timeout is retried only when `idempotent=True`. After a timeout
        we cannot know whether the service finished the work, so repeating a
        call that writes (a screen run appends rows) could do it twice.
      - 4xx answers are never retried: asking again gives the same answer.
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        backoff_seconds: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._base_url = base_url or settings.agent_api_base_url
        self._headers = {"X-API-Key": api_key or settings.agent_api_key or settings.api_key}
        self._timeout = timeout_seconds or settings.agent_tool_timeout_seconds
        self._max_retries = settings.agent_tool_max_retries if max_retries is None else max_retries
        self._backoff = (
            settings.agent_retry_backoff_seconds if backoff_seconds is None else backoff_seconds
        )
        self._transport = transport
        self._sleep = sleep  # injectable so tests don't actually wait

    async def get_json(self, path: str) -> dict[str, Any]:
        return await self._request("GET", path, idempotent=True)

    async def post_json(self, path: str, *, idempotent: bool) -> dict[str, Any]:
        return await self._request("POST", path, idempotent=idempotent)

    async def _request(self, method: str, path: str, *, idempotent: bool) -> dict[str, Any]:
        attempt = 0
        while True:
            try:
                return await self._once(method, path)
            except ToolError as error:
                can_retry = error.retryable or (error.kind == "timeout" and idempotent)
                if not can_retry or attempt >= self._max_retries:
                    raise
                # Exponential backoff with jitter: 1s, 2s, 4s ... each plus up
                # to 25% random, so many callers don't retry in lockstep.
                delay = self._backoff * (2**attempt)
                await self._sleep(delay + random.uniform(0, delay * 0.25))
                attempt += 1

    async def _once(self, method: str, path: str) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                headers=self._headers,
                timeout=self._timeout,
                transport=self._transport,
            ) as http:
                response = await http.request(method, path)
        except httpx.TimeoutException as exc:
            raise ToolError("timeout", f"No answer within {self._timeout:.0f}s ({path})") from exc
        except httpx.TransportError as exc:
            raise ToolError(
                "unreachable", f"Could not reach the service at {self._base_url}: {exc!r}", True
            ) from exc

        if response.status_code >= 400:
            raise _error_from_response(response)
        try:
            body = response.json()
        except ValueError as exc:
            raise ToolError("bad_response", "The service did not return JSON") from exc
        if not isinstance(body, dict):
            raise ToolError("bad_response", "The service returned JSON that is not an object")
        return body


def _error_from_response(response: httpx.Response) -> ToolError:
    """Turn an error answer into a ToolError. Our service's own errors have a
    structured body ({"error": {"type", "message"}}); keep that message, it is
    written to tell the caller what to do next.
    """
    status = response.status_code
    detail = ""
    try:
        error = response.json()["error"]
        detail = f"{error['type']}: {error['message']}"
    except (ValueError, KeyError, TypeError):
        detail = response.text[:200]

    if status in _RETRY_STATUSES:
        kind = "upstream" if status == 502 else "server_error"
        return ToolError(kind, detail or f"HTTP {status}", retryable=True, status_code=status)
    if status >= 500:
        return ToolError("server_error", detail or f"HTTP {status}", status_code=status)
    kind = _STATUS_KINDS.get(status, "rejected")
    return ToolError(kind, detail or f"HTTP {status}", status_code=status)
