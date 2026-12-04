"""A built valuation is kept, and the newest one for a ticker can be read back."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from tests.integration.test_history_endpoint import RichFactsSecClient

from app.clients.sec import get_sec_client
from app.config import settings
from app.db.base import SessionLocal
from app.main import app
from app.models.valuation_record import ValuationRecord
from app.scripts.seed_universe import seed_all

client = TestClient(app)
AUTH_HEADERS = {"X-API-Key": settings.api_key}


@pytest.fixture(autouse=True)
def offline() -> Iterator[None]:
    seed_all()
    app.dependency_overrides[get_sec_client] = RichFactsSecClient
    with SessionLocal() as db:
        db.execute(delete(ValuationRecord))
        db.commit()
    yield
    app.dependency_overrides.clear()


def test_nothing_stored_is_a_404_that_says_what_to_do() -> None:
    response = client.get("/companies/LEU/valuation/latest", headers=AUTH_HEADERS)

    assert response.status_code == 404 and "POST /companies/LEU/valuation" in response.text


def test_a_built_report_is_stored_and_the_newest_is_read_back() -> None:
    first = client.post("/companies/LEU/valuation", json={"price": 100}, headers=AUTH_HEADERS)
    second = client.post("/companies/LEU/valuation", json={"price": 150}, headers=AUTH_HEADERS)
    assert first.status_code == second.status_code == 200

    stored = client.get("/companies/leu/valuation/latest", headers=AUTH_HEADERS)

    assert stored.status_code == 200
    body = stored.json()
    assert body["ticker"] == "LEU" and body["ai"] is False and body["customized"] is True
    assert body["as_of"] == second.json()["as_of"] and body["stored_at"]
    assert body["report"]["opening"]["bottom_line"] == second.json()["opening"]["bottom_line"]
    assert body["report"]["opening"]["bottom_line"] != first.json()["opening"]["bottom_line"]


def test_a_report_with_no_overrides_is_not_marked_customized() -> None:
    client.post("/companies/LEU/valuation", headers=AUTH_HEADERS)

    stored = client.get("/companies/LEU/valuation/latest", headers=AUTH_HEADERS).json()

    assert stored["customized"] is False


def test_the_list_has_only_companies_with_a_stored_valuation_newest_first_one_row_each() -> None:
    empty = client.get("/valuations", headers=AUTH_HEADERS)
    assert empty.status_code == 200 and empty.json() == []  # nothing built: nothing listed

    client.post("/companies/LEU/valuation", json={"price": 100}, headers=AUTH_HEADERS)
    client.post("/companies/LEU/valuation", json={"price": 150}, headers=AUTH_HEADERS)  # again
    client.post("/companies/BWXT/valuation", headers=AUTH_HEADERS)

    listed = client.get("/valuations", headers=AUTH_HEADERS).json()

    assert [r["ticker"] for r in listed] == ["BWXT", "LEU"]  # one row per ticker, newest first
    assert listed[0]["company_name"] and listed[1]["customized"] is True  # LEU's newest has a price
    assert set(listed[0]) == {"ticker", "company_name", "stored_at", "as_of", "ai", "customized"}
    assert "report" not in listed[0]  # the list never carries the (large) report
