from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Company(Base):
    """A company in the screenable universe.

    `Mapped[...]`/`mapped_column(...)` is SQLAlchemy 2.0's typed style: the
    `Mapped[str]` annotation is what both mypy and SQLAlchemy read, so the
    column's Python type and its DB type are declared once, together --
    closer to a JPA `@Column` + field-type pairing than SQLAlchemy 1.x's
    untyped `Column(String)` class attributes.
    """

    __tablename__ = "company"

    id: Mapped[int] = mapped_column(primary_key=True)
    cik: Mapped[str] = mapped_column(String(10), unique=True, index=True)
    ticker: Mapped[str] = mapped_column(String(10), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
