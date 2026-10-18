import math

from app.clients.embeddings.fake import FakeEmbeddingProvider


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_vectors_have_the_configured_size_and_unit_length() -> None:
    provider = FakeEmbeddingProvider()

    [vector] = provider.embed(["uranium enrichment capacity"])

    assert len(vector) == provider.dimensions == 384
    assert math.isclose(_dot(vector, vector), 1.0, rel_tol=1e-9)


def test_same_text_gives_the_same_vector_every_time() -> None:
    provider = FakeEmbeddingProvider()

    first = provider.embed(["customer concentration risk"])
    second = FakeEmbeddingProvider().embed(["customer concentration risk"])

    assert first == second


def test_texts_sharing_words_are_more_similar_than_unrelated_ones() -> None:
    provider = FakeEmbeddingProvider()
    query, related, unrelated = provider.embed(
        [
            "customer concentration risk",
            "A few customers account for most revenue, a concentration risk.",
            "Interest rate exposure on variable-rate borrowings.",
        ]
    )

    assert _dot(query, related) > _dot(query, unrelated)


def test_empty_text_gives_a_zero_vector_not_a_crash() -> None:
    [vector] = FakeEmbeddingProvider().embed([""])

    assert all(x == 0.0 for x in vector)
