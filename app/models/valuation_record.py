from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ValuationRecord(Base):
    """A valuation report that was built, kept so it can be read again without rebuilding it (and,
    for an AI report, without paying for it twice). The newest row for a ticker is "the" valuation.

    The report is stored as the JSON the API returned. It is a snapshot: `as_of` and `created_at`
    say how old its price and numbers are, and nothing here updates them.
    """

    __tablename__ = "valuation_report"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(12), index=True)
    as_of: Mapped[date] = mapped_column(Date)  # the report's own date (its price is from then)
    ai: Mapped[bool] = mapped_column(Boolean)  # the Claude step wrote it
    customized: Mapped[bool] = mapped_column(Boolean)  # the caller fixed a price or assumptions
    report: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
