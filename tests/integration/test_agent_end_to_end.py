import asyncio
import json
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from tests.integration.stored_valuations import remove_valuations, store_valuations
from tests.unit.agent_fakes import ScriptedChatModel, say, tool_call

from app.agent.api_client import StockScoutApi
from app.agent.runner import run_agent
from app.clients.embeddings import get_embedding_provider
from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.llm import get_llm_client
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


@pytest.fixture(scope="module", autouse=True)
def active_tickers() -> Iterator[list[str]]:
    seed_all()
    screen = client.post("/themes/nuclear-energy/screen", headers=AUTH_HEADERS).json()
    tickers = [r["ticker"] for r in screen["results"] if r["status"] == "active"]
    _delete_filings_for(tickers)
    app.dependency_overrides[get_sec_client] = FixtureSecClient
    app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider
    app.dependency_overrides[get_llm_client] = lambda: None  # extractive briefs
    yield tickers
    app.dependency_overrides.clear()
    _delete_filings_for(tickers)


def _delete_filings_for(tickers: list[str]) -> None:
    db = SessionLocal()
    try:
        ids = [c.id for t in tickers if (c := company_repo.get_by_ticker(db, t)) is not None]
        db.execute(delete(Filing).where(Filing.company_id.in_(ids)))
        db.commit()
    finally:
        db.close()


# --- GET /companies/{ticker}/score ------------------------------------------


def test_score_returns_the_latest_result_per_theme(active_tickers: list[str]) -> None:
    ticker = active_tickers[0]

    response = client.get(f"/companies/{ticker}/score", headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["ticker"] == ticker
    nuclear = next(t for t in body["themes"] if t["theme_slug"] == "nuclear-energy")
    assert nuclear["status"] == "active"
    assert 0 <= nuclear["score"] <= 100
    assert nuclear["reasons"]


def test_score_for_an_unknown_ticker_is_404() -> None:
    response = client.get("/companies/NOPE/score", headers=AUTH_HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["type"] == "CompanyNotFoundError"


def test_score_requires_an_api_key(active_tickers: list[str]) -> None:
    assert client.get(f"/companies/{active_tickers[0]}/score").status_code == 401


# --- the agent against the real app ------------------------------------------


def real_app_api() -> StockScoutApi:
    """The agent's API client, wired straight into the FastAPI app in this
    process (httpx.ASGITransport): real routes, real database, no network.
    """
    return StockScoutApi(
        base_url="http://test",
        api_key=settings.api_key,
        max_retries=0,
        transport=httpx.ASGITransport(app=app),
    )


def test_agent_ingests_and_briefs_a_valued_company_through_the_real_service(
    active_tickers: list[str],
) -> None:
    ticker = active_tickers[0]
    _delete_filings_for([ticker])
    store_valuations([ticker])  # a brief is only offered for a company that has a valuation
    model = ScriptedChatModel(
        script=[
            tool_call("ingest_10k", ticker=ticker),
            tool_call("generate_brief", ticker=ticker),
            say(f"Here is the brief of {ticker}. Research lead only, not investment advice."),
        ]
    )

    try:
        result = asyncio.run(run_agent(f"Brief me on {ticker}", model=model, api=real_app_api()))
    finally:
        remove_valuations([ticker])

    assert result.status == "ok"
    assert [(c.name, c.ok) for c in result.tool_calls] == [
        ("ingest_10k", True),
        ("generate_brief", True),
    ]
    # What the model was actually shown for the brief: compact, cited, with the disclaimer.
    brief_seen_by_model = json.loads(
        next(
            m.content
            for m in reversed(model.seen[-1])
            if getattr(m, "name", "") == "generate_brief"
        )
    )
    assert brief_seen_by_model["ok"] is True
    brief = brief_seen_by_model["data"]
    assert len(brief["sections"]) == 5
    assert "not investment advice" in brief["disclaimer"]
    assert all(item["cited"] for s in brief["sections"] for item in s["items"])


def test_agent_surfaces_the_services_refusal_for_an_unknown_company() -> None:
    # The real service answers 404 with a message written to be passed on to the user.
    model = ScriptedChatModel(
        script=[
            tool_call("ingest_10k", ticker="NOPE"),
            lambda messages: say(
                "Could not ingest: " + json.loads(str(messages[-1].content))["error"]["message"]
            ),
        ]
    )

    result = asyncio.run(run_agent("Ingest NOPE", model=model, api=real_app_api()))

    assert result.status == "ok"
    assert result.tool_calls[0].ok is False
    assert "Unknown ticker 'NOPE'" in result.answer


def test_agent_passes_on_the_refusal_to_brief_a_company_with_no_valuation(
    active_tickers: list[str],
) -> None:
    ticker = active_tickers[0]
    remove_valuations([ticker])
    model = ScriptedChatModel(
        script=[
            tool_call("generate_brief", ticker=ticker),
            lambda messages: say(
                "No brief: " + json.loads(str(messages[-1].content))["error"]["message"]
            ),
        ]
    )

    result = asyncio.run(run_agent(f"Brief me on {ticker}", model=model, api=real_app_api()))

    assert result.status == "ok"
    assert result.tool_calls[0].ok is False
    assert "Build its valuation first" in result.answer
