from abc import ABC, abstractmethod


class EmbeddingProvider(ABC):
    """Turns text into vectors. Real (a local model) or fake (tests) --
    services depend on this interface only, so the model is swappable.

    `embed` is a plain sync method, unlike the SEC/market-data clients:
    running a local model is CPU-bound work, not an outbound HTTP call, and
    CLAUDE.md reserves async for outbound HTTP. Async callers wrap it with
    `run_in_threadpool`; sync routes call it directly.
    """

    name: str
    dimensions: int

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """One vector per input text, each `dimensions` long and L2-normalized
        (so cosine similarity and dot product agree).
        """
