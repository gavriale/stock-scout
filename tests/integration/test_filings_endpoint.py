from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.clients.embeddings import get_embedding_provider
from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.sec import get_sec_client
from app.clients.sec.fixture import FixtureSecClient
from app.config import settings
from app.db.base import SessionLocal
from app.main import app
from app.models.filing import Filing
from app.repositories import company_repo
from app.scripts.seed_universe import seed_all

client = TestClient(app)
AUTH_HEADERS = {"X-API-Key": settings.api_key}


@dataclass
class Universe:
    active: list[str]  # tickers whose latest screen status is "active"
    rejected: list[str]


@pytest.fixture(scope="module", autouse=True)
def universe() -> Iterator[Universe]:
    """Seed, screen the Nuclear theme (fixture market data), swap the SEC and
    embedding clients for offline fakes, and start from a clean slate of
    stored filings. Everything is undone after the module runs.

    `app.dependency_overrides` is FastAPI's built-in way to replace any
    `Depends(...)` target for a test -- the equivalent of swapping a bean
    for a mock in a Spring test context.
    """
    seed_all()
    screen = client.post("/themes/nuclear-energy/screen", headers=AUTH_HEADERS).json()
    active = [r["ticker"] for r in screen["results"] if r["status"] == "active"]
    rejected = [r["ticker"] for r in screen["results"] if r["status"] == "rejected"]

    _delete_filings_for(active + rejected)
    app.dependency_overrides[get_sec_client] = FixtureSecClient
    app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider
    yield Universe(active=active, rejected=rejected)
    app.dependency_overrides.clear()
    _delete_filings_for(active + rejected)


def _delete_filings_for(tickers: list[str]) -> None:
    db = SessionLocal()
    try:
        ids = [c.id for t in tickers if (c := company_repo.get_by_ticker(db, t)) is not None]
        # filing_chunk rows go with them (ON DELETE CASCADE in the schema).
        db.execute(delete(Filing).where(Filing.company_id.in_(ids)))
        db.commit()
    finally:
        db.close()


def test_ingest_stores_sections_and_chunks_for_an_active_company(universe: Universe) -> None:
    ticker = universe.active[0]

    response = client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["ticker"] == ticker
    assert body["already_ingested"] is False
    assert body["form_type"] == "10-K"
    assert body["chunk_count"] >= 5
    assert body["sections_found"] == [
        "Business",
        "Risk Factors",
        "Legal Proceedings",
        "Management's Discussion and Analysis",
        "Quantitative and Qualitative Disclosures About Market Risk",
    ]
    assert body["sections_missing"] == []
    assert body["embedding_model"] == "fake-hash"


def test_ingesting_again_uses_the_cache(universe: Universe) -> None:
    ticker = universe.active[0]
    first = client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS).json()

    second = client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS).json()

    assert second["already_ingested"] is True
    assert second["accession_number"] == first["accession_number"]
    assert second["chunk_count"] == first["chunk_count"]
    assert second["sections_found"] == first["sections_found"]


def test_any_known_company_can_be_ingested_whatever_the_old_screen_said(
    universe: Universe,
) -> None:
    if not universe.rejected:
        pytest.skip("no rejected company under the current scoring config")

    response = client.post(
        f"/companies/{universe.rejected[0]}/filings/ingest", headers=AUTH_HEADERS
    )

    assert response.status_code == 200 and response.json()["chunk_count"] > 0


def test_unknown_ticker_returns_404() -> None:
    response = client.post("/companies/NOPE/filings/ingest", headers=AUTH_HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["type"] == "CompanyNotFoundError"


def test_filing_endpoints_require_api_key(universe: Universe) -> None:
    ticker = universe.active[0]

    assert client.post(f"/companies/{ticker}/filings/ingest").status_code == 401
    assert client.get(f"/companies/{ticker}/filings/search?q=risk").status_code == 401


def test_search_ranks_the_matching_section_first(universe: Universe) -> None:
    ticker = universe.active[0]
    client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS)

    response = client.get(
        f"/companies/{ticker}/filings/search",
        params={"q": "customer concentration risk"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["query"] == "customer concentration risk"
    results = body["results"]
    assert results[0]["section_name"] == "Risk Factors"
    assert "Customer concentration" in results[0]["text"]
    similarities = [r["similarity"] for r in results]
    assert similarities == sorted(similarities, reverse=True)


def test_search_can_be_limited_to_one_section_and_a_result_count(universe: Universe) -> None:
    ticker = universe.active[0]
    client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS)

    response = client.get(
        f"/companies/{ticker}/filings/search",
        params={"q": "revenue and liquidity", "section": "7", "limit": 1},
        headers=AUTH_HEADERS,
    )

    results = response.json()["results"]
    assert len(results) == 1
    assert results[0]["section_item"] == "7"


def test_search_before_ingesting_returns_404(universe: Universe) -> None:
    if len(universe.active) < 2:
        pytest.skip("needs a second active company that has not been ingested")

    response = client.get(
        f"/companies/{universe.active[1]}/filings/search",
        params={"q": "anything at all"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 404
    assert response.json()["error"]["type"] == "FilingNotFoundError"


def test_search_refuses_when_the_embedding_model_changed(universe: Universe) -> None:
    ticker = universe.active[0]
    client.post(f"/companies/{ticker}/filings/ingest", headers=AUTH_HEADERS)

    class OtherModel(FakeEmbeddingProvider):
        name = "some-other-model"

    app.dependency_overrides[get_embedding_provider] = OtherModel
    try:
        response = client.get(
            f"/companies/{ticker}/filings/search", params={"q": "risk"}, headers=AUTH_HEADERS
        )
    finally:
        app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider

    assert response.status_code == 409
    assert response.json()["error"]["type"] == "EmbeddingModelMismatchError"


def test_search_validates_query_parameters(universe: Universe) -> None:
    ticker = universe.active[0]

    too_short = client.get(
        f"/companies/{ticker}/filings/search", params={"q": "x"}, headers=AUTH_HEADERS
    )
    bad_limit = client.get(
        f"/companies/{ticker}/filings/search",
        params={"q": "risk", "limit": 0},
        headers=AUTH_HEADERS,
    )

    assert too_short.status_code == 422
    assert bad_limit.status_code == 422
