from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ScreenResult(Base):
    """One scored run of one company against one theme's screen.

    Append-only by design (no unique constraint on company_id+theme_id):
    every screen run inserts new rows rather than overwriting the last one,
    so history/trend queries (e.g. a future `/themes/{id}/history`) are a
    plain SELECT ordered by `computed_at`, not a separate audit table.
    """

    __tablename__ = "screen_result"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"))
    theme_id: Mapped[int] = mapped_column(ForeignKey("theme.id"))
    score: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20))
    reasons: Mapped[list[str]] = mapped_column(JSONB, default=list)
    scoring_config_version: Mapped[str] = mapped_column(String(20))
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
