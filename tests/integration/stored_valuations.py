"""Test helper: put a stored valuation row in the database. A brief is only offered for a
company that has one, so brief and profile tests create it instead of relying on leftovers."""

from datetime import date

from sqlalchemy import delete

from app.db.base import SessionLocal
from app.models.valuation_record import ValuationRecord


def store_valuations(tickers: list[str]) -> None:
    with SessionLocal() as db:
        for ticker in tickers:
            db.add(
                ValuationRecord(
                    ticker=ticker.upper(),
                    as_of=date.today(),
                    ai=False,
                    customized=False,
                    report={"ticker": ticker.upper(), "company_name": f"{ticker.upper()} Test Co"},
                )
            )
        db.commit()


def remove_valuations(tickers: list[str] | None = None) -> None:
    """Remove the stored valuations of the tickers (all of them if none are given)."""
    with SessionLocal() as db:
        stmt = delete(ValuationRecord)
        if tickers is not None:
            stmt = stmt.where(ValuationRecord.ticker.in_([t.upper() for t in tickers]))
        db.execute(stmt)
        db.commit()
