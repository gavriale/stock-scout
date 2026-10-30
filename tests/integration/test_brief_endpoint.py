import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.clients.embeddings import get_embedding_provider
from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.llm import get_llm_client
from app.clients.llm.fake import FakeLlmClient
from app.clients.sec import get_sec_client
from app.clients.sec.fixture import FixtureSecClient
from app.config import settings
from app.db.base import SessionLocal
from app.main import app
from app.models.filing import Filing
from app.repositories import company_repo
from app.scripts.seed_universe import seed_all

client = TestClient(app)
AUTH_HEADERS = {"X-API-Key": settings.api_key}

SECTION_IDS = [
    "business_summary",
    "revenue_drivers",
    "key_risks",
    "balance_sheet_health",
    "changes_vs_prior_year",
]


@pytest.fixture(scope="module", autouse=True)
def active_tickers() -> Iterator[list[str]]:
    """Seed, screen Nuclear, and use the offline SEC client and embedder. The
    brief provider defaults to extractive (no LLM); tests that want an LLM
    override `get_llm_client` themselves.
    """
    seed_all()
    screen = client.post("/themes/nuclear-energy/screen", headers=AUTH_HEADERS).json()
    tickers = [r["ticker"] for r in screen["results"] if r["status"] == "active"]
    _delete_filings_for(tickers)
    app.dependency_overrides[get_sec_client] = FixtureSecClient
    app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider
    yield tickers
    app.dependency_overrides.clear()
    _delete_filings_for(tickers)


@pytest.fixture(autouse=True)
def extractive_by_default() -> Iterator[None]:
    app.dependency_overrides[get_llm_client] = lambda: None
    yield
    app.dependency_overrides.pop(get_llm_client, None)


def _delete_filings_for(tickers: list[str]) -> None:
    db = SessionLocal()
    try:
        ids = [c.id for t in tickers if (c := company_repo.get_by_ticker(db, t)) is not None]
        db.execute(delete(Filing).where(Filing.company_id.in_(ids)))
        db.commit()
    finally:
        db.close()


def ingest(ticker: str, financials: bool) -> None:
    _delete_filings_for([ticker])
    client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS)
    if financials:
        client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS)


def brief(ticker: str) -> Any:
    return client.post(f"/companies/{ticker}/brief", headers=AUTH_HEADERS)


def section(body: dict[str, Any], section_id: str) -> dict[str, Any]:
    return next(s for s in body["sections"] if s["id"] == section_id)


def test_brief_needs_an_ingested_filing(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    _delete_filings_for([ticker])

    response = brief(ticker)

    assert response.status_code == 404
    assert response.json()["error"]["type"] == "FilingNotFoundError"


def test_extractive_brief_has_every_section_and_the_disclaimer(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)

    response = brief(ticker)

    assert response.status_code == 200
    body = response.json()
    assert body["ticker"] == ticker
    assert body["generator"] == "extractive"
    assert "not investment advice" in body["disclaimer"]
    assert [s["id"] for s in body["sections"]] == SECTION_IDS
    assert all(s["status"] == "supported" for s in body["sections"])


def test_every_statement_carries_a_citation_from_the_right_place(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)

    body = brief(ticker).json()

    for s in body["sections"]:
        for item in s["items"]:
            assert item["citations"], f"uncited statement in {s['id']}"
    # Text passages are searched only inside the Item the section is configured for.
    for section_id, item_key in [("business_summary", "1"), ("key_risks", "1A")]:
        citations = [c for i in section(body, section_id)["items"] for c in i["citations"]]
        assert {c["section_item"] for c in citations} == {item_key}
        assert all(c["kind"] == "filing_chunk" and c["chunk_id"] for c in citations)


def test_numbers_come_from_xbrl_and_year_on_year_change_is_computed(
    active_tickers: list[str],
) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)

    body = brief(ticker).json()

    # The section mixes quoted 10-K passages with computed XBRL lines; pick the latter.
    yoy_lines = [
        i["text"]
        for i in section(body, "changes_vs_prior_year")["items"]
        if i["citations"][0]["kind"] == "xbrl_fact"
    ]
    revenue_line = next(t for t in yoy_lines if t.startswith("Revenue:"))
    assert "150,000,000 USD" in revenue_line and "100,000,000 USD" in revenue_line
    assert "(+50.0%)" in revenue_line
    fact_citations = [
        c
        for i in section(body, "balance_sheet_health")["items"]
        for c in i["citations"]
        if c["kind"] == "xbrl_fact"
    ]
    assert {c["metric"] for c in fact_citations} >= {"cash", "total_assets"}
    assert all(c["xbrl_tag"].startswith("us-gaap:") for c in fact_citations)


def test_a_metric_the_filing_does_not_report_is_listed_as_a_gap(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)

    body = brief(ticker).json()

    # The fixture filing has no debt tag (see test_financials_endpoint).
    assert section(body, "balance_sheet_health")["gaps"] == [
        "Debt (long-term debt or convertible notes)"
    ]


def test_without_ingested_financials_the_brief_still_works_and_lists_the_gaps(
    active_tickers: list[str],
) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=False)

    body = brief(ticker).json()

    balance = section(body, "balance_sheet_health")
    assert len(balance["gaps"]) == 5
    assert all(c["kind"] == "filing_chunk" for i in balance["items"] for c in i["citations"])


def test_llm_provider_writes_claims_that_cite_real_sources(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)
    app.dependency_overrides[get_llm_client] = FakeLlmClient

    body = brief(ticker).json()

    assert body["generator"] == "fake"
    risks = section(body, "key_risks")
    assert risks["status"] == "supported"
    assert risks["items"][0]["text"].startswith("Canned summary based on S1")
    assert risks["items"][0]["citations"][0]["section_item"] == "1A"


def test_llm_claims_with_invented_citations_are_rejected(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)
    liar = json.dumps({"claims": [{"text": "Trust me.", "sources": ["S99"]}]})
    app.dependency_overrides[get_llm_client] = lambda: FakeLlmClient(lambda system, user: liar)

    body = brief(ticker).json()

    assert all(s["status"] == "not_supported" for s in body["sections"])
    assert all(s["items"] == [] and s["dropped_claims"] == 1 for s in body["sections"])


def test_garbled_llm_output_is_a_502_not_a_guess(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)
    app.dependency_overrides[get_llm_client] = lambda: FakeLlmClient(lambda system, user: "oops")

    response = brief(ticker)

    assert response.status_code == 502
    assert response.json()["error"]["type"] == "UpstreamProviderError"


def test_unknown_ticker_returns_404() -> None:
    response = brief("NOPE")

    assert response.status_code == 404
    assert response.json()["error"]["type"] == "CompanyNotFoundError"


def test_brief_requires_an_api_key(active_tickers: list[str]) -> None:
    assert client.post(f"/companies/{active_tickers[0]}/brief").status_code == 401
