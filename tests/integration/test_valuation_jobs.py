"""The background valuation job (POST /valuation-jobs, then poll) with the canned model, and the
research agent's search over a 10-K stored in the database (pgvector). No key, no network."""

import time
from collections.abc import Iterator
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update
from tests.integration.seed import seed_all, store_filing
from tests.integration.test_history_endpoint import RichFactsSecClient

from app.clients.embeddings import get_embedding_provider
from app.clients.embeddings.fake import FakeEmbeddingProvider
from app.clients.sec import get_sec_client
from app.clients.sec.fixture import FixtureSecClient
from app.config import settings
from app.db.base import SessionLocal
from app.main import app
from app.models.company import Company
from app.models.filing import Filing
from app.models.valuation_record import ValuationRecord
from app.repositories import company_repo, filing_repo
from app.services.config_loader import load_valuation_ai_config
from app.services.report_filing import stored_filing_passages

AUTH_HEADERS = {"X-API-Key": settings.api_key}


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Iterator[None]:
    seed_all()
    with SessionLocal() as db:  # no stored valuation from an earlier test or run may be reused
        db.execute(delete(ValuationRecord))
        db.commit()
    app.dependency_overrides[get_sec_client] = RichFactsSecClient
    app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider
    config = load_valuation_ai_config().model_copy(update={"research_cache_dir": str(tmp_path)})
    monkeypatch.setattr("app.services.valuation_service.load_valuation_ai_config", lambda: config)
    monkeypatch.setattr("app.routers.valuation_jobs.load_valuation_ai_config", lambda: config)
    monkeypatch.setattr(
        "app.services.valuation_service.get_embedding_provider", FakeEmbeddingProvider
    )
    yield
    app.dependency_overrides.clear()


def _wait(client: TestClient, job_id: str) -> dict[str, Any]:
    for _ in range(100):
        job = client.get(f"/valuation-jobs/{job_id}", headers=AUTH_HEADERS).json()
        if job["status"] != "running":
            return job  # type: ignore[no-any-return]
        time.sleep(0.1)
    raise AssertionError("the job did not finish")


def test_a_job_reports_its_stages_and_cost_and_ends_with_the_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")
    with TestClient(app) as client:  # a client with a running event loop keeps the job alive
        started = client.post(
            "/valuation-jobs",
            json={"ticker": "LEU", "ai": True, "request": {"price": 100}},
            headers=AUTH_HEADERS,
        )
        assert started.status_code == 200 and started.json()["status"] == "running"
        assert started.json()["budget_usd"] == 2.0

        job = _wait(client, started.json()["id"])

        assert job["status"] == "done", job["error"]
        assert [s["state"] for s in job["stages"]] == ["done"] * 4
        assert job["cost_usd"] > 0 and job["calls"]["research"] >= 2  # the loop's turns
        assert "claude" in job["report"]["stages_built"]
        assert any("10-K passages searched" in n for n in job["report"]["notes"])
        text = client.get(f"/valuation-jobs/{job['id']}/markdown", headers=AUTH_HEADERS)
        assert text.status_code == 200 and "LEU" in text.text


class NoDebtSecClient(RichFactsSecClient):
    """A company whose debt SEC's data does not carry under any tag we know (Oracle's case)."""

    async def get_company_facts(self, cik: str) -> dict[str, Any]:
        payload = await super().get_company_facts(cik)
        us_gaap = payload["facts"]["us-gaap"]
        for tag in [t for t in us_gaap if "Debt" in t or "Notes" in t or "Borrow" in t]:
            del us_gaap[tag]
        return payload


def test_a_missing_fact_stops_the_paid_step_before_anything_is_spent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")
    app.dependency_overrides[get_sec_client] = NoDebtSecClient
    with TestClient(app) as client:
        started = client.post(
            "/valuation-jobs",
            json={"ticker": "LEU", "ai": True, "request": {"price": 100}, "rebuild": True},
            headers=AUTH_HEADERS,
        )
        job = _wait(client, started.json()["id"])

        # The free build still shows the report, incomplete, and says what is missing.
        free = client.post("/companies/LEU/valuation", json={"price": 100}, headers=AUTH_HEADERS)

    assert job["status"] == "error"
    assert "was not started, so nothing was spent" in job["error"]
    assert "Net cash" in job["error"] and "Cash or debt is missing" in job["error"]
    assert job["cost_usd"] == 0 and job["calls"] == {} and job["report"] is None
    assert free.status_code == 200
    assert "ledger is incomplete" in free.json()["opening"]["bottom_line"]


