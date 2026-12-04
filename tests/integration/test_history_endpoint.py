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
    assert [s["id"] for s in report["steps"]] == [str(n) for n in range(1, 12)]
    assert report["stages_built"] == ["1-2", "3-6", "7-11"]
    assert report["glossary"] and report["opening"]["flow"]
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


def test_bad_scenario_probabilities_and_unreasoned_moat_ratings_are_422() -> None:
    app.dependency_overrides[get_sec_client] = GoldenSecClient

    bad_probabilities = client.post(
        "/companies/LEU/valuation",
        json={"probabilities": {"bear": 0.5, "base": 0.5, "bull": 0.5}},
        headers=AUTH_HEADERS,
    )
    bad_moat = client.post(
        "/companies/LEU/valuation",
        json={"moat": {"rating": "wide"}},
        headers=AUTH_HEADERS,
    )
    bad_scenario = client.post(
        "/companies/LEU/valuation",
        json={"scenario_overrides": {"bull": {"A2": {"value": 0.5}}}},
        headers=AUTH_HEADERS,
    )

    assert bad_probabilities.status_code == bad_moat.status_code == bad_scenario.status_code == 422


def test_a_report_with_no_body_uses_the_rule_defaults_and_the_offline_price() -> None:
    app.dependency_overrides[get_sec_client] = GoldenSecClient

    response = client.post("/companies/LEU/valuation", headers=AUTH_HEADERS)

    assert response.status_code == 200
    report = response.json()
    step3 = next(s for s in report["steps"] if s["id"] == "3")
    assert step3["blocks"][0]["results"]["A2"] is not None  # a default, from the rules
    assert "against a price of $100.00" in report["opening"]["bottom_line"]  # the fixture price


def test_the_report_can_be_asked_for_as_markdown_and_in_short_mode() -> None:
    app.dependency_overrides[get_sec_client] = GoldenSecClient

    full = client.post("/companies/LEU/valuation?format=markdown", headers=AUTH_HEADERS)
    short = client.post("/companies/LEU/valuation?format=markdown&mode=short", headers=AUTH_HEADERS)

    assert full.status_code == short.status_code == 200
    assert full.headers["content-type"].startswith("text/markdown")
    assert full.text.startswith("# LEU — Valuation Report")
    assert "**Why:**" in full.text and "**Why:**" not in short.text
    assert "## Step 11: Summary" in short.text


def test_short_json_has_no_why_text() -> None:
    app.dependency_overrides[get_sec_client] = GoldenSecClient

    report = client.post("/companies/LEU/valuation?mode=short", headers=AUTH_HEADERS).json()

    blocks = [b for s in report["steps"] for b in s["blocks"]]
    assert blocks and all(b["why"] == "" and b["pitfall"] is None for b in blocks)
    assert all(b["what_we_do"] for b in blocks)


def test_a_bad_format_is_a_422() -> None:
    response = client.post("/companies/LEU/valuation?format=pdf", headers=AUTH_HEADERS)

    assert response.status_code == 422


class ListedSecClient(GoldenSecClient):
    """The offline client plus a ticker list, as SEC's would be."""

    async def resolve_ticker(self, ticker: str):  # type: ignore[no-untyped-def]
        from app.clients.sec import TickerRef

        if ticker.upper() == "ZZTEST":
            return TickerRef(cik="0000000999", ticker="ZZTEST", name="Zed Test Corp")
        return None


def test_a_ticker_outside_the_seeded_companies_is_resolved_through_sec() -> None:
    app.dependency_overrides[get_sec_client] = ListedSecClient

    response = client.post("/companies/zztest/valuation", headers=AUTH_HEADERS)

    assert response.status_code == 200
    report = response.json()
    assert report["ticker"] == "ZZTEST" and report["company_name"] == "Zed Test Corp"
    assert len(report["steps"]) == 11


def test_a_ticker_nobody_lists_is_a_404_that_says_so() -> None:
    app.dependency_overrides[get_sec_client] = ListedSecClient

    response = client.post("/companies/QQQQ/valuation", headers=AUTH_HEADERS)

    assert response.status_code == 404
    assert "SEC has no company listed" in response.json()["error"]["message"]
