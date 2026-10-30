"""Measure retrieval quality on the synthetic evaluation filing.

    python -m app.scripts.eval_retrieval                       # fake embedder, chunk size 1500
    python -m app.scripts.eval_retrieval --provider local      # real bge-small model
    python -m app.scripts.eval_retrieval --provider local --chunk-sizes 400 800 1500 3000
    python -m app.scripts.eval_retrieval --provider local --restrict --verbose

No database, no network (the local model downloads once, then is cached).
"""

import argparse
from pathlib import Path

import yaml

from app.clients.embeddings.base import EmbeddingProvider
from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.embeddings.sentence_transformer import SentenceTransformerEmbeddingProvider
from app.services.retrieval_eval import EvalQuestionSet, EvalSummary, build_chunks, evaluate

EVAL_DIR = Path("data/eval")


def load_inputs() -> tuple[str, EvalQuestionSet]:
    html = (EVAL_DIR / "synthetic_10k.html").read_text(encoding="utf-8")
    raw = yaml.safe_load((EVAL_DIR / "questions.yaml").read_text(encoding="utf-8"))
    return html, EvalQuestionSet.model_validate(raw)


def print_summary(label: str, summary: EvalSummary, k: int) -> None:
    print(
        f"{label:<22} chunks={summary.chunk_count:<3} "
        f"hit@1={summary.hit_rate(1):.2f}  hit@{k}={summary.hit_rate(k):.2f} "
        f"(chance {summary.chance_hit_rate(k):.2f})  "
        f"MRR={summary.mrr():.2f}  "
        f"top-sim answerable={summary.mean_top_similarity(True):.2f} "
        f"unanswerable={summary.mean_top_similarity(False):.2f}"
    )


def print_details(summary: EvalSummary, k: int) -> None:
    for r in summary.results:
        if not r.question.answerable:
            verdict = f"(unanswerable) best match sim={r.top_similarity:.2f} from Item {r.top_item}"
        elif r.rank is None:
            verdict = "MISS" + ("" if r.answer_in_corpus else " (answer split by chunking)")
        else:
            verdict = f"rank {r.rank}" + (
                "" if r.rank == 1 else f" (top result: Item {r.top_item})"
            )
        print(f"    {verdict:<46} {r.question.question}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--provider", choices=["fake", "local"], default="fake")
    parser.add_argument("--chunk-sizes", type=int, nargs="+", default=[1500])
    parser.add_argument("--k", type=int, default=3)
    parser.add_argument("--restrict", action="store_true", help="search only the expected Item")
    parser.add_argument("--verbose", action="store_true", help="show every question's result")
    args = parser.parse_args()

    embedder: EmbeddingProvider = (
        SentenceTransformerEmbeddingProvider()
        if args.provider == "local"
        else FakeEmbeddingProvider()
    )
    html, question_set = load_inputs()

    print(f"embedder={embedder.name}  restrict_to_section={args.restrict}  k={args.k}")
    for size in args.chunk_sizes:
        chunks = build_chunks(html, size)
        summary = evaluate(chunks, question_set.questions, embedder, args.restrict)
        print_summary(f"chunk_max_chars={size}", summary, args.k)
        if args.verbose:
            print_details(summary, args.k)


if __name__ == "__main__":
    main()
