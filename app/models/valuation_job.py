from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ValuationJobRecord(Base):
    """The audit record of one valuation job: what was asked, how far it got, what it cost and, if
    it failed, why (with the traceback). One row per job, kept after the in-memory job is gone.

    It is written by `app/services/job_audit.py`, which listens to the job; nothing reads it back
    into the app. It is for a person with a SQL prompt: "what happened to the GOOGL jobs today?"
    """

    __tablename__ = "valuation_job"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # the job's id (what the URL has)
    ticker: Mapped[str] = mapped_column(String(12), index=True)
    mode: Mapped[str] = mapped_column(String(10))  # full | short
    ai: Mapped[bool] = mapped_column(Boolean)  # the Claude step was asked for
    reused: Mapped[bool] = mapped_column(Boolean, default=False)  # answered from a stored report
    status: Mapped[str] = mapped_column(String(16), index=True)  # running|done|error|interrupted
    stage: Mapped[str] = mapped_column(String(16))  # the last stage it reached
    # Both times are stamped by the database (its clock), like `valuation_report.created_at`, so
    # comparing them is safe. The API container's clock can differ from the database's by seconds.
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)  # the meter's estimate
    budget_usd: Mapped[float] = mapped_column(Float, default=0.0)
    searches: Mapped[int] = mapped_column(Integer, default=0)
    calls: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # model calls per stage
    error_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    traceback: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The stored report this job produced or showed: the newest one for the ticker saved since the
    # job started (or, for a reused job, the one it showed). Null if none (failed, or not saved).
    report_id: Mapped[int | None] = mapped_column(
        ForeignKey("valuation_report.id", ondelete="SET NULL"), nullable=True
    )


class ValuationJobEvent(Base):
    """One thing that happened to a job, in order: it was created, it entered a stage, it finished.
    The gaps between `at` values say how long each stage took."""

    __tablename__ = "valuation_job_event"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("valuation_job.id", ondelete="CASCADE"), index=True
    )
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    kind: Mapped[str] = mapped_column(String(16))  # created | stage | finished | interrupted
    stage: Mapped[str | None] = mapped_column(String(16), nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)  # running cost at that moment
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
