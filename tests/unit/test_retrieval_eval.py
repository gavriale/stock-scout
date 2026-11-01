from pathlib import Path

import yaml

from app.clients.embeddings.base import EmbeddingProvider
from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.services.retrieval_eval import (
    EvalChunk,
    EvalQuestion,
    EvalQuestionSet,
    build_chunks,
    evaluate,
)

EVAL_DIR = Path("data/eval")
HTML = (EVAL_DIR / "synthetic_10k.html").read_text(encoding="utf-8")
QUESTIONS = EvalQuestionSet.model_validate(
    yaml.safe_load((EVAL_DIR / "questions.yaml").read_text(encoding="utf-8"))
).questions


class StubEmbedder(EmbeddingProvider):
    """Returns hand-picked 2D vectors, so a test controls exactly which chunk
    is "closest" to which question and can predict the ranking by hand."""

    name = "stub"
    dimensions = 2

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self._vectors = vectors

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vectors[t] for t in texts]


# --- the evaluation data itself -------------------------------------------


def test_eval_document_parses_into_the_five_kept_sections() -> None:
    chunks = build_chunks(HTML, 1500)

    assert {c.item for c in chunks} == {"1", "1A", "3", "7", "7A"}


def test_eval_document_hidden_metadata_and_item_8_are_not_stored() -> None:
    all_text = " ".join(c.text for c in build_chunks(HTML, 1500))

    assert "ENTITY-METADATA" not in all_text
    # Total assets appear only in Item 8, which ingestion deliberately skips.
    assert "688.4" not in all_text


def test_every_answerable_question_points_at_real_text_in_the_right_item() -> None:
    # Guards the eval data: a typo in must_contain or expected_item would
    # otherwise quietly lower every score.
    chunks = build_chunks(HTML, 1500)

    for q in QUESTIONS:
        if not q.answerable:
            continue
        assert q.must_contain and q.expected_item, q.question
        holders = [c for c in chunks if q.must_contain.lower() in c.text.lower()]
        assert holders, f"answer text not found: {q.question}"
        assert {c.item for c in holders} == {q.expected_item}, q.question


def test_unanswerable_questions_have_no_answer_text() -> None:
    for q in QUESTIONS:
        if not q.answerable:
            assert q.must_contain is None


def test_eval_runs_end_to_end_with_the_fake_embedder() -> None:
    chunks = build_chunks(HTML, 800)

    summary = evaluate(chunks, QUESTIONS, FakeEmbeddingProvider())

    assert summary.chunk_count == len(chunks)
    assert len(summary.results) == len(QUESTIONS)
    assert 0.0 <= summary.hit_rate(1) <= summary.hit_rate(3) <= 1.0


# --- the scoring maths ------------------------------------------------------

A = EvalChunk(item="1", text="alpha apples")
B = EvalChunk(item="7", text="beta bananas")
C = EvalChunk(item="7", text="gamma cherries")
CHUNKS = [A, B, C]


def stub(query_vector: dict[str, list[float]]) -> StubEmbedder:
    vectors = {A.text: [1.0, 0.0], B.text: [0.0, 1.0], C.text: [0.6, 0.8]}
    return StubEmbedder({**vectors, **query_vector})


def test_rank_hit_rates_and_mrr() -> None:
    questions = [
        EvalQuestion(question="q1", must_contain="bananas", expected_item="7"),
        EvalQuestion(question="q2", must_contain="apples", expected_item="1"),
    ]
    # q1 sits closest to C, then B, then A: the bananas chunk (B) ranks 2nd.
    # q2 sits exactly on A: the apples chunk ranks 1st.
    embedder = stub({"q1": [0.6, 0.8], "q2": [1.0, 0.0]})

    summary = evaluate(CHUNKS, questions, embedder)

    assert [r.rank for r in summary.results] == [2, 1]
    assert summary.hit_rate(1) == 0.5
    assert summary.hit_rate(2) == 1.0
    assert summary.mrr() == (1 / 2 + 1) / 2


def test_restricting_to_the_expected_section_improves_the_rank() -> None:
    q = EvalQuestion(question="q", must_contain="bananas", expected_item="7")
    embedder = stub({"q": [1.0, 0.0]})  # closest to A (Item 1), which is irrelevant

    unrestricted = evaluate(CHUNKS, [q], embedder)
    restricted = evaluate(CHUNKS, [q], embedder, restrict_to_section=True)

    assert unrestricted.results[0].rank == 3  # A, C, then B
    assert restricted.results[0].rank == 2  # only Item 7 chunks compete: C, then B


