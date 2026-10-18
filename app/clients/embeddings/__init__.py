from functools import lru_cache

from app.clients.embeddings.base import EmbeddingProvider
from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.embeddings.sentence_transformer import SentenceTransformerEmbeddingProvider
from app.config import settings


@lru_cache
def get_embedding_provider() -> EmbeddingProvider:
    """FastAPI dependency, same pattern as the other client factories --
    except cached, because the real provider holds a loaded model that is
    expensive to rebuild per request.
    """
    if settings.embedding_provider == "local":
        return SentenceTransformerEmbeddingProvider()
    return FakeEmbeddingProvider()


__all__ = ["EmbeddingProvider", "get_embedding_provider"]
