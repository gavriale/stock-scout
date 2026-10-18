from typing import Any

from app.clients.embeddings.base import EmbeddingProvider
from app.config import settings


class SentenceTransformerEmbeddingProvider(EmbeddingProvider):
    """Real embeddings from a local sentence-transformers model (default
    BAAI/bge-small-en-v1.5, 384 dimensions). Runs in-process on CPU: no API
    key, no per-call cost. The first use downloads the model (~130MB) from
    Hugging Face into a local cache.

    The model is loaded lazily on first `embed()` call, not in __init__, so
    building the app (and every request that doesn't embed) stays fast --
    loading takes seconds. Kept on the instance, but note `get_embedding_
    provider` is cached so the whole process shares one instance.
    """

    dimensions = 384

    def __init__(self, model_name: str | None = None) -> None:
        self._model_name = model_name or settings.embedding_model_name
        self.name = self._model_name
        self._model: Any = None

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self._model is None:
            # Imported here so that importing this module (and therefore the
            # app) doesn't pay PyTorch's multi-second import cost unless the
            # real model is actually used.
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self._model_name)
        vectors = self._model.encode(texts, normalize_embeddings=True)
        return [[float(x) for x in vector] for vector in vectors]
