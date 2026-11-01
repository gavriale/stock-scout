from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.clients.embeddings import get_embedding_provider
from app.clients.embeddings.fake import FakeEmbeddingProvider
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


@pytest.fixture(scope="module", autouse=True)
def active_tickers() -> Iterator[list[str]]:
    """Seed, screen Nuclear (fixture market data), use the offline SEC client
    and embedder. Filings are removed afterwards; their financial facts go
    with them (ON DELETE CASCADE).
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


def _delete_filings_for(tickers: list[str]) -> None:
    db = SessionLocal()
    try:
        ids = [c.id for t in tickers if (c := company_repo.get_by_ticker(db, t)) is not None]
        db.execute(delete(Filing).where(Filing.company_id.in_(ids)))
        db.commit()
    finally:
        db.close()


def test_financials_require_a_stored_filing_first(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]

    response = client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["type"] == "FilingNotFoundError"


def test_ingest_stores_current_and_prior_year_facts(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    filing = client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS).json()

    response = client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["accession_number"] == filing["accession_number"]
    assert body["already_ingested"] is False
    assert body["fiscal_year_end"] == "2025-12-31"
    assert body["metrics_missing"] == ["long_term_debt"]
    cash = [f for f in body["facts"] if f["metric"] == "cash" and f["source_form"] == "10-K"]
    assert [(f["period_end"], Decimal(f["value"])) for f in cash] == [
        ("2025-12-31", Decimal("120000000")),
        ("2024-12-31", Decimal("90000000")),
    ]
    assert cash[0]["label"] == "Cash and cash equivalents"
    assert cash[0]["xbrl_tag"] == "us-gaap:CashAndCashEquivalentsAtCarryingValue"


def test_ingesting_again_does_not_duplicate_or_refetch(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS)
    first = client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS).json()

    second = client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS).json()

    assert second["already_ingested"] is True
    assert len(second["facts"]) == len(first["facts"])


def test_get_returns_the_stored_facts(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS)
    client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS)

    response = client.get(f"/companies/{ticker}/financials", headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert {f["metric"] for f in body["facts"]} >= {"cash", "revenue", "net_income"}
    assert body["metrics_missing"] == ["long_term_debt"]


def test_unknown_ticker_returns_404() -> None:
    response = client.get("/companies/NOPE/financials", headers=AUTH_HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["type"] == "CompanyNotFoundError"


def test_financials_endpoints_require_api_key(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]

    assert client.get(f"/companies/{ticker}/financials").status_code == 401
    assert client.post(f"/companies/{ticker}/financials/ingest").status_code == 401


# --- quarterly figures ---------------------------------------------------------


class NoQuarterSecClient(FixtureSecClient):
    """SEC as it was before the latest quarterly report was filed: the 10-K only."""

    async def get_company_facts(self, cik: str) -> dict[str, Any]:
        payload = await super().get_company_facts(cik)
        for concept in payload["facts"]["us-gaap"].values():
            concept["units"]["USD"] = [r for r in concept["units"]["USD"] if r["form"] == "10-K"]
        return payload


def test_the_latest_quarter_is_stored_with_where_it_came_from(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]
    client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS)

    body = client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS).json()

    assert body["fiscal_year_end"] == "2025-12-31"  # the 10-K's year, not the quarter's end
    assert body["latest_quarter"]["form"] == "10-Q"
    assert body["latest_quarter"]["fiscal_period"] == "Q1"
    assert body["latest_quarter"]["period_end"] == "2026-03-31"
    assert body["latest_quarter"]["filed"] == "2026-05-06"
    quarterly = [f for f in body["facts"] if f["source_form"] == "10-Q"]
    assert {f["fiscal_period"] for f in quarterly} == {"Q1"}
    cash = [f for f in quarterly if f["metric"] == "cash"]
    assert [(f["period_end"], Decimal(f["value"])) for f in cash] == [
        ("2026-03-31", Decimal("80000000"))
    ]
    # A quarter's missing debt is not reported as "missing": that list is about the annual report.
    assert body["metrics_missing"] == ["long_term_debt"]


def test_ingesting_again_picks_up_a_quarter_filed_in_the_meantime(
    active_tickers: list[str],
) -> None:
    ticker = active_tickers[0]
    client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS)
    app.dependency_overrides[get_sec_client] = NoQuarterSecClient
    before = client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS).json()

    app.dependency_overrides[get_sec_client] = FixtureSecClient  # the 10-Q has now been filed
    after = client.post(f"/companies/{ticker}/financials/ingest", headers=AUTH_HEADERS).json()

    assert before["latest_quarter"] is None
    assert after["latest_quarter"]["period_end"] == "2026-03-31"
    assert after["already_ingested"] is True
    annual = [f for f in after["facts"] if f["source_form"] == "10-K"]
    assert len(annual) == len(
        [f for f in before["facts"] if f["source_form"] == "10-K"]
    )  # no duplicates
    assert len(after["facts"]) > len(before["facts"])
