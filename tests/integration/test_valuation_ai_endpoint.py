"""POST /companies/{ticker}/valuation?ai=true with the canned model: the Claude step is reachable
through the API, off by default, and never spends anything in tests."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.integration.test_history_endpoint import RichFactsSecClient

from app.clients.sec import get_sec_client
from app.config import settings
from app.main import app
from app.scripts.seed_universe import seed_all
from app.services.config_loader import load_valuation_ai_config

client = TestClient(app)
AUTH_HEADERS = {"X-API-Key": settings.api_key}


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Iterator[None]:
    seed_all()
    app.dependency_overrides[get_sec_client] = RichFactsSecClient
    config = load_valuation_ai_config().model_copy(update={"research_cache_dir": str(tmp_path)})
    monkeypatch.setattr("app.services.valuation_service.load_valuation_ai_config", lambda: config)
    yield
    app.dependency_overrides.clear()


def test_ai_true_with_the_canned_model_returns_a_report_with_written_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")

    response = client.post(
        "/companies/LEU/valuation?ai=true", json={"price": 100}, headers=AUTH_HEADERS
    )

    assert response.status_code == 200
    body = response.json()
    blocks = [b for s in body["steps"] for b in s["blocks"]]
    assert all(b["what_it_means"] for b in blocks)
    assert any("Claude step total" in n for n in body["notes"])
    assert "claude" in body["stages_built"]


def test_ai_true_with_the_step_off_is_a_clear_503_and_the_default_stays_arithmetic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "off")

    refused = client.post(
        "/companies/LEU/valuation?ai=true", json={"price": 100}, headers=AUTH_HEADERS
    )
    plain = client.post("/companies/LEU/valuation", json={"price": 100}, headers=AUTH_HEADERS)

    assert refused.status_code == 503 and "VALUATION_AI_PROVIDER" in refused.text
    assert plain.status_code == 200
    assert all(b["what_it_means"] is None for s in plain.json()["steps"] for b in s["blocks"])


def test_the_ai_step_writes_the_openings_company_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")

    response = client.post(
        "/companies/LEU/valuation?ai=true", json={"price": 100}, headers=AUTH_HEADERS
    )

    opening = response.json()["opening"]
    # this fixture's ledger is incomplete, so the bottom line has no value to put phrases around
    # (the margin endpoint's AI test covers the phrases on a complete ledger)
    assert "no DCF value is computed" in opening["bottom_line"]
    assert opening["disclosure"] is None  # LEU is not on the disclosure list
    assert opening["about"] == "Canned: what the company does."
    assert opening["special"] == "Canned: what is special about this case."
    assert opening["unusual_event"] is None  # the model had no event to report: the line is omitted
    assert opening["screen"].startswith("**Step 0, quick screen:")
