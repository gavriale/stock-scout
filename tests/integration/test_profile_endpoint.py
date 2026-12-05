from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from tests.integration.stored_valuations import remove_valuations, store_valuations

from app.clients.embeddings import get_embedding_provider
from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.llm import get_llm_client
from app.clients.llm.fake import FakeLlmClient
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
def screened_tickers() -> Iterator[dict[str, list[str]]]:
    """Seed, screen Nuclear, and use the offline SEC client and embedder. Yields the active and
    the rejected tickers of that screen."""
    seed_all()
    results = client.post("/themes/nuclear-energy/screen", headers=AUTH_HEADERS).json()["results"]
    tickers = {
        "active": [r["ticker"] for r in results if r["status"] == "active"],
        "rejected": [r["ticker"] for r in results if r["status"] == "rejected"],
    }
    _delete_filings_for(tickers["active"])
    store_valuations(tickers["active"] + tickers["rejected"])  # a brief needs a valuation
    app.dependency_overrides[get_sec_client] = FixtureSecClient
    app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider
    yield tickers
    app.dependency_overrides.clear()
    _delete_filings_for(tickers["active"])
    remove_valuations(tickers["active"] + tickers["rejected"])


@pytest.fixture(autouse=True)
def fresh_state(screened_tickers: dict[str, list[str]]) -> Iterator[None]:
    """Each test starts with no stored filings and no model, and sets up its own."""
    _delete_filings_for(screened_tickers["active"])
    app.dependency_overrides[get_llm_client] = lambda: None
    yield
    app.dependency_overrides.pop(get_llm_client, None)


def _delete_filings_for(tickers: list[str]) -> None:
    db = SessionLocal()
    try:
        ids = [c.id for t in tickers if (c := company_repo.get_by_ticker(db, t)) is not None]
        db.execute(delete(Filing).where(Filing.company_id.in_(ids)))
        db.commit()
    finally:
        db.close()


def shared_llm() -> FakeLlmClient:
    """One fake model for every request in a test, so its call count spans requests."""
    llm = FakeLlmClient(input_tokens=100, output_tokens=20)
    app.dependency_overrides[get_llm_client] = lambda: llm
    return llm


def status(ticker: str) -> Any:
    return client.get(f"/companies/{ticker}/profile", headers=AUTH_HEADERS)


def build(ticker: str) -> Any:
    return client.post(f"/companies/{ticker}/profile", headers=AUTH_HEADERS)


def codes(steps: list[dict[str, str]]) -> list[str]:
    return [s["code"] for s in steps]


def test_nothing_stored_says_what_a_build_would_do_and_what_it_costs(
    screened_tickers: dict[str, list[str]],
) -> None:
    shared_llm()

    body = status(screened_tickers["active"][0]).json()

    assert body["state"] == "missing"
    assert body["brief"] is None
    assert codes(body["steps_needed"]) == ["filing", "financials", "brief"]
    assert body["estimated_input_tokens"] > 0 and body["estimated_output_tokens"] > 0
    assert body["generator"] == "fake"


def test_asking_for_the_status_costs_nothing_and_stores_nothing(
    screened_tickers: dict[str, list[str]],
) -> None:
    llm = shared_llm()
    ticker = screened_tickers["active"][0]

    status(ticker)
    status(ticker)

    assert llm.calls == []
    assert codes(status(ticker).json()["steps_needed"]) == ["filing", "financials", "brief"]


def test_building_runs_every_missing_step_once_then_the_brief_is_stored_and_free(
    screened_tickers: dict[str, list[str]],
) -> None:
    llm = shared_llm()
    ticker = screened_tickers["active"][0]

    first = build(ticker)
    calls_for_one_brief = len(llm.calls)
    second = build(ticker)

    assert first.status_code == 200
    assert codes(first.json()["steps_run"]) == ["filing", "financials", "brief"]
    assert first.json()["brief"]["cached"] is False
    assert calls_for_one_brief > 0
    # The second request is the whole point: no step runs and the model is not called.
    assert second.json()["steps_run"] == []
    assert second.json()["brief"]["cached"] is True
    assert len(llm.calls) == calls_for_one_brief
    assert second.json()["brief"]["sections"] == first.json()["brief"]["sections"]


def test_once_stored_the_status_returns_the_brief_itself_with_nothing_left_to_do(
    screened_tickers: dict[str, list[str]],
) -> None:
    llm = shared_llm()
    ticker = screened_tickers["active"][0]
    built = build(ticker).json()
    calls = len(llm.calls)

    body = status(ticker).json()

    assert body["state"] == "stored"
    assert body["steps_needed"] == []
    assert body["estimated_input_tokens"] == 0
    assert body["brief"]["sections"] == built["brief"]["sections"]
    assert len(llm.calls) == calls


