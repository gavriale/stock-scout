"""Compare vector-only, keyword-only and hybrid search for ONE section. No database, no tokens.

    python -m app.scripts.tune_hybrid [--top-k 3] [--chunk-size 1500]

For each company prints the rank of the first right passage (1 = best; OK = within top_k; - = not
found) for: the section's current vector query alone, each keyword query alone, and the vector
ranking fused with each keyword ranking. A change is only worth adopting if it works on every
company; the last two columns count passes in the tune and holdout groups.
"""

import argparse
from pathlib import Path

import yaml
from pydantic import BaseModel

from app.clients.embeddings.sentence_transformer import SentenceTransformerEmbeddingProvider
from app.scripts.tune_retrieval import CachingEmbedder
from app.scripts.tune_section import Indexed, cell, first_right, index, ranking
from app.services.config_loader import load_brief_config
from app.services.keyword_rank import bm25_rank, fuse

EVAL_PATH = Path("data/eval/real_revenue_section.yaml")


class Company(BaseModel):
    split: str  # "tune" or "holdout"
    html: str
    good_if_any: list[str]


class KeywordSearch(BaseModel):
    terms: list[str]
    fold_plurals: bool


class HybridEval(BaseModel):
    version: str
    section: str
    item: str
    companies: dict[str, Company]
    vector_query: str
    keywords: dict[str, KeywordSearch]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunk-size", type=int, default=1500)
    parser.add_argument("--top-k", type=int, default=None)
    args = parser.parse_args()

    spec = HybridEval.model_validate(yaml.safe_load(EVAL_PATH.read_text(encoding="utf-8")))
    config = {s.id: s for s in load_brief_config().sections}[spec.section]
    top_k = args.top_k or config.top_k
    embedder = CachingEmbedder(SentenceTransformerEmbeddingProvider())
    indexes: dict[str, Indexed] = {
        name: index(Path(c.html).read_text(encoding="utf-8"), args.chunk_size, spec.item, embedder)
        for name, c in spec.companies.items()
    }
    names = list(spec.companies)
    print(f"section {spec.section}, Item {spec.item}, chunks of {args.chunk_size}, top_k={top_k}")
    print(f"  {'search':<28}" + "".join(f"{n:>8}" for n in names) + "   tune  holdout")

    def show(label: str, orders: dict[str, list[int]]) -> None:
        ranks = {
            n: first_right(orders[n], indexes[n], spec.companies[n].good_if_any) for n in names
        }
        passed = {n: (r := ranks[n]) is not None and r <= top_k for n in names}
        counts = {}
        for split in ("tune", "holdout"):
            members = [n for n in names if spec.companies[n].split == split]
            counts[split] = f"{sum(passed[n] for n in members)}/{len(members)}"
        cells = "".join(f"{cell(ranks[n], top_k):>8}" for n in names)
        print(f"  {label:<28}{cells}   {counts['tune']:>4}  {counts['holdout']:>7}")

    vector = {n: ranking(spec.vector_query, indexes[n], embedder) for n in names}
    show("vector (current query)", vector)
    for label, search in spec.keywords.items():
        texts = {n: [c.text for c in indexes[n].chunks] for n in names}
        keyword = {n: bm25_rank(search.terms, texts[n], search.fold_plurals) for n in names}
        show(f"keyword: {label}", keyword)
        show(f"hybrid:  vector + {label}", {n: fuse([vector[n], keyword[n]]) for n in names})


if __name__ == "__main__":
    main()
