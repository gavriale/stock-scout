"""The 10-K the research agent searches: `search_filing(query, item, k)` returns the few passages
that answer one question, each labelled so the model can cite it.

Why search instead of reading: the model is billed for every token in its context, on every turn,
and a 10-K runs to hundreds of thousands of tokens. Retrieval hands over only what a question needs
(RAG: retrieval-augmented generation). The ranking is hybrid: a vector ranking (embeddings, cosine
similarity) and a keyword ranking (BM25) are merged with reciprocal rank fusion (`keyword_rank`), so
a passage that is similar in meaning OR contains the query's words can win.

Two stores, one interface (`PassageStore`):
- the stored filing: when the company's 10-K is already in the database (the brief feature put it
  there), the vector ranking is the existing pgvector query (`filing_repo.search_chunks`);
- an in-memory copy: for any other ticker the 10-K is downloaded, split and chunked exactly as
  ingest does, embedded once, and searched in memory. Nothing is written to the database (the
  report endpoint stores nothing).

A passage's label is `{item}.{chunk_index}`, such as `1A.14`; `chunk_index` is the chunk's position
in the whole filing, the same number the stored chunk has. The labels the model has been shown are
the only ones it may cite (`FilingPassages.shown`).
"""

from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy.orm import Session

from app.clients.embeddings.base import EmbeddingProvider
from app.clients.sec import SecFilingClient
from app.clients.sec.base import FilingRef
from app.config import settings
from app.models.filing import Filing
from app.repositories import filing_repo
from app.services import keyword_rank
from app.services.chunker import chunk_text
from app.services.config_models import AiFilingConfig
from app.services.filing_parser import html_to_text, split_sections

# Words that say nothing about which passage is wanted; the keyword ranking ignores them.
_STOP = frozenset(
    "a an and are as at be by for from how in is it its of on or that the this to what which "
    "with does do company companies about into their they".split()
)
VECTOR_POOL = 30  # how many vector matches go into the fusion (the keyword ranking is unbounded)


@dataclass(frozen=True)
class Passage:
    label: str  # "1A.14": Item and the chunk's position in the filing
    item: str
    text: str


class PassageStore(Protocol):
    def passages(self, item: str) -> list[Passage]:
        """Every passage of one Item, in reading order."""
        ...

    def vector_order(self, item: str, query_vector: list[float], limit: int) -> list[int]:
        """Positions in `passages(item)` of the closest passages by cosine, best first."""
        ...


class MemoryStore:
    """A 10-K's chunks held in memory. Vectors are computed on the first search and kept."""

    def __init__(self, passages: dict[str, list[Passage]], embedder: EmbeddingProvider) -> None:
        self._passages = passages
        self._embedder = embedder
        self._vectors: dict[str, list[list[float]]] | None = None

    def passages(self, item: str) -> list[Passage]:
        return self._passages.get(item, [])

    def vector_order(self, item: str, query_vector: list[float], limit: int) -> list[int]:
        if self._vectors is None:
            everything = [p for ps in self._passages.values() for p in ps]
            embedded = self._embedder.embed([p.text for p in everything])
            by_label = {p.label: v for p, v in zip(everything, embedded, strict=True)}
            self._vectors = {
                it: [by_label[p.label] for p in ps] for it, ps in self._passages.items()
            }
        scores = [
            sum(a * b for a, b in zip(query_vector, vector, strict=True))
            for vector in self._vectors.get(item, [])
        ]  # vectors are L2-normalised, so the dot product is the cosine similarity
        return sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:limit]


class StoredStore:
    """The filing in the database: pgvector does the vector ranking."""

    def __init__(self, db: Session, filing: Filing) -> None:
        self._db = db
        self._filing_id = filing.id
        self._cache: dict[str, list[Passage]] = {}
        self._ids: dict[str, list[int]] = {}

    def passages(self, item: str) -> list[Passage]:
        if item not in self._cache:
            chunks = filing_repo.get_chunks(self._db, filing_id=self._filing_id, section_item=item)
            self._cache[item] = [Passage(f"{item}.{c.chunk_index}", item, c.text) for c in chunks]
            self._ids[item] = [c.id for c in chunks]
        return self._cache[item]

    def vector_order(self, item: str, query_vector: list[float], limit: int) -> list[int]:
        self.passages(item)
        position = {chunk_id: i for i, chunk_id in enumerate(self._ids[item])}
        matches = filing_repo.search_chunks(
            self._db,
            filing_id=self._filing_id,
            query_embedding=query_vector,
            limit=limit,
            section_item=item,
        )
        return [position[m.chunk.id] for m in matches]


