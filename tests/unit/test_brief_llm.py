import json

import pytest

from app.core.exceptions import UpstreamProviderError
from app.services.brief_llm import build_user_prompt, parse_claims
from app.services.brief_sources import Source

VALID = {"S1", "S2", "S3"}


def reply(*claims: object) -> str:
    return json.dumps({"claims": list(claims)})


def test_prompt_lists_every_source_under_its_id() -> None:
    sources = [Source("S1", "First passage.", ()), Source("S2", "Second passage.", ())]

    prompt = build_user_prompt("Key risks", "List the risks.", sources)

    assert "Section: Key risks" in prompt
    assert "[S1] First passage." in prompt
    assert "[S2] Second passage." in prompt


def test_well_cited_claims_are_kept() -> None:
    result = parse_claims(reply({"text": "Revenue grew.", "sources": ["S1", "S3"]}), VALID)

    assert [(c.text, c.source_ids) for c in result.claims] == [("Revenue grew.", ["S1", "S3"])]
    assert result.dropped == 0


def test_claim_citing_an_unknown_source_is_dropped() -> None:
    # S9 was never offered to the model: it made the citation up.
    result = parse_claims(
        reply(
            {"text": "Good.", "sources": ["S1"]},
            {"text": "Invented.", "sources": ["S1", "S9"]},
        ),
        VALID,
    )

    assert [c.text for c in result.claims] == ["Good."]
    assert result.dropped == 1


@pytest.mark.parametrize(
    "bad_claim",
    [
        {"text": "No sources key."},
        {"text": "Empty list.", "sources": []},
        {"text": "   ", "sources": ["S1"]},
        {"sources": ["S1"]},
        {"text": "Sources not a list.", "sources": "S1"},
        {"text": "Non-string id.", "sources": [1]},
        "just a string",
    ],
)
def test_malformed_or_uncited_claims_are_dropped(bad_claim: object) -> None:
    result = parse_claims(reply(bad_claim), VALID)

    assert result.claims == []
    assert result.dropped == 1


def test_no_claims_is_a_valid_answer() -> None:
    result = parse_claims(reply(), VALID)

    assert (result.claims, result.dropped) == ([], 0)


def test_json_wrapped_in_a_code_fence_is_accepted() -> None:
    fenced = "```json\n" + reply({"text": "Ok.", "sources": ["S2"]}) + "\n```"

    assert [c.text for c in parse_claims(fenced, VALID).claims] == ["Ok."]


def test_duplicate_source_ids_are_collapsed() -> None:
    result = parse_claims(reply({"text": "Ok.", "sources": ["S1", "S1", "S2"]}), VALID)

    assert result.claims[0].source_ids == ["S1", "S2"]


@pytest.mark.parametrize(
    "garbled",
    ["not json at all", "[]", '{"claims": "nope"}', '{"other": []}', ""],
)
def test_garbled_reply_is_a_provider_error(garbled: str) -> None:
    with pytest.raises(UpstreamProviderError):
        parse_claims(garbled, VALID)
