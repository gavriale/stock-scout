"""Test helpers: companies, and the 10-K and figures a valuation stores for a brief to read.

The product stores the 10-K and SEC's figures when a valuation is built with the Claude step. Tests
that need them call these helpers instead of building a whole valuation."""

import asyncio
from typing import Any

from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.sec import get_sec_client
from app.clients.sec.fixture import FixtureSecClient
from app.db.base import SessionLocal
from app.main import app
from app.repositories import company_repo
from app.services import filing_service, financials_service

# A handful of companies with fixture 10-Ks.
COMPANIES = [
    ("0001065059", "LEU", "Centrus Energy Corp"),
    ("0001822966", "SMR", "NuScale Power Corp"),
    ("0001849056", "OKLO", "Oklo Inc"),
    ("0001084554", "LTBR", "Lightbridge Corp"),
    ("0001334933", "UEC", "Uranium Energy Corp"),
    ("0001375205", "URG", "Ur-Energy Inc"),
    ("0001486957", "BWXT", "BWX Technologies Inc"),
    ("0001923891", "NNE", "Nano Nuclear Energy Inc"),
]
TICKERS = [t for _, t, _ in COMPANIES]


def seed_all() -> None:
    with SessionLocal() as db:
        for cik, ticker, name in COMPANIES:
            company_repo.upsert_company(db, cik=cik, ticker=ticker, name=name)
        db.commit()


class NoQuarterSecClient(FixtureSecClient):
    """SEC as it was before the latest quarterly report was filed: the 10-K only."""

    async def get_company_facts(self, cik: str) -> dict[str, Any]:
        payload = await super().get_company_facts(cik)
        for concept in payload["facts"]["us-gaap"].values():
            concept["units"]["USD"] = [r for r in concept["units"]["USD"] if r["form"] == "10-K"]
        return payload


def _sec() -> FixtureSecClient:
    """The SEC client the test has chosen (it may swap it mid-test), else the fixture."""
    factory = app.dependency_overrides.get(get_sec_client, FixtureSecClient)
    return factory()  # type: ignore[no-any-return,operator]


def store_filing(ticker: str) -> None:
    """What a valuation with the Claude step stores: the latest 10-K with its chunks."""
    with SessionLocal() as db:
        asyncio.run(filing_service.ingest_latest_10k(db, _sec(), FakeEmbeddingProvider(), ticker))


def store_figures(ticker: str) -> None:
    """SEC's structured figures for the stored 10-K (replaces the stored ones)."""
    with SessionLocal() as db:
        asyncio.run(financials_service.ingest_financials(db, _sec(), ticker))
