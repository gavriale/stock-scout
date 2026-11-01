from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Brief(Base):
    """A brief that an LLM wrote, stored so the same request is not paid for twice.

    Only LLM-written briefs are stored: the extractive mode is free and
    deterministic, so there is nothing to save. The row is tied to the `filing`
    it was written from (deleted with it), and to a `config_hash` that changes
    whenever anything the brief depends on changes (see services/brief_cache.py).
    """

    __tablename__ = "brief"

    id: Mapped[int] = mapped_column(primary_key=True)
    filing_id: Mapped[int] = mapped_column(ForeignKey("filing.id", ondelete="CASCADE"), index=True)
    generator: Mapped[str] = mapped_column(String(100))  # e.g. "claude:claude-sonnet-5-5"
    config_hash: Mapped[str] = mapped_column(String(64))
    # The sections exactly as returned to the caller (JSON), so a cache hit
    # needs no recomputation of any kind.
    sections: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    disclaimer: Mapped[str] = mapped_column(Text)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)  # what generating it cost
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("filing_id", "generator", "config_hash"),)
