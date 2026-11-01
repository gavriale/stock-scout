import httpx

from app.clients.llm.base import LlmClient, LlmResult
from app.config import settings
from app.core.exceptions import LlmNotConfiguredError, UpstreamProviderError

_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
_API_VERSION = "2023-06-01"


class ClaudeLlmClient(LlmClient):
    """Anthropic Messages API over plain httpx, like the other clients here
    (no extra SDK dependency). Needs ANTHROPIC_API_KEY. No retries yet: the
    agent slice adds retry/backoff for every external call in one place.

    `transport` exists only so tests can hand in httpx.MockTransport.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
        timeout_seconds: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key or settings.anthropic_api_key
        if not self._api_key:
            raise LlmNotConfiguredError(
                "BRIEF_PROVIDER=claude needs ANTHROPIC_API_KEY. Use BRIEF_PROVIDER=extractive "
                "to build briefs without an LLM."
            )
        self._model = model or settings.llm_model
        self._max_tokens = max_tokens or settings.llm_max_tokens
        self._timeout = timeout_seconds or settings.llm_timeout_seconds
        self._transport = transport
        self.name = f"claude:{self._model}"

    async def complete(self, system: str, user: str) -> LlmResult:
        body = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        headers = {"x-api-key": str(self._api_key), "anthropic-version": _API_VERSION}
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as http:
                response = await http.post(_MESSAGES_URL, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise UpstreamProviderError(f"Anthropic API request failed: {exc!r}") from exc

        if response.status_code != 200:
            raise UpstreamProviderError(
                f"Anthropic API returned HTTP {response.status_code}: {response.text[:200]}"
            )
        try:
            reply = response.json()
            text = "".join(b["text"] for b in reply["content"] if b.get("type") == "text")
        except (ValueError, KeyError, TypeError) as exc:
            raise UpstreamProviderError("Anthropic API returned an unexpected body") from exc
        if not text.strip():
            raise UpstreamProviderError("Anthropic API returned an empty reply")
        # Billing is by tokens. A missing usage block counts as 0 rather than failing a good reply.
        usage = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
        return LlmResult(
            text=text,
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
        )
