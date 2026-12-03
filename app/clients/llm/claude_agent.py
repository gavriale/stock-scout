import asyncio
from typing import Any

import httpx

from app.clients.llm.agent_model import AgentModel, ModelTurn, Usage
from app.config import settings
from app.core.exceptions import LlmNotConfiguredError, UpstreamProviderError
from app.services.config_models import ValuationAiConfig

_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
_API_VERSION = "2023-06-01"
_RETRY_STATUS = {429, 500, 502, 503, 529}


class ClaudeAgentModel(AgentModel):
    """The Messages API over plain httpx with tools, prompt-cache markers and the cache's usage,
    like `ClaudeLlmClient` (no SDK dependency). Needs ANTHROPIC_API_KEY.

    A request that fails with 429/5xx/529 is retried a couple of times; anything else fails at once,
    because a retried request that already ran is a request billed twice.
    `transport` exists only so tests can hand in httpx.MockTransport.
    """

    def __init__(
        self,
        config: ValuationAiConfig,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key or settings.anthropic_api_key
        if not self._api_key:
            raise LlmNotConfiguredError(
                "VALUATION_AI_PROVIDER=claude needs ANTHROPIC_API_KEY (a paid API key, separate "
                "from a Claude.ai subscription)."
            )
        self._config = config
        self._transport = transport
        self.name = f"claude:{config.model}"

    async def turn(
        self,
        system: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
    ) -> ModelTurn:
        body: dict[str, Any] = {
            "model": self._config.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
            "output_config": {"effort": self._config.limits.effort},
        }
        if tools:
            body["tools"] = tools
        headers = {"x-api-key": str(self._api_key), "anthropic-version": _API_VERSION}
        response = await self._post(body, headers)
        try:
            reply = response.json()
            content = list(reply["content"])
            stop_reason = str(reply["stop_reason"])
        except (ValueError, KeyError, TypeError) as exc:
            raise UpstreamProviderError("Anthropic API returned an unexpected body") from exc
        if stop_reason == "refusal":
            raise UpstreamProviderError(
                "Anthropic declined this request (stop_reason refusal): "
                f"{reply.get('stop_details')}"
            )
        return ModelTurn(content, stop_reason, _usage(reply.get("usage")))

    async def _post(self, body: dict[str, Any], headers: dict[str, str]) -> httpx.Response:
        attempts = self._config.limits.http_retries + 1
        for attempt in range(attempts):
            try:
                async with httpx.AsyncClient(
                    timeout=self._config.limits.timeout_seconds, transport=self._transport
                ) as http:
                    response = await http.post(_MESSAGES_URL, json=body, headers=headers)
            except httpx.HTTPError as exc:
                raise UpstreamProviderError(f"Anthropic API request failed: {exc!r}") from exc
            if response.status_code == 200:
                return response
            if response.status_code in _RETRY_STATUS and attempt + 1 < attempts:
                await asyncio.sleep(2.0 * (attempt + 1))
                continue
            raise UpstreamProviderError(
                f"Anthropic API returned HTTP {response.status_code}: {response.text[:300]}"
            )
        raise UpstreamProviderError("Anthropic API request failed")  # unreachable: loop returns


def _usage(raw: Any) -> Usage:
    """Billing is by tokens; a missing usage block counts as 0 rather than failing a good reply."""
    if not isinstance(raw, dict):
        return Usage()
    server = raw.get("server_tool_use")
    searches = server.get("web_search_requests", 0) if isinstance(server, dict) else 0
    return Usage(
        input_tokens=int(raw.get("input_tokens") or 0),
        output_tokens=int(raw.get("output_tokens") or 0),
        cache_write_tokens=int(raw.get("cache_creation_input_tokens") or 0),
        cache_read_tokens=int(raw.get("cache_read_input_tokens") or 0),
        web_searches=int(searches or 0),
    )
