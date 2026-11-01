import asyncio
import json
from datetime import date

import pytest

from app.clients.llm.fake import FakeLlmClient
from app.core.exceptions import UpstreamProviderError
from app.services.brief_service import (
    _SECTIONS_JSON,
    BriefItem,
    BriefResult,
    BriefSection,
    _Gathered,
    _write_section,
)
from app.services.brief_sources import Citation, Source
from app.services.config_models import BriefSectionConfig

SPEC = BriefSectionConfig(
    id="key_risks",
    title="Key risks",
    instruction="List the risks.",
    query="risks",
    section_item="1A",
)
RISK = Citation(kind="filing_chunk", label="Item 1A Risk Factors, chunk 3", chunk_id=3)
CASH = Citation(kind="xbrl_fact", label="us-gaap:Cash, 2025-12-31", metric="cash")
SOURCES = [
    Source("S1", "We depend on one customer.", (RISK,)),
    Source("S2", "Cash: 120,000,000 USD (as of 2025-12-31).", (CASH,)),
]


def gathered(sources: list[Source], gaps: list[str] | None = None) -> _Gathered:
    return _Gathered(
        spec=SPEC, sources=sources, gaps=gaps or [], has_text=bool(sources), needs_facts=False
    )


def test_extractive_mode_quotes_every_source_with_its_citation_and_calls_no_llm() -> None:
    section = asyncio.run(_write_section(gathered(SOURCES), llm=None))

    assert section.status == "supported"
    assert [(i.text, i.citations) for i in section.items] == [
        ("We depend on one customer.", [RISK]),
        ("Cash: 120,000,000 USD (as of 2025-12-31).", [CASH]),
    ]


def test_section_with_no_sources_is_not_supported_and_never_asks_the_llm() -> None:
    llm = FakeLlmClient()

    section = asyncio.run(_write_section(gathered([]), llm=llm))

    assert section.status == "not_supported"
    assert section.items == []
    assert "Item 1A" in (section.reason or "")
    assert llm.calls == []


def test_llm_claims_carry_the_citations_of_the_sources_they_cite() -> None:
    reply = json.dumps({"claims": [{"text": "One customer matters.", "sources": ["S1", "S2"]}]})
    llm = FakeLlmClient(lambda system, user: reply)

    section = asyncio.run(_write_section(gathered(SOURCES), llm=llm))

    assert section.status == "supported"
    assert section.items[0].text == "One customer matters."
    assert section.items[0].citations == [RISK, CASH]
    # The model was shown the sources it may cite.
    assert "[S1] We depend on one customer." in llm.calls[0][1]


def test_claim_with_an_invented_citation_is_dropped_and_counted() -> None:
    reply = json.dumps(
        {
            "claims": [
                {"text": "Real.", "sources": ["S1"]},
                {"text": "Made up.", "sources": ["S7"]},
            ]
        }
    )
    llm = FakeLlmClient(lambda system, user: reply)

    section = asyncio.run(_write_section(gathered(SOURCES), llm=llm))

    assert [i.text for i in section.items] == ["Real."]
    assert section.dropped_claims == 1


def test_if_every_claim_is_rejected_the_section_is_not_supported() -> None:
    reply = json.dumps({"claims": [{"text": "Made up.", "sources": ["S7"]}]})
    llm = FakeLlmClient(lambda system, user: reply)

    section = asyncio.run(_write_section(gathered(SOURCES), llm=llm))

    assert section.status == "not_supported"
    assert section.items == []
    assert section.dropped_claims == 1


def test_llm_returning_no_claims_means_not_supported() -> None:
    llm = FakeLlmClient(lambda system, user: json.dumps({"claims": []}))

    section = asyncio.run(_write_section(gathered(SOURCES), llm=llm))

    assert section.status == "not_supported"


def test_garbled_llm_output_propagates_as_a_provider_error() -> None:
    llm = FakeLlmClient(lambda system, user: "sorry, I can't do that")

    with pytest.raises(UpstreamProviderError):
        asyncio.run(_write_section(gathered(SOURCES), llm=llm))


def test_gaps_are_passed_through() -> None:
    section = asyncio.run(_write_section(gathered(SOURCES, gaps=["Debt"]), llm=None))

    assert section.gaps == ["Debt"]


# --- cost accounting and storage format ---------------------------------------


def test_tokens_are_recorded_per_section() -> None:
    reply = json.dumps({"claims": [{"text": "Fine.", "sources": ["S1"]}]})
    llm = FakeLlmClient(lambda system, user: reply, input_tokens=300, output_tokens=40)

    section = asyncio.run(_write_section(gathered(SOURCES), llm=llm))

    assert (section.input_tokens, section.output_tokens) == (300, 40)


def test_tokens_spent_on_a_section_whose_every_claim_was_rejected_are_still_counted() -> None:
    reply = json.dumps({"claims": [{"text": "Made up.", "sources": ["S9"]}]})
    llm = FakeLlmClient(lambda system, user: reply, input_tokens=300, output_tokens=40)

    section = asyncio.run(_write_section(gathered(SOURCES), llm=llm))

    assert section.status == "not_supported"
    assert (section.input_tokens, section.output_tokens) == (300, 40)


def test_sections_that_call_no_model_cost_nothing() -> None:
    extractive = asyncio.run(_write_section(gathered(SOURCES), llm=None))
    empty = asyncio.run(_write_section(gathered([]), llm=FakeLlmClient(input_tokens=999)))

    assert (extractive.input_tokens, extractive.output_tokens) == (0, 0)
    assert (empty.input_tokens, empty.output_tokens) == (0, 0)


def test_a_briefs_cost_is_the_sum_of_its_sections() -> None:
    sections = [
        BriefSection(
            id="a", title="A", status="supported", items=[], input_tokens=10, output_tokens=1
        ),
        BriefSection(
            id="b", title="B", status="supported", items=[], input_tokens=20, output_tokens=2
        ),
    ]

    result = BriefResult(
        company=None,  # type: ignore[arg-type]
        filing=None,  # type: ignore[arg-type]
        generator="fake",
        disclaimer="d",
        sections=sections,
    )

    assert (result.input_tokens, result.output_tokens) == (30, 3)


def test_sections_survive_the_trip_through_json_storage_unchanged() -> None:
    cited = Citation(
        kind="xbrl_fact",
        label="us-gaap:Assets, 2025-12-31",
        metric="total_assets",
        xbrl_tag="us-gaap:Assets",
        period_end=date(2025, 12, 31),
    )
    original = [
        BriefSection(
            id="balance",
            title="Balance sheet",
            status="supported",
            items=[BriefItem(text="Assets were 500M.", citations=[cited, RISK])],
            gaps=["Debt"],
            dropped_claims=1,
            input_tokens=12,
            output_tokens=3,
        ),
        BriefSection(id="x", title="X", status="not_supported", items=[], reason="nothing"),
    ]

    stored = _SECTIONS_JSON.dump_python(original, mode="json")  # what goes in the JSONB column
    json.dumps(stored)  # it really is plain JSON
    restored = _SECTIONS_JSON.validate_python(stored)

    assert restored == original
