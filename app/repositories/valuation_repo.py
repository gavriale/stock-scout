from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session

from app.models.valuation_record import ValuationRecord


def latest(db: Session, ticker: str) -> ValuationRecord | None:
    return (
        db.execute(
            select(ValuationRecord)
            .where(ValuationRecord.ticker == ticker.upper())
            .order_by(ValuationRecord.created_at.desc(), ValuationRecord.id.desc())
        )
        .scalars()
        .first()
    )


def latest_per_ticker(db: Session) -> list[Row[Any]]:
    """The newest stored valuation of every ticker, most recently stored first. Only the columns a
    list needs (not the report itself, which is large)."""
    stmt = (
        select(
            ValuationRecord.ticker,
            ValuationRecord.report["company_name"].astext.label("company_name"),
            ValuationRecord.as_of,
            ValuationRecord.created_at,
            ValuationRecord.ai,
            ValuationRecord.customized,
        )
        .distinct(ValuationRecord.ticker)
        .order_by(
            ValuationRecord.ticker, ValuationRecord.created_at.desc(), ValuationRecord.id.desc()
        )
    )
    return sorted(db.execute(stmt).all(), key=lambda r: r.created_at, reverse=True)


def add(
    db: Session,
    *,
    ticker: str,
    as_of: date,
    ai: bool,
    customized: bool,
    report: dict[str, Any],
) -> ValuationRecord:
    """Insert and flush; the service commits, as with every repository here."""
    record = ValuationRecord(
        ticker=ticker.upper(),
        as_of=as_of,
        ai=ai,
        customized=customized,
        report=report,
    )
    db.add(record)
    db.flush()
    return record
