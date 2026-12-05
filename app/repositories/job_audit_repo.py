"""Reads and writes of the valuation job audit tables. Like every repository here: it flushes, the
caller commits."""

from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.valuation_job import ValuationJobEvent, ValuationJobRecord
from app.models.valuation_record import ValuationRecord


def add_job(db: Session, record: ValuationJobRecord) -> None:
    db.add(record)
    db.flush()


def get_job(db: Session, job_id: str) -> ValuationJobRecord | None:
    return db.get(ValuationJobRecord, job_id)


def add_event(
    db: Session,
    job_id: str,
    kind: str,
    stage: str | None,
    cost_usd: float,
    detail: str | None = None,
) -> None:
    db.add(
        ValuationJobEvent(job_id=job_id, kind=kind, stage=stage, cost_usd=cost_usd, detail=detail)
    )
    db.flush()


def report_id_since(db: Session, ticker: str, since: datetime) -> int | None:
    """The newest stored valuation of the ticker saved at or after `since`, if any."""
    return db.execute(
        select(ValuationRecord.id)
        .where(ValuationRecord.ticker == ticker.upper(), ValuationRecord.created_at >= since)
        .order_by(ValuationRecord.created_at.desc(), ValuationRecord.id.desc())
    ).scalar()


def mark_running_as_interrupted(db: Session) -> list[str]:
    """Jobs still "running" when the API starts were cut off by a restart: nothing is running them.
    Marks them `interrupted`, adds an event, and returns their ids."""
    ids = list(
        db.execute(
            select(ValuationJobRecord.id).where(ValuationJobRecord.status == "running")
        ).scalars()
    )
    if ids:
        message = "The API restarted while this job was running; the work was lost."
        db.execute(
            update(ValuationJobRecord)
            .where(ValuationJobRecord.id.in_(ids))
            .values(status="interrupted", finished_at=func.now(), error_message=message)
        )
        for job_id in ids:
            add_event(db, job_id, "interrupted", None, 0.0, message)
    return ids
