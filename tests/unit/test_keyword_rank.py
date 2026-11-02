from app.services.keyword_rank import bm25_rank, fuse

TEXTS = [
    "Cost of revenue increased because of partner costs",
    "Revenue increased primarily driven by the defense vertical",
    "Employee training and tax allowances",
]


def test_bm25_ranks_the_passage_with_more_query_words_first() -> None:
    assert bm25_rank(["revenue", "increased", "driven", "defense"], TEXTS)[0] == 1


def test_bm25_leaves_out_passages_with_no_query_word() -> None:
    assert 2 not in bm25_rank(["revenue", "increased"], TEXTS)


def test_bm25_rare_word_outweighs_common_word() -> None:
    # "increased" is in two passages, "defense" in one: the passage with the rare word wins.
    assert bm25_rank(["increased", "defense"], TEXTS)[0] == 1


def test_bm25_empty_inputs() -> None:
    assert bm25_rank(["revenue"], []) == []
    assert bm25_rank([], TEXTS) == []


def test_fuse_rewards_a_passage_ranked_well_in_both_lists() -> None:
    assert fuse([[0, 1, 2], [1, 0, 2]])[-1] == 2  # last in both lists: last overall
    assert fuse([[0, 1, 2], [2, 0, 1]])[0] == 0  # 1st and 2nd beats 3rd and 1st-and-3rd mixes


def test_fuse_keeps_a_passage_only_one_list_found() -> None:
    assert set(fuse([[0, 1], [2]])) == {0, 1, 2}


def test_a_phrase_only_matches_words_next_to_each_other_in_order() -> None:
    texts = ["revenue was flat and costs increased", "revenue increased by ten percent"]
    assert bm25_rank(["revenue increased"], texts) == [1]


def test_fold_plurals_lets_revenues_match_revenue() -> None:
    texts = ["net product revenues increased", "costs fell"]
    assert bm25_rank(["revenue increased"], texts) == []
    assert bm25_rank(["revenue increased"], texts, fold_plurals=True) == [0]
