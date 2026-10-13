from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class FundamentalsSnapshot(Base):
    """A point-in-time fundamentals fetch for one company.

    Nullable fields are nullable on purpose: many small-cap names are
    unprofitable (no meaningful P/E) or don't disclose every metric. Missing
    data is stored as NULL, never as 0 or a guess -- the scoring model
    (app/services/screening_service.py) is built to handle that explicitly.

    Numeric (not Float) for the real financial figures: Python's `Decimal`
    avoids the binary floating-point rounding that `float` would introduce
    for money-like values -- the Python equivalent of using C#'s `decimal`
    instead of `double` for financial data.
    """

    __tablename__ = "fundamentals_snapshot"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"))
    as_of_date: Mapped[date] = mapped_column(Date)

    pe_ratio: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    eps: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    revenue_growth_yoy: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    gross_margin: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    debt_to_equity: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    cash: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    cash_burn_quarterly: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)

    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(20))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
