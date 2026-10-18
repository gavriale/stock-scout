import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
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
