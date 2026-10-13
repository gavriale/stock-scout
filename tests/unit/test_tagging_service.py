from app.services.tagging_service import extract_matched_keywords


def test_no_match_when_description_missing() -> None:
    assert extract_matched_keywords(None, ["nuclear", "uranium"]) == []


def test_no_match_when_description_empty() -> None:
    assert extract_matched_keywords("", ["nuclear", "uranium"]) == []


def test_case_insensitive_substring_match() -> None:
    description = "This company enriches URANIUM for the Nuclear fuel cycle."

    matched = extract_matched_keywords(description, ["nuclear", "uranium", "quantum"])

    assert matched == ["nuclear", "uranium"]


def test_result_order_follows_configured_keywords_not_text_order() -> None:
    description = "nuclear reactor uranium enrichment"

    matched = extract_matched_keywords(description, ["uranium", "nuclear"])

    assert matched == ["uranium", "nuclear"]