def test_a_job_without_the_claude_step_is_refused_up_front_when_it_is_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "off")
    with TestClient(app) as client:
        refused = client.post(
            "/valuation-jobs", json={"ticker": "LEU", "ai": True}, headers=AUTH_HEADERS
        )
    assert refused.status_code == 503 and "VALUATION_AI_PROVIDER" in refused.text


def test_an_unknown_job_is_a_404() -> None:
    with TestClient(app) as client:
        missing = client.get("/valuation-jobs/nope", headers=AUTH_HEADERS)
    assert missing.status_code == 404


def test_search_over_a_stored_10k_uses_pgvector_and_labels_by_chunk_index() -> None:
    config = load_valuation_ai_config()
    ticker = "LEU"
    app.dependency_overrides[get_sec_client] = FixtureSecClient
    store_filing(ticker)
    embedder = FakeEmbeddingProvider()
    with SessionLocal() as db:
        company = company_repo.get_by_ticker(db, ticker)
        assert company is not None
        filing = filing_repo.get_latest_for_company(db, company.id)
        assert filing is not None

        filing_passages = stored_filing_passages(db, filing, config.filing, embedder)
        item = next(i for i in config.filing.items if filing_passages.has_item(i))
        found = filing_passages.search("revenue and risks of the business", item, 3)

        assert found and len(found) <= 3
        chunk_indexes = {
            c.chunk_index
            for c in filing_repo.get_chunks(db, filing_id=filing.id, section_item=item)
        }
        assert all(int(p.label.split(".")[1]) in chunk_indexes for p in found)
        assert filing_passages.shown == {p.label for p in found}
        assert "the stored copy" in filing_passages.origin


