from abc import ABC, abstractmethod


class LlmClient(ABC):
    """Writes text from a prompt. Real (Anthropic) or fake (tests) -- services
    depend on this interface only, like the SEC, market-data and embedding
    clients.

    `async` because the real implementation is an outbound HTTP call
    (CLAUDE.md: async is for outbound HTTP only).
    """

    name: str

    @abstractmethod
    async def complete(self, system: str, user: str) -> str:
        """The model's reply as plain text. Raises UpstreamProviderError if
        the provider fails or returns nothing usable -- never an empty guess.
        """