def query_terms(query: str) -> list[str]:
    """The words of a question that can single out a passage (the keyword ranking's terms)."""
    return [w for w in keyword_rank.tokens(query) if len(w) > 2 and w not in _STOP]


@dataclass
class FilingPassages:
    """What `search_filing` searches, and what it has shown so far."""

    store: PassageStore
    embedder: EmbeddingProvider
    ref: FilingRef | None = None
    origin: str = ""  # a sentence for the report's notes: where the passages came from
    missing: list[str] = field(default_factory=list)  # Items with no usable text
    shown: set[str] = field(default_factory=set)  # labels returned by a search: the citable ones

    def has_item(self, item: str) -> bool:
        return bool(self.store.passages(item))

    def search(self, query: str, item: str, k: int) -> list[Passage]:
        """The `k` best passages of one Item for `query`: vector ranking fused with keyword
        ranking. Their labels become citable."""
        passages = self.store.passages(item)
        if not passages or k < 1:
            return []
        vector = self.embedder.embed([query])[0]
        by_meaning = self.store.vector_order(item, vector, max(VECTOR_POOL, k))
        by_words = keyword_rank.bm25_rank(
            query_terms(query), [p.text for p in passages], fold_plurals=True
        )
        order = keyword_rank.fuse([by_meaning, by_words]) if by_words else by_meaning
        found = [passages[i] for i in order[:k]]
        self.shown.update(p.label for p in found)
        return found


def format_passages(found: list[Passage]) -> str:
    return "\n\n".join(f"[{p.label}] {p.text}" for p in found)


def passages_from_html(
    html: str, config: AiFilingConfig
) -> tuple[dict[str, list[Passage]], list[str]]:
    """Split a 10-K, chunk its Items as ingest does (so `chunk_index` matches a stored copy), and
    keep the Items the agent may search. Returns the passages and the Items with no usable text."""
    parsed = split_sections(html_to_text(html))
    by_item: dict[str, list[Passage]] = {}
    position = 0  # chunk_index runs over the whole filing, Item after Item
    for section in parsed.sections:
        for text in chunk_text(section.text, settings.chunk_max_chars):
            if section.item in config.items:
                by_item.setdefault(section.item, []).append(
                    Passage(f"{section.item}.{position}", section.item, text)
                )
            position += 1
    missing = [item for item in config.items if item not in by_item]
    return by_item, missing


async def load_filing_passages(
    sec_client: SecFilingClient,
    cik: str,
    config: AiFilingConfig,
    embedder: EmbeddingProvider,
) -> FilingPassages:
    """Download the latest 10-K and index it in memory. One request for the filing list and one for
    the document. Raises FilingNotFoundError / UpstreamProviderError like the client does."""
    ref = await sec_client.get_latest_10k_ref(cik)
    html = await sec_client.download_document(ref)
    by_item, missing = passages_from_html(html, config)
    return FilingPassages(
        store=MemoryStore(by_item, embedder),
        embedder=embedder,
        ref=ref,
        origin=f"10-K {ref.accession_number}, downloaded and indexed in memory",
        missing=missing,
    )


def stored_filing_passages(
    db: Session, filing: Filing, config: AiFilingConfig, embedder: EmbeddingProvider
) -> FilingPassages:
    """The same, over a filing already in the database (searched with pgvector)."""
    store = StoredStore(db, filing)
    missing = [item for item in config.items if not store.passages(item)]
    return FilingPassages(
        store=store,
        embedder=embedder,
        origin=f"10-K {filing.accession_number}, the stored copy (pgvector)",
        missing=missing,
    )
