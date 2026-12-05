import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from tests.integration.stored_valuations import remove_valuations, store_valuations
from tests.integration.test_financials_endpoint import NoQuarterSecClient

from app.clients.embeddings import get_embedding_provider
from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.llm import get_llm_client
from app.clients.llm.fake import FakeLlmClient
from app.clients.sec import get_sec_client
from app.clients.sec.fixture import FixtureSecClient
from app.config import settings
from app.db.base import SessionLocal
from app.main import app
from app.models.brief import Brief
from app.models.filing import Filing, FilingChunk
from app.repositories import company_repo, filing_repo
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
    store_valuations(tickers)  # a brief is only offered for a company that has a valuation
    app.dependency_overrides[get_sec_client] = FixtureSecClient
    app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider
    yield tickers
    app.dependency_overrides.clear()
    _delete_filings_for(tickers)
    remove_valuations(tickers)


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


def test_revenue_drivers_passages_come_from_item_7_and_contain_a_keyword(
    active_tickers: list[str],
) -> None:
    # This section uses keyword search (config/brief.yaml `keywords`), not vector search, so every
    # passage it returns must actually contain one of the words it searched for.
    ticker = active_tickers[0]
    ingest(ticker, financials=True)

    body = brief(ticker).json()

    passages = [
        c
        for i in section(body, "revenue_drivers")["items"]
        for c in i["citations"]
        if c["kind"] == "filing_chunk"
    ]
    assert passages
    assert {c["section_item"] for c in passages} == {"7"}
    db = SessionLocal()
    try:
        for c in passages:
            text = db.get(FilingChunk, c["chunk_id"]).text.lower()  # type: ignore[union-attr]
            assert any(word in text for word in ("revenue", "increase", "decrease"))
    finally:
        db.close()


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


def test_a_company_without_a_valuation_gets_no_brief(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS)
    remove_valuations([ticker])
    try:
        response = brief(ticker)
    finally:
        store_valuations([ticker])  # put it back for the tests that follow

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["type"] == "ValuationRequiredError"
    assert "Build its valuation first" in error["message"]


def test_an_unknown_ticker_has_no_valuation_so_it_gets_no_brief() -> None:
    response = brief("NOPE")

    assert response.status_code == 409
    assert response.json()["error"]["type"] == "ValuationRequiredError"


def test_brief_requires_an_api_key(active_tickers: list[str]) -> None:
    assert client.post(f"/companies/{active_tickers[0]}/brief").status_code == 401


# --- storing LLM-written briefs ------------------------------------------------


def shared_llm(input_tokens: int = 0, output_tokens: int = 0) -> FakeLlmClient:
    """One fake model for every request in a test, so its call count spans requests."""
    llm = FakeLlmClient(input_tokens=input_tokens, output_tokens=output_tokens)
    app.dependency_overrides[get_llm_client] = lambda: llm
    return llm


def brief_with(ticker: str, **params: str) -> dict[str, Any]:
    response = client.post(f"/companies/{ticker}/brief", headers=AUTH_HEADERS, params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def stored_brief_count(ticker: str) -> int:
    db = SessionLocal()
    try:
        company = company_repo.get_by_ticker(db, ticker)
        assert company is not None
        filing = filing_repo.get_latest_for_company(db, company.id)
        if filing is None:
            return 0
        stmt = select(func.count()).select_from(Brief).where(Brief.filing_id == filing.id)
        return int(db.execute(stmt).scalar_one())
    finally:
        db.close()


def test_asking_twice_calls_the_model_once_and_returns_the_stored_brief(
    active_tickers: list[str],
) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)
    llm = shared_llm(input_tokens=100, output_tokens=20)

    first = brief_with(ticker)
    calls_for_one_brief = len(llm.calls)
    second = brief_with(ticker)

    assert calls_for_one_brief == len(SECTION_IDS)  # one call per section
    assert len(llm.calls) == calls_for_one_brief  # the second request called nothing
    assert (first["cached"], second["cached"]) == (False, True)
    assert second["sections"] == first["sections"]
    assert second["generated_at"] is not None
    # Cost is reported, and a stored brief still shows what writing it cost.
    assert (first["input_tokens"], first["output_tokens"]) == (500, 100)
    assert (second["input_tokens"], second["output_tokens"]) == (500, 100)
    assert stored_brief_count(ticker) == 1


def test_refresh_calls_the_model_again_and_replaces_the_stored_brief(
    active_tickers: list[str],
) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)
    llm = shared_llm()
    brief_with(ticker)

    refreshed = brief_with(ticker, refresh="true")

    assert len(llm.calls) == 2 * len(SECTION_IDS)
    assert refreshed["cached"] is False
    assert stored_brief_count(ticker) == 1  # replaced, not duplicated
    assert brief_with(ticker)["cached"] is True  # and the new one is what is served


def test_new_financial_figures_make_the_stored_brief_stale_so_a_new_one_is_written(
    active_tickers: list[str],
) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=False)
    llm = shared_llm()
    without_figures = brief_with(ticker)

    client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS)
    with_figures = brief_with(ticker)

    assert with_figures["cached"] is False
    assert len(llm.calls) == 2 * len(SECTION_IDS)
    assert len(section(with_figures, "balance_sheet_health")["gaps"]) < len(
        section(without_figures, "balance_sheet_health")["gaps"]
    )


def test_a_different_model_does_not_reuse_another_models_brief(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)
    shared_llm()
    brief_with(ticker)

    other = FakeLlmClient()
    other.name = "fake-other-model"
    app.dependency_overrides[get_llm_client] = lambda: other

    assert brief_with(ticker)["cached"] is False
    assert len(other.calls) == len(SECTION_IDS)
    assert stored_brief_count(ticker) == 2


