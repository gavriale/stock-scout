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


# --- the full valuation report endpoint ---------------------------------------------------


class GoldenSecClient(FixtureSecClient):
    async def get_company_facts(self, cik: str) -> dict[str, Any]:
        from tests.unit.golden_payload import golden_payload

        return golden_payload()


def test_valuation_endpoint_returns_the_report_document() -> None:
    app.dependency_overrides[get_sec_client] = GoldenSecClient
    body = {
        "price": 400.0,
        "overrides": {
            "A2": {"value": 0.12, "reason": "The report cuts the 18.2% FCF CAGR to 12%."},
            "A4": {"value": 0.11, "reason": "Cyclical company, dependence on one person."},
            "A5": {"value": 16, "reason": "Narrow moat, with a premium for energy and software."},
        },
    }

    response = client.post("/companies/LEU/valuation", json=body, headers=AUTH_HEADERS)

    assert response.status_code == 200
    report = response.json()
    assert [s["id"] for s in report["steps"]][:6] == ["1", "2", "3", "4", "5", "6"]
    step4 = next(s for s in report["steps"] if s["id"] == "4")
    assert step4["blocks"][0]["results"]["value_per_share"] == pytest.approx(49.81, abs=0.02)
    assert "price 400 was supplied by the caller" in " ".join(report["notes"])


def test_an_override_outside_its_range_without_a_reason_is_a_422() -> None:
    app.dependency_overrides[get_sec_client] = GoldenSecClient

    response = client.post(
        "/companies/LEU/valuation",
        json={"overrides": {"A2": {"value": 0.4}}},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 422
    assert response.json()["error"]["type"] == "AssumptionRejectedError"
