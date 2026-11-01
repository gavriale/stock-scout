from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class LlmResult:
    """What a model call returned: the text, and what the call cost in tokens.
    Tokens are how the provider bills, so they are reported with every call.
    """

    text: str
    input_tokens: int = 0
    output_tokens: int = 0


class LlmClient(ABC):
    """Writes text from a prompt. Real (Anthropic) or fake (tests) -- services
    depend on this interface only, like the SEC, market-data and embedding
    clients.

    `async` because the real implementation is an outbound HTTP call
    (CLAUDE.md: async is for outbound HTTP only).
    """

    name: str

    @abstractmethod
    async def complete(self, system: str, user: str) -> LlmResult:
        """The model's reply and its token usage. Raises UpstreamProviderError
        if the provider fails or returns nothing usable -- never an empty guess.
        """
