"""Tune ONE brief section's search query across several real filings. No database, no tokens.

    python -m app.scripts.fetch_filing_html LEU --cik 0001065059
    python -m app.scripts.fetch_filing_html BWXT --cik 0001486957
    python -m app.scripts.tune_section [--top-k 2] [--chunk-size 1500]

For each wording it prints the rank of the first right passage on every company
(1 = best; OK = within the section's top_k; - = not found), searching only the section's
Item as the brief does. It also tries MULTI-QUERY: run two queries and merge the two rankings
with reciprocal rank fusion, which rewards a passage that either query ranks highly.

A wording is only worth adopting if it works on all the companies, not just one.
"""

import argparse
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel

from app.clients.embeddings.base import EmbeddingProvider
from app.clients.embeddings.sentence_transformer import SentenceTransformerEmbeddingProvider
from app.scripts.tune_retrieval import CachingEmbedder
from app.services.config_loader import load_brief_config
from app.services.filing_parser import html_to_text, split_sections
from app.services.retrieval_eval import EvalChunk, build_chunks

SECTION_PATH = Path("data/eval/real_changes_section.yaml")
RRF_K = 60  # the usual constant in reciprocal rank fusion; it only softens the first ranks


class Company(BaseModel):
    html: str
    good_if_any: list[str]


class SectionEval(BaseModel):
    version: str
    section: str
    item: str
    companies: dict[str, Company]
    variants: dict[str, str]
    multi: dict[str, list[str]]


@dataclass
class Indexed:
    chunks: list[EvalChunk]
    vectors: list[list[float]]


def index(html: str, size: int, item: str, embedder: EmbeddingProvider) -> Indexed:
    chunks = [c for c in build_chunks(html, size) if c.item == item]
    return Indexed(chunks, embedder.embed([c.text for c in chunks]))


def ranking(query: str, indexed: Indexed, embedder: EmbeddingProvider) -> list[int]:
    """Chunk positions, best match first."""
    q = embedder.embed([query])[0]
    scores = [sum(a * b for a, b in zip(q, v, strict=True)) for v in indexed.vectors]
    return sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)


def fuse(rankings: list[list[int]]) -> list[int]:
    """Reciprocal rank fusion: score = sum of 1/(k + rank) over the rankings."""
    score: dict[int, float] = {}
    for order in rankings:
        for rank, position in enumerate(order, start=1):
            score[position] = score.get(position, 0.0) + 1.0 / (RRF_K + rank)
    return sorted(score, key=lambda p: score[p], reverse=True)


def first_right(order: list[int], indexed: Indexed, phrases: list[str]) -> int | None:
    wanted = [p.lower() for p in phrases]
    for rank, position in enumerate(order, start=1):
        if any(p in indexed.chunks[position].text.lower() for p in wanted):
            return rank
    return None


def coverage(order: list[int], indexed: Indexed, phrases: list[str], k: int) -> int:
    """How many DIFFERENT right answers appear in the top k chunks. A section that should explain
    revenue, profit and cash flow is better served by a query whose top results cover all three
    than by one that finds only the cash-flow passage, so rank alone would flatter it."""
    top_text = " ".join(indexed.chunks[p].text.lower() for p in order[:k])
    return sum(1 for phrase in phrases if phrase.lower() in top_text)


def validate(spec: SectionEval) -> None:
    missing = []
    for name, company in spec.companies.items():
        parsed = split_sections(html_to_text(Path(company.html).read_text(encoding="utf-8")))
        text = next((s.text.lower() for s in parsed.sections if s.item == spec.item), "")
        missing += [f"{name}: {p!r}" for p in company.good_if_any if p.lower() not in text]
    if missing:
        raise SystemExit(
            "These answer phrases are not in the documents:\n  " + "\n  ".join(missing)
        )


def cell(rank: int | None, top_k: int) -> str:
    return "-" if rank is None else f"{rank}{' OK' if rank <= top_k else ''}"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--chunk-size", type=int, default=1500)
    parser.add_argument(
        "--top-k", type=int, default=None, help="default: the section's top_k in brief.yaml"
    )
    args = parser.parse_args()

    spec = SectionEval.model_validate(yaml.safe_load(SECTION_PATH.read_text(encoding="utf-8")))
    validate(spec)
    config = {s.id: s for s in load_brief_config().sections}[spec.section]
    top_k = args.top_k or config.top_k
    queries = {"current": config.query or "", **spec.variants}

    embedder = CachingEmbedder(SentenceTransformerEmbeddingProvider())
    indexes = {
        name: index(Path(c.html).read_text(encoding="utf-8"), args.chunk_size, spec.item, embedder)
        for name, c in spec.companies.items()
    }
    print(f"section {spec.section}, Item {spec.item}, chunks of {args.chunk_size}, top_k={top_k}")
    print("answer phrases verified in every document\n")
    names = list(spec.companies)
    print(
        "  each cell: rank of the first right passage | right answers covered in the top k and in"
    )
    print("  the top 4, out of 3 (the section should cover several kinds of change, not one)")
    print(f"  {'wording':<24}" + "".join(f"{n:>22}" for n in names) + "   works on all?")

    def show(label: str, orders: dict[str, list[int]]) -> None:
        ranks = {
            n: first_right(orders[n], indexes[n], spec.companies[n].good_if_any) for n in names
        }
        ok = all(r is not None and r <= top_k for r in ranks.values())
        cells = []
        for n in names:
            phrases = spec.companies[n].good_if_any
            at_k = coverage(orders[n], indexes[n], phrases, top_k)
            at_4 = coverage(orders[n], indexes[n], phrases, 4)
            cells.append(f"{cell(ranks[n], top_k):>7} |{at_k}/{len(phrases)} {at_4}/{len(phrases)}")
        print(f"  {label:<24}" + "".join(f"{c:>22}" for c in cells) + f"   {'YES' if ok else ''}")

    for label, query in queries.items():
        show(label, {n: ranking(query, indexes[n], embedder) for n in names})
    print("  -- multi-query (merged) --")
    for label, parts in spec.multi.items():
        show(
            label,
            {n: fuse([ranking(queries[p], indexes[n], embedder) for p in parts]) for n in names},
        )


if __name__ == "__main__":
    main()