def test_the_extractive_mode_is_never_stored(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)  # the autouse fixture selects the extractive mode

    first = brief_with(ticker)
    second = brief_with(ticker)

    assert (first["cached"], second["cached"]) == (False, False)
    assert first["generated_at"] is None
    assert (first["input_tokens"], first["output_tokens"]) == (0, 0)
    assert stored_brief_count(ticker) == 0


def test_a_failed_generation_stores_nothing(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)
    app.dependency_overrides[get_llm_client] = lambda: FakeLlmClient(lambda system, user: "oops")

    assert brief(ticker).status_code == 502

    assert stored_brief_count(ticker) == 0
    llm = shared_llm()
    assert brief_with(ticker)["cached"] is False  # the next request really generates
    assert len(llm.calls) == len(SECTION_IDS)


def test_deleting_a_filing_deletes_its_stored_briefs(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)
    shared_llm()
    brief_with(ticker)
    assert stored_brief_count(ticker) == 1
    db = SessionLocal()
    try:
        company = company_repo.get_by_ticker(db, ticker)
        assert company is not None
        filing = filing_repo.get_latest_for_company(db, company.id)
        assert filing is not None
        filing_id = filing.id
    finally:
        db.close()

    _delete_filings_for([ticker])

    db = SessionLocal()
    try:
        remaining = db.execute(
            select(func.count()).select_from(Brief).where(Brief.filing_id == filing_id)
        ).scalar_one()
    finally:
        db.close()
    assert remaining == 0


def test_every_brief_says_how_current_its_numbers_are(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)

    with_figures = brief_with(ticker)["data_notice"]
    ingest(ticker, financials=False)
    without_figures = brief_with(ticker)["data_notice"]

    assert "Annual figures: fiscal year ended 2025-12-31" in with_figures
    assert "Latest quarterly figures: Q1 10-Q for the period ended 2026-03-31" in with_figures
    assert "No financial figures are stored" in without_figures


# --- quarterly figures in briefs ---------------------------------------------------


def lines_of(body: dict[str, Any], section_id: str) -> list[str]:
    return [i["text"] for i in section(body, section_id)["items"]]


def test_the_brief_uses_the_latest_quarter_with_year_to_date_and_trailing_figures(
    active_tickers: list[str],
) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)

    body = brief_with(ticker)

    balance = [
        t
        for t in lines_of(body, "balance_sheet_health")
        if t.startswith("Cash and cash equivalents: 80,000,000")
    ]
    assert balance and "as of 2026-03-31 (Q1 10-Q filed 2026-05-06)" in balance[0]
    assert "vs. 120,000,000 USD at the fiscal year end 2025-12-31" in balance[0]
    revenue = lines_of(body, "revenue_drivers")
    # 150M (2025) + 40M (Q1 2026) - 30M (Q1 2025)
    assert any("trailing twelve months to 2026-03-31: 160,000,000 USD" in t for t in revenue)
    assert any(
        t.startswith("Revenue, year to date") and "change +10,000,000 USD (+33.3%)" in t
        for t in revenue
    )
    changes = lines_of(body, "changes_vs_prior_year")
    assert any(
        "Net income" in t and "trailing twelve months" in t and "-22,000,000" in t for t in changes
    )


def test_every_quarterly_line_cites_the_report_it_came_from(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    ingest(ticker, financials=True)

    body = brief_with(ticker)

    quarterly_items = [
        item
        for s in body["sections"]
        for item in s["items"]
        if "year to date" in item["text"] or "trailing twelve" in item["text"]
    ]
    assert quarterly_items
    for item in quarterly_items:
        assert item["citations"]
        assert all(c["kind"] == "xbrl_fact" for c in item["citations"])
        assert any("(Q1 10-Q)" in c["label"] for c in item["citations"])


def test_a_newly_filed_quarter_makes_the_stored_brief_stale_so_a_new_one_is_written(
    active_tickers: list[str],
) -> None:
    ticker = active_tickers[0]
    _delete_filings_for([ticker])
    client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS)
    app.dependency_overrides[get_sec_client] = NoQuarterSecClient  # before the 10-Q exists
    client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS)
    llm = shared_llm()
    before = brief_with(ticker)
    assert brief_with(ticker)["cached"] is True  # stored, as usual

    app.dependency_overrides[get_sec_client] = FixtureSecClient  # the quarter has been filed
    client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS)
    after = brief_with(ticker)

    assert after["cached"] is False  # nobody asked for a refresh; the new figures forced it
    assert len(llm.calls) == 2 * len(SECTION_IDS)
    assert "No quarterly report newer than it is stored" in before["data_notice"]
    assert "Latest quarterly figures: Q1 10-Q" in after["data_notice"]


def test_the_newest_figures_come_before_the_older_annual_ones(active_tickers: list[str]) -> None:
    # The agent shows only the first items of a section, so order decides what it sees.
    ticker = active_tickers[0]
    ingest(ticker, financials=True)

    items = section(brief_with(ticker), "balance_sheet_health")["items"]

    kinds = [
        ("quarter" if "(Q1 10-Q)" in i["citations"][0]["label"] else "annual")
        for i in items
        if i["citations"][0]["kind"] == "xbrl_fact"
    ]
    assert "quarter" in kinds and "annual" in kinds
    assert kinds.index("quarter") < kinds.index("annual")
    assert kinds == sorted(kinds, key=lambda k: k != "quarter")  # all quarterly lines first
