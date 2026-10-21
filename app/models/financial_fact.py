from datetime import date
from decimal import Decimal

from sqlalchemy import Date, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class FinancialFact(Base):
    """One number taken from SEC's structured XBRL data for a stored filing,
    e.g. cash at 2025-12-31. Tied to the `filing` row (so every figure can be
    cited as "from filing <accession>") and deleted with it.

    A metric we could not find simply has no row: missing stays missing.
    """

    __tablename__ = "financial_fact"

    id: Mapped[int] = mapped_column(primary_key=True)
    filing_id: Mapped[int] = mapped_column(ForeignKey("filing.id", ondelete="CASCADE"), index=True)
    metric: Mapped[str] = mapped_column(String(40))  # our key from config, e.g. "cash"
    xbrl_tag: Mapped[str] = mapped_column(String(200))  # e.g. "us-gaap:Assets"
    period_start: Mapped[date | None] = mapped_column(Date)  # NULL for point-in-time values
    period_end: Mapped[date] = mapped_column(Date)
    # Numeric (exact decimal), not float: money values must not pick up
    # binary rounding noise. Python side is decimal.Decimal, like C# decimal /
    # Java BigDecimal.
    value: Mapped[Decimal] = mapped_column(Numeric(24, 2))
    unit: Mapped[str] = mapped_column(String(10))

    __table_args__ = (UniqueConstraint("filing_id", "metric", "period_end"),)
