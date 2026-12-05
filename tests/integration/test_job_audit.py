"""The audit trail: what the `valuation_job` tables say after a job succeeds, is reused, fails or is
cut off by a restart. Runs against the test database with the canned model: no key, no network."""

import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from tests.integration.test_valuation_jobs import (  # noqa: F401 (offline is an autouse fixture)
    AUTH_HEADERS,
    _start,
    _wait,
    offline,
)

from app.config import settings
from app.db.base import SessionLocal
from app.main import app
from app.models.valuation_job import ValuationJobEvent, ValuationJobRecord
from app.models.valuation_record import ValuationRecord
from app.services.job_audit import JobAudit


@pytest.fixture(autouse=True)
def empty_audit_tables() -> Iterator[None]:
    with SessionLocal() as db:
        db.execute(delete(ValuationJobEvent))
        db.execute(delete(ValuationJobRecord))
        db.commit()
    yield


def _audit(job_id: str) -> tuple[ValuationJobRecord, list[ValuationJobEvent]]:
    """The audit row of a job once it has left "running" (the page sees `done` a moment before the
    listener writes the final row, so wait for it)."""
    for _ in range(50):
        with SessionLocal() as db:
            record = db.get(ValuationJobRecord, job_id)
            if record is not None and record.status != "running":
                events = list(
                    db.execute(
                        select(ValuationJobEvent)
                        .where(ValuationJobEvent.job_id == job_id)
                        .order_by(ValuationJobEvent.at, ValuationJobEvent.id)
                    ).scalars()
                )
                db.expunge_all()
                return record, events
        time.sleep(0.1)
    raise AssertionError("the audit row never left 'running'")


def test_a_finished_job_is_recorded_with_its_stages_cost_and_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "valuation_ai_provider", "fake")
    with TestClient(app) as client:
        job = _wait(client, _start(client)["id"])

        record, events = _audit(job["id"])

    assert job["status"] == "done"
    assert record.ticker == "LEU" and record.status == "done" and record.ai is True
    assert record.reused is False and record.finished_at is not None
    assert record.cost_usd == pytest.approx(job["cost_usd"]) and record.cost_usd > 0
    assert record.budget_usd == 2.0 and record.calls["research"] >= 2
    assert record.error_type is None and record.traceback is None
    assert [e.kind for e in events][0] == "created" and events[-1].kind == "finished"
    assert [e.stage for e in events if e.kind == "stage"] == [
        "data", "research", "assumptions", "writer",
    ]  # fmt: skip
    with SessionLocal() as db:  # the audit row points at the report the job stored
        report = db.get(ValuationRecord, record.report_id)
    assert report is not None and report.ticker == "LEU"


def test_a_job_answered_from_storage_is_recorded_as_reused() -> None:
    with TestClient(app) as client:
        _wait(client, _start(client, ai=False)["id"])
        again = _start(client, ai=False)

        record, events = _audit(again["id"])

    assert again["reused"] is True
    assert record.reused is True and record.status == "done" and record.cost_usd == 0
    assert record.report_id is not None
    assert events[-1].detail == "reused a stored report"


def test_a_failed_job_keeps_the_error_and_the_traceback(monkeypatch: pytest.MonkeyPatch) -> None:
    async def explode(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the model sent 'moat' as a string")

    monkeypatch.setattr("app.services.valuation_service.build_valuation_report", explode)
    with TestClient(app) as client:
        job = _wait(client, _start(client, ai=False)["id"])

        record, events = _audit(job["id"])

    assert job["status"] == "error"
    assert record.status == "error" and record.error_type == "RuntimeError"
    assert "Something went wrong" in (record.error_message or "")  # what the page showed
    assert record.traceback and "the model sent 'moat' as a string" in record.traceback
    assert "Traceback (most recent call last)" in record.traceback
    assert events[-1].kind == "finished" and events[-1].detail == record.error_message
    assert record.report_id is None


def test_each_attempt_is_its_own_row_so_a_retry_can_be_compared_with_the_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}

    async def flaky(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        raise RuntimeError(f"attempt {calls['n']} failed")

    monkeypatch.setattr("app.services.valuation_service.build_valuation_report", flaky)
    with TestClient(app) as client:
        ids = [_wait(client, _start(client, ai=False, rebuild=True)["id"])["id"] for _ in range(2)]
        rows = [_audit(i)[0] for i in ids]

    assert [r.id for r in rows] == ids and len(set(ids)) == 2
    assert [r.status for r in rows] == ["error", "error"]
    assert ["attempt 1" in (r.traceback or "") for r in rows] == [True, False]
    assert ["attempt 2" in (r.traceback or "") for r in rows] == [False, True]


def test_a_job_left_running_by_a_restart_is_marked_interrupted_at_startup() -> None:
    with SessionLocal() as db:
        db.add(
            ValuationJobRecord(
                id="a" * 32, ticker="GOOGL", mode="full", ai=True, reused=False,
                status="running", stage="research", started_at=datetime.now(UTC),
                cost_usd=0.09, budget_usd=2.0, searches=1, calls={"research": 2},
            )
        )  # fmt: skip
        db.commit()

    with TestClient(app):  # starting the app runs the lifespan, which closes the books
        pass

    record, events = _audit("a" * 32)
    assert record.status == "interrupted" and record.finished_at is not None
    assert "restarted" in (record.error_message or "")
    assert record.stage == "research" and record.cost_usd == 0.09  # what it had reached is kept
    assert [e.kind for e in events] == ["interrupted"]


def test_a_failing_audit_write_does_not_break_the_job(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(self: JobAudit, job: Any) -> None:
        raise RuntimeError("the database is gone")

    monkeypatch.setattr(JobAudit, "job_stage", broken)
    with TestClient(app) as client:
        job = _wait(client, _start(client, ai=False)["id"])
        record, _ = _audit(job["id"])

    assert job["status"] == "done" and job["report"] is not None
    assert record.status == "done"  # the other events were still recorded