def test_a_company_without_a_valuation_gets_no_brief_and_a_clear_reason(
    screened_tickers: dict[str, list[str]],
) -> None:
    shared_llm()
    ticker = screened_tickers["active"][0]
    remove_valuations([ticker])
    try:
        asked = status(ticker)
        built = build(ticker)
    finally:
        store_valuations([ticker])

    for response in (asked, built):
        assert response.status_code == 409
        error = response.json()["error"]
        assert error["type"] == "ValuationRequiredError"
        assert "Build its valuation first" in error["message"]


def test_a_company_that_was_rejected_by_the_old_screen_still_gets_a_brief_if_it_has_a_valuation(
    screened_tickers: dict[str, list[str]],
) -> None:
    if not screened_tickers["rejected"]:
        pytest.skip("the synthetic screen rejected nobody")
    shared_llm()

    response = build(screened_tickers["rejected"][0])

    assert response.status_code == 200  # the screen is not consulted any more
    assert codes(response.json()["steps_run"]) == ["filing", "financials", "brief"]


class ListedSecClient(FixtureSecClient):
    """The offline client plus SEC's ticker list, for a company that is not in the database."""

    async def resolve_ticker(self, ticker: str):  # type: ignore[no-untyped-def]
        from app.clients.sec import TickerRef

        if ticker.upper() == "ZZTEST":
            return TickerRef(cik="0000000999", ticker="ZZTEST", name="Zed Test Corp")
        return None


def test_a_valued_company_that_is_not_in_the_database_is_added_from_sec_then_briefed() -> None:
    shared_llm()
    store_valuations(["ZZTEST"])
    app.dependency_overrides[get_sec_client] = ListedSecClient
    try:
        before = status("ZZTEST").json()  # free: nothing is added by asking
        built = build("ZZTEST")
    finally:
        remove_valuations(["ZZTEST"])
        _delete_filings_for(["ZZTEST"])
        app.dependency_overrides[get_sec_client] = FixtureSecClient

    assert before["name"] == "ZZTEST Test Co"  # the name comes from the stored valuation
    assert codes(before["steps_needed"]) == ["filing", "financials", "brief"]
    assert built.status_code == 200
    assert codes(built.json()["steps_run"]) == ["filing", "financials", "brief"]
    with SessionLocal() as db:
        company = company_repo.get_by_ticker(db, "ZZTEST")
        assert company is not None and company.cik == "0000000999"


def test_without_a_model_the_brief_is_extractive_free_and_never_stored(
    screened_tickers: dict[str, list[str]],
) -> None:
    ticker = screened_tickers["active"][0]

    before = status(ticker).json()
    built = build(ticker).json()
    after = status(ticker).json()

    assert before["generator"] == "extractive"
    assert before["estimated_input_tokens"] == 0
    assert built["brief"]["generator"] == "extractive"
    assert after["state"] == "missing"  # nothing is stored in this mode, so it is rebuilt each time
    assert codes(after["steps_needed"]) == ["brief"]  # but the filing and figures are kept


def test_the_company_list_marks_which_briefs_are_already_stored(
    screened_tickers: dict[str, list[str]],
) -> None:
    shared_llm()
    ticker = screened_tickers["active"][0]
    build(ticker)

    rows = client.get("/companies", headers=AUTH_HEADERS).json()

    by_ticker = {r["ticker"]: r for r in rows}
    assert by_ticker[ticker]["brief_stored"] is True
    assert by_ticker[ticker]["themes"]  # shown next to the name in the suggestions
    others = [r for t, r in by_ticker.items() if t != ticker and r["brief_stored"]]
    assert all(r["ticker"] != ticker for r in others)
    assert len(rows) >= len(screened_tickers["active"])


def test_an_unknown_ticker_has_no_valuation_so_it_is_not_built() -> None:
    assert status("NOPE").status_code == 409
    assert build("NOPE").status_code == 409


def test_the_profile_endpoints_need_the_api_key(screened_tickers: dict[str, list[str]]) -> None:
    ticker = screened_tickers["active"][0]

    assert client.get(f"/companies/{ticker}/profile").status_code == 401
    assert client.post(f"/companies/{ticker}/profile").status_code == 401
    assert client.get("/companies").status_code == 401
