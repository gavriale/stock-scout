from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.unit.test_history_facts import base_payload

from app.clients.sec import get_sec_client
from app.clients.sec.fixture import FixtureSecClient
from app.config import settings
from app.main import app
from app.scripts.seed_universe import seed_all

client = TestClient(app)
AUTH_HEADERS = {"X-API-Key": settings.api_key}


class RichFactsSecClient(FixtureSecClient):
    """The offline SEC client, but with a company-facts payload that has several years."""

    async def get_company_facts(self, cik: str) -> dict[str, Any]:
        return base_payload()


@pytest.fixture(autouse=True)
def seeded_with_offline_sec() -> Iterator[None]:
    seed_all()
    app.dependency_overrides[get_sec_client] = RichFactsSecClient
    yield
    app.dependency_overrides.clear()


def test_history_endpoint_returns_steps_one_and_two() -> None:
    response = client.get("/companies/LEU/valuation/history", headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["ticker"] == "LEU"
    assert body["fiscal_years"] == ["2023", "2024", "2025"]
    assert [b["id"] for b in body["blocks"]] == ["2.1", "2.2", "2.3", "2.4", "2.5"]
    assert body["columns"][-1]["label"] == "TTM"
    price = next(r for r in body["data_table"] if r["item"] == "Price")
    assert price["missing"] is True
    assert "operating_income" in body["metrics_missing"]


def test_history_for_an_unknown_ticker_is_404() -> None:
    response = client.get("/companies/NOPE/valuation/history", headers=AUTH_HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["type"] == "CompanyNotFoundError"


def test_history_requires_the_api_key() -> None:
    assert client.get("/companies/LEU/valuation/history").status_code in (401, 403)


def test_the_offline_default_gives_an_empty_history_not_an_error() -> None:
    app.dependency_overrides[get_sec_client] = FixtureSecClient  # its payload has no annual pairs

    response = client.get("/companies/LEU/valuation/history", headers=AUTH_HEADERS)

    assert response.status_code == 200
    assert isinstance(response.json()["columns"], list)
