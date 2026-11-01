"""Retrieval tuning experiments on a REAL filing (LEU's 10-K). No database, no tokens.

    python -m app.scripts.fetch_filing_html LEU --cik 0001065059     # once
    python -m app.scripts.tune_retrieval                             # all experiments
    python -m app.scripts.tune_retrieval --experiments 1,5           # just some

The experiments (each changes ONE thing and reports the tune and hold-out questions
separately, so a setting chosen on "tune" is checked on questions it never saw):
  1  chunk size, with and without searching only the question's Item
  2  the optional query instruction of the BGE model
  3  overlap between chunks (an experiment here; the app's chunker has none)
  4  how many results to take (top-k)
  5  the wording of each brief section's search query

Before running anything it checks that every answer phrase really appears in the document.
"""

import argparse
from functools import cache
from pathlib import Path

import yaml
from pydantic import BaseModel

from app.clients.embeddings.base import EmbeddingProvider
from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.embeddings.sentence_transformer import SentenceTransformerEmbeddingProvider
from app.services.config_loader import load_brief_config
from app.services.filing_parser import html_to_text, split_sections
from app.services.retrieval_eval import (
    EvalChunk,
    EvalQuestion,
    EvalQuestionSet,
    EvalSummary,
    build_chunks,
    evaluate,
)

HTML_PATH = Path("data/eval/real/leu_10k.html")
QUESTIONS_PATH = Path("data/eval/real_leu_questions.yaml")
BRIEF_QUERIES_PATH = Path("data/eval/real_leu_brief_queries.yaml")
BGE_PREFIX = "Represent this sentence for searching relevant passages: "
CURRENT_SIZE = 1500  # the app's default chunk_max_chars today


class BriefSectionSpec(BaseModel):
    item: str
    good_if_any: list[str]
    variants: dict[str, str]


class BriefQueries(BaseModel):
    version: str
    sections: dict[str, BriefSectionSpec]


class CachingEmbedder(EmbeddingProvider):
    """Remembers every vector, so a text shared by several experiments (the same chunk,
    the same question) is embedded once. Same model, same numbers, just faster."""

    def __init__(self, inner: EmbeddingProvider) -> None:
        self._inner = inner
        self.name = inner.name
        self.dimensions = inner.dimensions
        self._cache: dict[str, list[float]] = {}

    def embed(self, texts: list[str]) -> list[list[float]]:
        missing = [t for t in dict.fromkeys(texts) if t not in self._cache]
        if missing:
            for text, vector in zip(missing, self._inner.embed(missing), strict=True):
                self._cache[text] = vector
        return [self._cache[t] for t in texts]


@cache
def chunks_for(size: int, overlap: int = 0) -> tuple[EvalChunk, ...]:
    return tuple(build_chunks(HTML_PATH.read_text(encoding="utf-8"), size, overlap))


def validate(questions: list[EvalQuestion], brief: BriefQueries) -> None:
    """Every answer phrase must be in the document, in the Item it is filed under."""
    parsed = split_sections(html_to_text(HTML_PATH.read_text(encoding="utf-8")))
    text = {s.item: s.text.lower() for s in parsed.sections}
    problems = []
    for q in questions:
        for phrase in q.phrases():
            if phrase not in text.get(q.expected_item or "", ""):
                problems.append(f"Item {q.expected_item}: {phrase!r}")
    for name, spec in brief.sections.items():
        for phrase in spec.good_if_any:
            if phrase.lower() not in text.get(spec.item, ""):
                problems.append(f"brief section {name}, Item {spec.item}: {phrase!r}")
    if problems:
        raise SystemExit(
            "These answer phrases are not in the document:\n  " + "\n  ".join(problems)
        )


def row(summary: EvalSummary) -> str:
    return f"{summary.hit_rate(1):.2f}  {summary.hit_rate(3):.2f}  {summary.mrr():.2f}"


def report(label: str, summary: EvalSummary) -> None:
    tune, holdout = summary.where("tune"), summary.where("holdout")
    print(
        f"  {label:<34} chunks={summary.chunk_count:<5} split={summary.split_answers():<2} | "
        f"TUNE hit@1/@3/MRR {row(tune)} | HOLDOUT {row(holdout)}"
    )


def experiment_1(embedder: EmbeddingProvider, questions: list[EvalQuestion]) -> None:
    print("\n== 1. Chunk size, and searching only the question's Item (the brief does this)")
    for restrict in (True, False):
        for size in (400, 800, CURRENT_SIZE, 3000):
            summary = evaluate(list(chunks_for(size)), questions, embedder, restrict)
            report(f"{size} chars, {'Item only' if restrict else 'whole filing'}", summary)


