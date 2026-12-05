"""The HTTP side of the MCP server: a client that can only GET.

It follows the same pattern as the agent's client (`app/agent/api_client.py`): the base URL and key
come from the environment, errors get a short stable `kind`, and connection failures and 502/503/504
answers are retried with a backoff. Two differences, on purpose:

  * There is no `post_json`. A GET-only class cannot start a valuation job or spend money, however
    a tool is written. The "read-only" rule is enforced by what this class can do, not by a promise.
  * It does not import `app.config`. That module needs DATABASE_URL and reads `.env`; an MCP server
    started by Claude Desktop should need only the two variables below.

The API key is sent as a header and is never put in an error message, a log line or a tool result.
"""

import asyncio
import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)

RETRY_STATUSES = {502, 503, 504}


class ApiError(Exception):
    """A failed call to the API, in words a model (and the owner) can act on."""

    def __init__(self, kind: str, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        # kind: unreachable | timeout | unauthorized | not_found | server_error | bad_response
        self.kind = kind
        self.message = message
        self.retryable = retryable  # safe to ask again: the call never arrived, or a 502/503/504


class ReadOnlyApi:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        backoff_seconds: float = 0.5,
        transport: httpx.AsyncBaseTransport | None = None,  # tests pass httpx.MockTransport
    ) -> None:
        self._base_url = base_url or os.environ.get("MCP_API_BASE_URL", "http://localhost:8000")
        self._api_key = api_key if api_key is not None else os.environ.get("MCP_API_KEY", "")
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._backoff = backoff_seconds
        self._transport = transport

    async def get_json(self, path: str) -> Any:
        """GET `path`, retrying only what is safe to repeat. Raises ApiError."""
        if not self._api_key:
            raise ApiError(
                "unauthorized",
                "MCP_API_KEY is not set for this MCP server (set it in the client's config).",
            )
        for attempt in range(self._max_retries + 1):
            try:
                return await self._once(path)
            except ApiError as error:
                if not error.retryable or attempt == self._max_retries:
                    raise
                await asyncio.sleep(self._backoff * 2**attempt)
        raise AssertionError("unreachable: the loop returns or raises")  # keeps mypy happy

    async def _once(self, path: str) -> Any:
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                headers={"X-API-Key": self._api_key},
                timeout=self._timeout,
                transport=self._transport,
            ) as http:
                response = await http.get(path)
        except httpx.TimeoutException as exc:
            raise ApiError(
                "timeout", f"The API did not answer within {self._timeout:.0f}s."
            ) from exc
        except httpx.TransportError as exc:
            # `repr(exc)` can contain the URL but never the headers, so the key stays out.
            raise ApiError(
                "unreachable",
                f"Could not reach the Stock Scout API at {self._base_url} (is it running?) "
                f"({type(exc).__name__})",
                retryable=True,
            ) from exc

        status = response.status_code
        if status in (401, 403):
            raise ApiError("unauthorized", "The API rejected the key (check MCP_API_KEY).")
        if status == 404:
            raise ApiError("not_found", "The API has nothing at that address.")
        if status >= 500:
            raise ApiError(
                "server_error",
                f"The API failed (HTTP {status}).",
                retryable=status in RETRY_STATUSES,
            )
        if status >= 400:
            raise ApiError("server_error", f"The API refused the request (HTTP {status}).")
        try:
            return response.json()
        except ValueError as exc:
            raise ApiError("bad_response", "The API did not return JSON.") from exc
