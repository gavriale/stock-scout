"""A company with two share classes: SEC's company-facts data has no cover-page share count (each
class's count carries a dimension, which that API omits), so the report reads it from the filing."""

from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.integration.test_history_endpoint import RichFactsSecClient
from tests.unit.test_cover_shares import context, fact, filing

from app.clients.sec import get_sec_client
from app.clients.sec.base import FilingRef
from app.config import settings
from app.main import app
from app.scripts.seed_universe import seed_all

client = TestClient(app)
AUTH_HEADERS = {"X-API-Key": settings.api_key}

TEN_Q = filing(
    context("a", "2026-12-01", "x:ClassAMember") + context("b", "2026-12-01", "x:ClassBMember"),
    fact("a", "90,000,000") + fact("b", "10,000,000"),
)


class TwoClassSecClient(RichFactsSecClient):
    """Company facts without the cover-page count, and a 10-Q that has it per class."""

    async def get_company_facts(self, cik: str) -> dict[str, Any]:
        payload = await super().get_company_facts(cik)
        payload["facts"].pop("dei", None)
        return payload

    async def get_recent_filing_refs(
        self, cik: str, forms: tuple[str, ...], limit: int = 2
    ) -> list[FilingRef]:
        return [
            FilingRef(
                cik=cik,
                accession_number="0001-26-000009",
                form_type="10-Q",
                filing_date=date(2026, 12, 3),
                primary_document="q.htm",
                source_url="https://example.test/q.htm",
            )
        ]

    async def download_document(self, ref: FilingRef) -> str:
        return TEN_Q


@pytest.fixture(autouse=True)
def offline() -> Iterator[None]:
    seed_all()
    yield
    app.dependency_overrides.clear()


def test_without_a_cover_count_in_the_facts_the_filing_supplies_it() -> None:
    app.dependency_overrides[get_sec_client] = TwoClassSecClient

    response = client.post("/companies/LEU/valuation", json={"price": 100}, headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    bottom = body["opening"]["bottom_line"]
    assert "cannot be computed" not in bottom and "no share count" not in bottom
    assert "No share count is available" not in bottom  # the count was found in the filing
    notes = " ".join(body["notes"])
    assert "100,000,000" in notes and "cover page of the filing itself" in notes
    data = next(
        b for s in body["steps"] if s["id"] == "1" for b in s["blocks"] + [{"tables": s["tables"]}]
    )
    rows = [row for t in data.get("tables", []) for row in t["rows"]]
    cover = next(r for r in rows if "cover page" in r[0].lower())
    assert "100,000,000" in " ".join(cover) and "Class" in " ".join(cover)


def test_when_the_filing_has_no_readable_count_it_stays_missing_and_says_so() -> None:
    class NoCountSecClient(TwoClassSecClient):
        async def download_document(self, ref: FilingRef) -> str:
            return "<html><body>No inline XBRL here.</body></html>"

    app.dependency_overrides[get_sec_client] = NoCountSecClient

    response = client.post("/companies/LEU/valuation", json={"price": 100}, headers=AUTH_HEADERS)

    assert response.status_code == 200
    # no readable count anywhere: the DCF is not computed, and the report says so
    assert "no DCF value is computed" in response.json()["opening"]["bottom_line"]
