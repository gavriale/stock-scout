"""Measures how good retrieval is, without a database or an LLM.

The idea: write down questions whose answers you know, run the same
parse -> chunk -> embed -> rank steps the app uses, and count how often the
right passage comes back near the top. Then you can change one thing (chunk
size, embedding model, section filter) and see a number move instead of
guessing.

Ranking here is a plain dot product in Python. That is the same arithmetic
the database does: our vectors are L2-normalized, so cosine similarity equals
the dot product, and pgvector's `<=>` orders by 1 - cosine similarity. The
database adds an index to make it fast on millions of rows; it does not
change which chunks win (up to the index's small approximation).
"""

from dataclasses import dataclass, field

from pydantic import BaseModel

from app.clients.embeddings.base import EmbeddingProvider
from app.services.chunker import chunk_text
from app.services.filing_parser import html_to_text, split_sections


class EvalQuestion(BaseModel):
    question: str
    answerable: bool = True
    expected_item: str | None = None  # the 10-K Item the answer lives in
    must_contain: str | None = None  # text that must appear in a correct chunk
    note: str = ""


class EvalQuestionSet(BaseModel):
    version: str
    questions: list[EvalQuestion]


@dataclass
class EvalChunk:
    item: str  # "1A"
    text: str


@dataclass
class QuestionResult:
    question: EvalQuestion
    rank: int | None  # 1 = best; None = no retrieved chunk contained the answer text
    top_similarity: float
    top_item: str  # which Item the best-ranked chunk came from
    answer_in_corpus: bool  # False = chunking split the answer text across two chunks

    def hit(self, k: int) -> bool:
        return self.rank is not None and self.rank <= k


@dataclass
class EvalSummary:
    chunk_count: int
    results: list[QuestionResult] = field(default_factory=list)

    def _answerable(self) -> list[QuestionResult]:
        return [r for r in self.results if r.question.answerable]

    def hit_rate(self, k: int) -> float:
        rows = self._answerable()
        return sum(r.hit(k) for r in rows) / len(rows) if rows else 0.0

    def chance_hit_rate(self, k: int) -> float:
        """What picking k chunks at random would score (assuming one correct
        chunk). With 6 chunks in total, "top 3" is a 50% coin flip, so a hit
        rate only means something next to this number.
        """
        return min(1.0, k / self.chunk_count) if self.chunk_count else 0.0

    def mrr(self) -> float:
        """Mean reciprocal rank: 1 if the answer is ranked first, 1/2 if
        second, 1/3 if third, ... 0 if never found. Rewards ranking it high,
        not just somewhere in the top k.
        """
        rows = self._answerable()
        return sum(1 / r.rank for r in rows if r.rank) / len(rows) if rows else 0.0

    def mean_top_similarity(self, answerable: bool) -> float:
        rows = [r for r in self.results if r.question.answerable == answerable]
        return sum(r.top_similarity for r in rows) / len(rows) if rows else 0.0


def build_chunks(html: str, max_chars: int) -> list[EvalChunk]:
    """The app's real ingestion steps (html_to_text -> split_sections ->
    chunk_text), minus the database."""
    parsed = split_sections(html_to_text(html))
    return [
        EvalChunk(item=section.item, text=piece)
        for section in parsed.sections
        for piece in chunk_text(section.text, max_chars)
    ]


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def evaluate(
    chunks: list[EvalChunk],
    questions: list[EvalQuestion],
    embedder: EmbeddingProvider,
    restrict_to_section: bool = False,
) -> EvalSummary:
    """Rank every chunk for every question and record where the right one lands.

    `restrict_to_section=True` only considers chunks from the question's
    `expected_item`, which is what the brief does (each section searches one
    Item). It shows how much a filter helps, but note it cheats a little: in
    real use you must know which Item to search.
    """
    chunk_vectors = embedder.embed([c.text for c in chunks])
    summary = EvalSummary(chunk_count=len(chunks))

    for q in questions:
        query_vector = embedder.embed([q.question])[0]
        scored = [
            (_dot(query_vector, vector), chunk)
            for vector, chunk in zip(chunk_vectors, chunks, strict=True)
            if not (restrict_to_section and q.expected_item and chunk.item != q.expected_item)
        ]
        scored.sort(key=lambda pair: pair[0], reverse=True)

        phrase = q.must_contain.lower() if q.must_contain else None
        rank = None
        if phrase:
            for position, (_, chunk) in enumerate(scored, start=1):
                if phrase in chunk.text.lower():
                    rank = position
                    break
        answer_in_corpus = phrase is None or any(phrase in c.text.lower() for c in chunks)
        summary.results.append(
            QuestionResult(
                question=q,
                rank=rank,
                top_similarity=scored[0][0] if scored else 0.0,
                top_item=scored[0][1].item if scored else "",
                answer_in_corpus=answer_in_corpus,
            )
        )
    return summary
