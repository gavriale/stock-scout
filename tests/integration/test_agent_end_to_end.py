import asyncio
import json
from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import delete
from tests.integration.seed import TICKERS, seed_all, store_figures, store_filing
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

TICKER = TICKERS[0]


@pytest.fixture(scope="module", autouse=True)
def seeded() -> Iterator[None]:
    seed_all()
    _delete_filings_for([TICKER])
    app.dependency_overrides[get_sec_client] = FixtureSecClient
    app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider
    app.dependency_overrides[get_llm_client] = lambda: None  # extractive briefs
    yield
    app.dependency_overrides.clear()
    _delete_filings_for([TICKER])
    remove_valuations([TICKER])


def _delete_filings_for(tickers: list[str]) -> None:
    db = SessionLocal()
    try:
        ids = [c.id for t in tickers if (c := company_repo.get_by_ticker(db, t)) is not None]
        db.execute(delete(Filing).where(Filing.company_id.in_(ids)))
        db.commit()
    finally:
        db.close()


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


def test_agent_briefs_a_valued_company_from_its_stored_10k() -> None:
    _delete_filings_for([TICKER])
    store_valuations([TICKER])  # what building a valuation stores ...
    store_filing(TICKER)  # ... together with the 10-K
    store_figures(TICKER)  # ... and SEC's figures
    model = ScriptedChatModel(
        script=[
            tool_call("generate_brief", ticker=TICKER),
            say(f"Here is the brief of {TICKER}. Research lead only, not investment advice."),
        ]
    )

    result = asyncio.run(run_agent(f"Brief me on {TICKER}", model=model, api=real_app_api()))

    assert result.status == "ok"
    assert [(c.name, c.ok) for c in result.tool_calls] == [("generate_brief", True)]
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


def test_agent_passes_on_the_refusal_to_brief_a_company_with_no_valuation() -> None:
    remove_valuations([TICKER])
    model = ScriptedChatModel(
        script=[
            tool_call("generate_brief", ticker=TICKER),
            lambda messages: say(
                "No brief: " + json.loads(str(messages[-1].content))["error"]["message"]
            ),
        ]
    )

    result = asyncio.run(run_agent(f"Brief me on {TICKER}", model=model, api=real_app_api()))

    assert result.status == "ok"
    assert result.tool_calls[0].ok is False
    assert "Build its valuation first" in result.answer