def experiment_2(embedder: EmbeddingProvider, questions: list[EvalQuestion]) -> None:
    print("\n== 2. The BGE query instruction (put in front of questions, never chunks), Item only")
    for size in (400, 800, CURRENT_SIZE):
        for prefix in ("", BGE_PREFIX):
            summary = evaluate(list(chunks_for(size)), questions, embedder, True, prefix)
            report(f"{size} chars, {'with prefix' if prefix else 'no prefix'}", summary)


def experiment_3(embedder: EmbeddingProvider, questions: list[EvalQuestion]) -> None:
    print("\n== 3. Overlap between chunks (characters repeated from the previous chunk), Item only")
    for size in (400, 800, CURRENT_SIZE):
        for overlap in (0, 100, 200, 300):
            if overlap >= size // 2:
                continue
            summary = evaluate(list(chunks_for(size, overlap)), questions, embedder, True)
            report(f"{size} chars, overlap {overlap}", summary)


def experiment_4(embedder: EmbeddingProvider, questions: list[EvalQuestion]) -> None:
    print(
        "\n== 4. How many results to take: share of questions answered within the top k, Item only"
    )
    print(f"  {'':<28}" + "".join(f"k={k:<5}" for k in (1, 2, 3, 4, 6, 10)))
    for size in (400, 800, CURRENT_SIZE):
        summary = evaluate(list(chunks_for(size)), questions, embedder, True)
        for split in ("tune", "holdout"):
            part = summary.where(split)
            cells = "".join(f"{part.hit_rate(k):<7.2f}" for k in (1, 2, 3, 4, 6, 10))
            print(f"  {size} chars, {split:<14}" + cells)


def experiment_5(embedder: EmbeddingProvider, brief: BriefQueries) -> None:
    print("\n== 5. Wording of each brief section's query: rank of the first right passage")
    print("   (searching only the section's Item; OK = within the section's top_k; - = not found)")
    config = {s.id: s for s in load_brief_config().sections}
    sizes = (400, 800, CURRENT_SIZE)
    print(f"  {'section / wording':<42}" + "".join(f"{size:>8}" for size in sizes))
    for name, spec in brief.sections.items():
        top_k = config[name].top_k
        wordings = {"current": config[name].query or "", **spec.variants}
        for label, query in wordings.items():
            question = EvalQuestion(
                question=query, expected_item=spec.item, must_contain_any=spec.good_if_any
            )
            cells = []
            for size in sizes:
                rank = evaluate(list(chunks_for(size)), [question], embedder, True).results[0].rank
                cells.append("-" if rank is None else f"{rank}{' OK' if rank <= top_k else ''}")
            print(
                f"  {name[:20]:<20} {label:<21}"
                + "".join(f"{c:>8}" for c in cells)
                + f"   (top_k={top_k})"
            )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--provider", choices=["local", "fake"], default="local")
    parser.add_argument("--experiments", default="1,2,3,4,5", help="comma-separated numbers")
    args = parser.parse_args()
    if not HTML_PATH.exists():
        raise SystemExit(
            f"{HTML_PATH} is missing; run: "
            "python -m app.scripts.fetch_filing_html LEU --cik 0001065059"
        )

    questions = EvalQuestionSet.model_validate(
        yaml.safe_load(QUESTIONS_PATH.read_text(encoding="utf-8"))
    ).questions
    brief = BriefQueries.model_validate(
        yaml.safe_load(BRIEF_QUERIES_PATH.read_text(encoding="utf-8"))
    )
    validate(questions, brief)
    tune = sum(q.split == "tune" for q in questions)
    print(
        f"{len(questions)} questions ({tune} tune, {len(questions) - tune} holdout); "
        "answer phrases verified in the document."
    )

    inner: EmbeddingProvider = (
        SentenceTransformerEmbeddingProvider()
        if args.provider == "local"
        else FakeEmbeddingProvider()
    )
    embedder = CachingEmbedder(inner)
    print(f"embedder: {embedder.name}")
    wanted = {int(n) for n in args.experiments.split(",")}
    if 1 in wanted:
        experiment_1(embedder, questions)
    if 2 in wanted:
        experiment_2(embedder, questions)
    if 3 in wanted:
        experiment_3(embedder, questions)
    if 4 in wanted:
        experiment_4(embedder, questions)
    if 5 in wanted:
        experiment_5(embedder, brief)


if __name__ == "__main__":
    main()
