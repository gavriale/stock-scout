"""The audit trail of valuation jobs: a listener that writes what happens to each job into the
`valuation_job` and `valuation_job_event` tables.

Why it exists: jobs live in memory, so after a restart (or a UI message you did not capture) nothing
said what a job did, what it cost, or why it failed. This keeps that, with the full traceback.

It is an *add-on*: `valuation_jobs.py` announces events and does not know this file exists. To see
what happened to the GOOGL jobs, in `psql`:

    SELECT id, status, stage, cost_usd, error_type, error_message, started_at
    FROM valuation_job WHERE ticker = 'GOOGL' ORDER BY started_at DESC;

    SELECT at, kind, stage, cost_usd, detail FROM valuation_job_event
    WHERE job_id = '<id>' ORDER BY at, id;

Writes use their own short database session, so they cannot disturb the job's session. If a write
fails, `valuation_jobs.notify` logs it and the job carries on.

Java/C# comparison: an observer (an event listener) registered at startup, the way you would add an
`ApplicationListener` in Spring or subscribe a handler to a domain event in .NET.
"""

import logging
import traceback
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import func

from app.db.base import SessionLocal
from app.models.valuation_job import ValuationJobRecord
from app.repositories import job_audit_repo
from app.services.valuation_jobs import Job, add_listener

logger = logging.getLogger(__name__)


class JobAudit:
    """Implements `JobListener`: one row per job, plus one event row per thing that happened."""

    def job_created(self, job: Job) -> None:
        with SessionLocal() as db:
            job_audit_repo.add_job(
                db,
                ValuationJobRecord(
                    id=job.id,
                    ticker=job.ticker,
                    mode=job.mode,
                    ai=job.ai,
                    reused=False,
                    status="running",
                    stage=job.stage,
                    budget_usd=job.budget_usd,
                    calls={},
                ),
            )
            job_audit_repo.add_event(db, job.id, "created", job.stage, 0.0)
            db.commit()

    def job_stage(self, job: Job) -> None:
        with SessionLocal() as db:
            record = job_audit_repo.get_job(db, job.id)
            if record is None:
                return
            self._copy_progress(record, job)
            job_audit_repo.add_event(db, job.id, "stage", job.stage, job.cost_usd)
            db.commit()

    def job_finished(self, job: Job, error: BaseException | None) -> None:
        with SessionLocal() as db:
            record = job_audit_repo.get_job(db, job.id)
            if record is None:
                return
            self._copy_progress(record, job)
            # A job still "running" here was cancelled (the task ended without an answer).
            status = "interrupted" if job.status == "running" else job.status
            record.status, record.reused, record.finished_at = status, job.reused, func.now()
            if error is not None:
                record.error_type = type(error).__name__
                record.traceback = "".join(
                    traceback.format_exception(type(error), error, error.__traceback__)
                )
            if job.error is not None:
                record.error_message = job.error
            elif status == "interrupted":
                record.error_message = "The job ended without an answer (cancelled)."
            if status == "done":
                since = job.stored_at if job.reused and job.stored_at else record.started_at
                record.report_id = job_audit_repo.report_id_since(db, job.ticker, since)
            detail = "reused a stored report" if job.reused else job.error
            job_audit_repo.add_event(db, job.id, "finished", job.stage, job.cost_usd, detail)
            db.commit()

    @staticmethod
    def _copy_progress(record: ValuationJobRecord, job: Job) -> None:
        record.stage, record.cost_usd, record.budget_usd = job.stage, job.cost_usd, job.budget_usd
        record.searches, record.calls = job.searches, dict(job.calls)


_AUDIT = JobAudit()


@asynccontextmanager
async def audit_lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """At API startup: start listening, and close the books on jobs a restart cut off.

    (FastAPI's `lifespan` is the startup/shutdown hook, like `IHostedService.StartAsync` in .NET
    or a Spring `ApplicationRunner`.) Marking leftover "running" rows assumes one API process,
    which is how this project runs; with several, one would mark the other's live jobs.
    """
    add_listener(_AUDIT)  # the same object every time, so a second startup adds nothing
    try:
        with SessionLocal() as db:
            ids = job_audit_repo.mark_running_as_interrupted(db)
            db.commit()
        if ids:
            logger.warning("Marked %d job(s) interrupted by a restart: %s", len(ids), ids)
    except Exception:
        logger.exception("Could not close the books on interrupted jobs (the API starts anyway)")
    yield