def test_unanswerable_questions_are_excluded_from_hit_rates_but_keep_their_similarity() -> None:
    questions = [
        EvalQuestion(question="q1", must_contain="apples", expected_item="1"),
        EvalQuestion(question="nope", answerable=False),
    ]
    embedder = stub({"q1": [1.0, 0.0], "nope": [0.0, 1.0]})

    summary = evaluate(CHUNKS, questions, embedder)

    assert summary.hit_rate(1) == 1.0  # only q1 counts
    assert summary.mean_top_similarity(answerable=False) == 1.0
    assert summary.results[1].top_item == "7"


def test_answer_text_split_across_chunks_is_flagged() -> None:
    q = EvalQuestion(question="q", must_contain="not in any chunk", expected_item="1")

    summary = evaluate(CHUNKS, [q], stub({"q": [1.0, 0.0]}))

    assert summary.results[0].rank is None
    assert summary.results[0].answer_in_corpus is False


def test_chance_baseline_is_k_over_chunk_count() -> None:
    summary = evaluate(CHUNKS, [], stub({}))

    assert summary.chance_hit_rate(1) == 1 / 3
    assert summary.chance_hit_rate(5) == 1.0


# --- extensions used for tuning on a real filing -----------------------------------


def test_any_one_of_several_phrases_counts_as_a_right_answer() -> None:
    q = EvalQuestion(
        question="q", must_contain_any=["nothing like this", "cherries"], expected_item="7"
    )

    summary = evaluate(CHUNKS, [q], stub({"q": [0.6, 0.8]}))

    assert summary.results[0].rank == 1  # C ("gamma cherries") is closest and contains one of them


def test_a_question_with_neither_phrase_form_is_not_scored_as_answerable_text() -> None:
    q = EvalQuestion(question="q", must_contain=None, must_contain_any=[])

    assert q.phrases() == []


def test_results_can_be_split_into_tune_and_holdout() -> None:
    questions = [
        EvalQuestion(question="q1", must_contain="apples", split="tune"),
        EvalQuestion(question="q2", must_contain="bananas", split="holdout"),
    ]
    summary = evaluate(CHUNKS, questions, stub({"q1": [1.0, 0.0], "q2": [1.0, 0.0]}))

    assert summary.where("tune").hit_rate(1) == 1.0  # q1 finds apples first
    assert summary.where("holdout").hit_rate(1) == 0.0  # q2 does not find bananas first
    assert len(summary.where("all").results) == 2


def test_a_query_prefix_changes_the_question_but_never_the_chunks() -> None:
    q = EvalQuestion(question="q", must_contain="bananas")
    # Without the prefix "q" sits on A (apples); with it, on B (bananas).
    embedder = stub({"q": [1.0, 0.0], "PREFIX q": [0.0, 1.0]})

    plain = evaluate(CHUNKS, [q], embedder)
    prefixed = evaluate(CHUNKS, [q], embedder, query_prefix="PREFIX ")

    assert plain.results[0].rank == 3
    assert prefixed.results[0].rank == 1


def test_answers_cut_in_two_by_a_chunk_boundary_are_counted() -> None:
    cut = EvalQuestion(question="q", must_contain="apples and bananas")  # spans two chunks
    fine = EvalQuestion(question="q", must_contain="apples")

    summary = evaluate(CHUNKS, [cut, fine], stub({"q": [1.0, 0.0]}))

    assert summary.split_answers() == 1


def test_experimental_overlap_repeats_the_end_of_the_previous_chunk_within_the_size_limit() -> None:
    sentence = "word " * 120  # one long section of short words
    html = f"<p>Item 1. Business</p><p>{sentence}</p><p>Item 1A. Risk Factors</p><p>x</p>"

    plain = build_chunks(html, 200)
    overlapped = build_chunks(html, 200, overlap=60)

    assert len(overlapped) >= len(plain) > 1
    assert all(len(c.text) <= 200 for c in overlapped)
    first, second = overlapped[0].text, overlapped[1].text
    assert second.split("\n")[0] in first  # the opening of chunk 2 is the tail of chunk 1
