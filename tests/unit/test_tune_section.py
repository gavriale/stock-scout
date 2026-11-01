from app.scripts.tune_section import Indexed, coverage, first_right, fuse
from app.services.retrieval_eval import EvalChunk


def indexed(*texts: str) -> Indexed:
    return Indexed(chunks=[EvalChunk(item="7", text=t) for t in texts], vectors=[])


def test_a_passage_ranked_high_by_either_query_wins_the_merge() -> None:
    first_query = [0, 1, 2, 3]  # chunk positions, best first
    second_query = [3, 1, 0, 2]

    merged = fuse([first_query, second_query])

    # 1 is second in both, so it beats 0 and 3, which are first in only one list.
    assert merged[0] in (0, 3)
    assert merged.index(1) < merged.index(2)  # and 2 is last or near it in both lists


def test_the_merge_keeps_every_chunk_either_query_ranked() -> None:
    assert sorted(fuse([[2, 0], [1, 0]])) == [0, 1, 2]


def test_rank_is_the_position_of_the_first_chunk_with_any_right_phrase() -> None:
    chunks = indexed("tax policy", "Net income was 5", "operating activities was 3")

    assert first_right([0, 2, 1], chunks, ["net income was", "operating activities"]) == 2
    assert first_right([0], chunks, ["net income was"]) is None


def test_coverage_counts_different_right_answers_not_chunks() -> None:
    chunks = indexed("net income was 5 and operating activities was 3", "other", "revenue grew")
    phrases = ["net income was", "operating activities was", "revenue grew"]

    # chunk 0 alone covers two different answers; a third needs the chunk at position 2.
    assert coverage([0, 1, 2], chunks, phrases, 1) == 2
    assert coverage([0, 1, 2], chunks, phrases, 3) == 3


def test_a_query_that_finds_only_one_kind_of_answer_scores_low_on_coverage() -> None:
    chunks = indexed("cash from operating activities was 3", "operating activities again", "x")
    phrases = ["net income was", "operating activities was", "revenue grew"]

    assert coverage([0, 1, 2], chunks, phrases, 2) == 1  # two chunks, one kind of answer
