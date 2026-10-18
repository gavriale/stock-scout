import hashlib
import math
import re

from app.clients.embeddings.base import EmbeddingProvider


class FakeEmbeddingProvider(EmbeddingProvider):
    """Deterministic bag-of-words embedding: no model, no download, no
    network. Each word is hashed to one of `dimensions` slots, so two texts
    that share words get similar vectors -- crude, but enough for tests to
    check that retrieval ranks the chunk containing the query's words first.
    It has no semantic understanding ("car" and "automobile" are unrelated);
    use the "local" provider for that.
    """

    name = "fake-hash"

    def __init__(self, dimensions: int = 384) -> None:
        self.dimensions = dimensions

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            # md5 rather than Python's hash(): hash() of a str is randomized
            # per process, which would make vectors differ between runs.
            digest = hashlib.md5(word.encode()).digest()
            vector[int.from_bytes(digest[:4], "big") % self.dimensions] += 1.0
        norm = math.sqrt(sum(x * x for x in vector))
        if norm == 0:
            return vector
        return [x / norm for x in vector]
