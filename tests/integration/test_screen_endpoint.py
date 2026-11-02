import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.clients.market_data import CompanyFundamentals, get_market_data_provider
from app.clients.market_data.fixture import FixtureMarketDataProvider
from app.config import settings
from app.core.exceptions import UpstreamProviderError
from app.db.base import SessionLocal
from app.main import app
from app.models.fundamentals import FundamentalsSnapshot
from app.scripts.seed_universe import seed_all

client = TestClient(app)
AUTH_HEADERS = {"X-API-Key": settings.api_key}


@pytest.fixture(scope="module", autouse=True)
def seeded_universe() -> None:
    """Runs the real seed script once for this test module -- against the
    same Postgres the app itself uses (see README's "Running outside
    Docker" for how DATABASE_URL is pointed at it). Idempotent (upserts),
    so re-running the suite never duplicates seed rows.
    """
    seed_all()


def test_screen_theme_returns_scored_results_for_every_seeded_company() -> None:
    response = client.post("/themes/nuclear-energy/screen", headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["theme"] == "Nuclear Energy"
    assert len(body["results"]) == 8
    tickers = {r["ticker"] for r in body["results"]}
    assert "LEU" in tickers
    for result in body["results"]:
        assert result["status"] in ("active", "rejected")
        assert len(result["reasons"]) == 5


@pytest.mark.parametrize(
    ("slug", "theme_name", "expected_count"),
    [
        ("ai", "AI", 6),
        ("quantum-computing", "Quantum Computing", 5),
        ("nuclear-energy", "Nuclear Energy", 8),
        ("silicon-photonics", "Silicon Photonics", 6),
        ("robotics", "Robotics", 6),
        ("space", "Space", 6),
    ],
)
def test_every_configured_theme_can_be_screened(
    slug: str, theme_name: str, expected_count: int
) -> None:
    response = client.post(f"/themes/{slug}/screen", headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["theme"] == theme_name
    assert len(body["results"]) == expected_count
    for result in body["results"]:
        assert result["status"] in ("active", "rejected")
        assert len(result["reasons"]) == 5


def test_screen_theme_requires_api_key() -> None:
    response = client.post("/themes/nuclear-energy/screen")

    assert response.status_code == 401


def test_screen_unknown_theme_returns_404() -> None:
    response = client.post("/themes/not-a-real-theme/screen", headers=AUTH_HEADERS)

    assert response.status_code == 404


def test_latest_screen_reflects_the_last_run() -> None:
    client.post("/themes/nuclear-energy/screen", headers=AUTH_HEADERS)

    response = client.get("/themes/nuclear-energy/screen/latest", headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["theme"] == "Nuclear Energy"
    assert len(body["results"]) == 8
    assert all("computed_at" in r for r in body["results"])


def test_list_themes_is_paginated() -> None:
    response = client.get("/themes?limit=1&offset=0", headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["limit"] == 1
    assert len(body["items"]) == 1
    assert body["total"] >= 6


def _delete_snapshots(source: str) -> None:
    """Only the snapshots a given provider saved: never touch another provider's (real) rows."""
    db = SessionLocal()
    try:
        db.execute(delete(FundamentalsSnapshot).where(FundamentalsSnapshot.source == source))
        db.commit()
    finally:
        db.close()


class _FailsFor(FixtureMarketDataProvider):
    """The fixture provider, except that the named tickers are "out of quota"."""

    def __init__(self, failing: set[str]) -> None:
        self.failing = failing
        self.asked: list[str] = []

    async def get_fundamentals(self, symbol: str) -> CompanyFundamentals:
        self.asked.append(symbol)
        if symbol in self.failing:
            raise UpstreamProviderError(f"out of quota for {symbol}")
        return await super().get_fundamentals(symbol)


def test_a_failed_fetch_keeps_the_others_and_the_next_run_asks_only_for_the_missing() -> None:
    _delete_snapshots("fixture")  # an empty cache, so every company is a cache miss
    flaky = _FailsFor({"LEU"})
    app.dependency_overrides[get_market_data_provider] = lambda: flaky
    try:
        first = client.post("/themes/nuclear-energy/screen", headers=AUTH_HEADERS)
        assert first.status_code == 502
        assert "LEU" in first.text and "saved" in first.text

        flaky.asked.clear()
        flaky.failing.clear()
        second = client.post("/themes/nuclear-energy/screen", headers=AUTH_HEADERS)
    finally:
        app.dependency_overrides.pop(get_market_data_provider, None)

    assert second.status_code == 200
    assert flaky.asked == ["LEU"]  # the other seven came from the saved snapshots


def test_snapshots_saved_by_another_provider_are_not_reused() -> None:
    # Whatever the fixture provider saved must not satisfy a screen run by a different provider.
    class _OtherProvider(FixtureMarketDataProvider):
        name = "other"

        def __init__(self) -> None:
            self.asked: list[str] = []

        async def get_fundamentals(self, symbol: str) -> CompanyFundamentals:
            self.asked.append(symbol)
            return await super().get_fundamentals(symbol)

    _delete_snapshots("other")
    client.post("/themes/nuclear-energy/screen", headers=AUTH_HEADERS)  # fixture rows now saved
    other = _OtherProvider()
    app.dependency_overrides[get_market_data_provider] = lambda: other
    try:
        response = client.post("/themes/nuclear-energy/screen", headers=AUTH_HEADERS)
    finally:
        app.dependency_overrides.pop(get_market_data_provider, None)
        _delete_snapshots("other")  # leave no rows behind for the next run to find fresh

    assert response.status_code == 200
    assert len(other.asked) == 8  # every company fetched again; none came from the fixture rows