def _start(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post(
        "/valuation-jobs", json={"ticker": "LEU", "ai": True, **body}, headers=AUTH_HEADERS
    )
    assert response.status_code == 200
    return response.json()  # type: ignore[no-any-return]


def _set_stored_as_of(day: date) -> None:
    with SessionLocal() as db:
        db.execute(update(ValuationRecord).values(as_of=day))
        db.commit()


def test_the_same_report_asked_again_today_is_served_from_storage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")
    with TestClient(app) as client:
        first = _wait(client, _start(client)["id"])
        assert first["status"] == "done" and first["reused"] is False and first["cost_usd"] > 0

        again = _start(client)

        # answered at once, with the stored report: nothing built, nothing spent
        assert again["status"] == "done" and again["reused"] is True and again["stored_at"]
        assert again["cost_usd"] == 0 and again["calls"] == {}
        assert [s["state"] for s in again["stages"]] == ["done"] * 4
        assert (
            again["report"]["opening"]["bottom_line"] == first["report"]["opening"]["bottom_line"]
        )
        # the stored report renders to the very same Markdown as the one just built
        md_first = client.get(f"/valuation-jobs/{first['id']}/markdown", headers=AUTH_HEADERS).text
        md_again = client.get(f"/valuation-jobs/{again['id']}/markdown", headers=AUTH_HEADERS).text
        assert md_again == md_first


def test_rebuild_builds_again_even_when_a_stored_one_could_be_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")
    with TestClient(app) as client:
        _wait(client, _start(client)["id"])

        forced = _start(client, rebuild=True)

        assert forced["reused"] is False and forced["status"] == "running"
        assert _wait(client, forced["id"])["status"] == "done"


def test_a_customized_or_expired_or_less_capable_stored_report_is_not_reused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")
    with TestClient(app) as client:
        _wait(client, _start(client)["id"])

        # 1. the caller fixed a price: a different report
        chosen = _start(client, request={"price": 100})
        assert chosen["reused"] is False
        _wait(client, chosen["id"])  # (this build is stored, but it is customized)
        assert _start(client)["reused"] is False  # newest stored is customized: build the default

        # 2. a stored report older than reuse_max_age_days is expired; a younger one is shown
        max_age = load_valuation_ai_config().reuse_max_age_days
        _wait(client, _start(client, rebuild=True)["id"])
        _set_stored_as_of(date.today() - timedelta(days=max_age))
        assert _start(client)["reused"] is True  # exactly at the limit: still reused
        _set_stored_as_of(date.today() - timedelta(days=max_age + 1))
        assert _start(client)["reused"] is False


def test_a_plain_stored_report_cannot_stand_in_for_the_ai_analysis_but_not_the_reverse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")
    with TestClient(app) as client:
        plain = _wait(client, _start(client, ai=False)["id"])
        assert plain["status"] == "done" and plain["report"]["stages_built"] == [
            "1-2",
            "3-6",
            "7-11",
        ]

        wants_ai = _start(client, ai=True)
        assert wants_ai["reused"] is False  # the stored one has no Claude step
        _wait(client, wants_ai["id"])

        no_ai_needed = _start(client, ai=False)
        assert no_ai_needed["reused"] is True  # the stored AI report has everything a plain one has


def _stored_10k(ticker: str) -> tuple[int, int]:
    """(filings stored, chunks stored) for the ticker."""
    with SessionLocal() as db:
        company = company_repo.get_by_ticker(db, ticker)
        if company is None:
            return 0, 0
        filings = list(db.execute(select(Filing).where(Filing.company_id == company.id)).scalars())
        chunks = sum(filing_repo.count_chunks(db, f.id) for f in filings)
        return len(filings), chunks


def test_the_10k_the_research_downloads_is_stored_not_only_held_in_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")
    app.dependency_overrides[get_sec_client] = RichFactsSecClient
    with SessionLocal() as db:  # LEU is a seeded company with no stored filing
        company = company_repo.get_by_ticker(db, "LEU")
        assert company is not None
        db.execute(delete(Filing).where(Filing.company_id == company.id))
        db.commit()
    assert _stored_10k("LEU") == (0, 0)

    with TestClient(app) as client:
        job = _wait(client, _start(client)["id"])

    assert job["status"] == "done", job["error"]
    filings, chunks = _stored_10k("LEU")
    assert filings == 1 and chunks > 0  # saved with its chunks, like an ingest
    notes = job["report"]["notes"]
    assert any("10-K passages searched" in n and "the stored copy" in n for n in notes)
    assert not any("downloaded and indexed in memory" in n for n in notes)


class UnseededSecClient(RichFactsSecClient):
    """SEC's ticker list knows a company the database has never seen."""

    async def resolve_ticker(self, ticker: str):  # type: ignore[no-untyped-def]
        from app.clients.sec import TickerRef

        if ticker.upper() == "ZZTEST":
            return TickerRef(cik="0000000999", ticker="ZZTEST", name="Zed Test Corp")
        return None


def test_a_company_not_in_the_database_is_added_and_its_10k_stored_by_the_valuation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")
    app.dependency_overrides[get_sec_client] = UnseededSecClient
    assert _stored_10k("ZZTEST") == (0, 0)
    try:
        with TestClient(app) as client:
            job = _wait(client, _start(client, ticker="ZZTEST")["id"])

        assert job["status"] == "done", job["error"]
        with SessionLocal() as db:
            company = company_repo.get_by_ticker(db, "ZZTEST")
            assert company is not None and company.name == "Zed Test Corp"
        assert _stored_10k("ZZTEST")[0] == 1
    finally:  # the other tests count on the seeded companies only
        with SessionLocal() as db:
            company = company_repo.get_by_ticker(db, "ZZTEST")
            if company is not None:
                db.execute(delete(Filing).where(Filing.company_id == company.id))
                db.execute(delete(Company).where(Company.id == company.id))
                db.commit()


def test_a_valuation_without_the_claude_step_downloads_no_10k_so_stores_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app.dependency_overrides[get_sec_client] = UnseededSecClient
    with TestClient(app) as client:
        job = _wait(client, _start(client, ticker="ZZTEST", ai=False)["id"])

    assert job["status"] == "done", job["error"]
    assert _stored_10k("ZZTEST") == (0, 0)  # the arithmetic report reads the SEC figures only
