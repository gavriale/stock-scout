"""A company with no positive cash flow, through the API: the report switches to the revenue-margin
model by itself, says why, and always gives price, base/bear/bull value and the margin of safety."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.integration.test_history_endpoint import RichFactsSecClient
from tests.unit.test_valuation_margin import loss_maker

from app.clients.sec import get_sec_client
from app.config import settings
from app.main import app
from app.scripts.seed_universe import seed_all
from app.services.config_loader import load_valuation_ai_config

client = TestClient(app)
AUTH_HEADERS = {"X-API-Key": settings.api_key}


class LossMakerSecClient(RichFactsSecClient):
    async def get_company_facts(self, cik: str) -> dict[str, Any]:
        return loss_maker()


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Iterator[None]:
    seed_all()
    app.dependency_overrides[get_sec_client] = LossMakerSecClient
    config = load_valuation_ai_config().model_copy(update={"research_cache_dir": str(tmp_path)})
    monkeypatch.setattr("app.services.valuation_service.load_valuation_ai_config", lambda: config)
    yield
    app.dependency_overrides.clear()


def blocks(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {b["id"]: b for s in body["steps"] for b in s["blocks"]}


def test_the_report_switches_to_the_revenue_margin_model_and_gives_everything() -> None:
    response = client.post("/companies/LEU/valuation", json={"price": 10}, headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    bottom = body["opening"]["bottom_line"]
    assert bottom.startswith("Under my assumptions the value is about $")
    assert "against a price of $10.00" in bottom and "a margin of safety of" in bottom
    assert "The main risk is" in bottom and "the value falls to $" in bottom  # the bear value
    assert "no DCF value" not in bottom and "in the market" not in bottom
    assert any(
        "Revenue-margin model used" in n and "negative in 4 of the last 5" in n
        for n in body["notes"]
    )

    b = blocks(body)
    assert [r[0] for r in b["3"]["tables"][0]["rows"]] == [f"A{i}" for i in range(1, 9)]
    assert any("revenue-margin model" in x for x in b["3"]["bullets"])  # the report says why
    assert "FCF_t = Revenue_t × margin_t" in b["4"]["formula"]
    assert b["4"]["results"]["value_per_share"] is not None
    assert b["5"]["results"]["margin_of_safety_pct"] is not None  # given even when negative
    assert b["6"]["results"]["implied_growth_pct"] is not None
    assert b["7"]["results"]["value_bear"] <= b["7"]["results"]["value_base"]
    assert b["7"]["results"]["value_base"] <= b["7"]["results"]["value_bull"]
    assert {r[0] for r in b["4"]["tables"][1]["rows"]} and "A6 × A2" in b["4"]["tables"][1]["title"]


def test_the_model_can_be_forced_back_to_cash_flow() -> None:
    response = client.post(
        "/companies/LEU/valuation", json={"price": 10, "model": "cash_flow"}, headers=AUTH_HEADERS
    )

    assert response.status_code == 200
    # the cash-flow ledger has seven rows and, for this company, no usable cash-flow base
    rows = blocks(response.json())["3"]["tables"][0]["rows"]
    assert [r[0] for r in rows] == [f"A{i}" for i in range(1, 8)]
    assert "no DCF value" in response.json()["opening"]["bottom_line"]


def test_overrides_are_checked_against_the_revenue_margin_ranges() -> None:
    refused = client.post(
        "/companies/LEU/valuation",
        json={"price": 10, "overrides": {"A8": {"value": 0}}},
        headers=AUTH_HEADERS,
    )
    chosen = client.post(
        "/companies/LEU/valuation",
        json={"price": 10, "overrides": {"A6": {"value": 0.20}, "A2": {"value": 0.30}}},
        headers=AUTH_HEADERS,
    )

    assert refused.status_code == 422 and "never allowed" in refused.text
    assert chosen.status_code == 200
    ledger = blocks(chosen.json())["3"]["results"]
    assert ledger["A6"] == 0.20 and ledger["A2"] == 0.30


def test_the_ai_path_uses_the_same_model_and_scenarios(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")

    response = client.post(
        "/companies/LEU/valuation?ai=true", json={"price": 10}, headers=AUTH_HEADERS
    )

    assert response.status_code == 200
    body = response.json()
    assert "claude" in body["stages_built"]
    assert (
        "The main risk is a canned risk: in that scenario the value falls to $"
        in (body["opening"]["bottom_line"])
    )
    b = blocks(body)
    assert [r[0] for r in b["3"]["tables"][0]["rows"]] == [f"A{i}" for i in range(1, 9)]
    assert all(blk["what_it_means"] for blk in b.values())  # every text field was written
