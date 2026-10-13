from sqlalchemy import Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CompanyThemeTag(Base):
    """Why a company is considered part of a theme.

    One row per (company, theme). `source` records which signal produced
    the tag ("seed_list" or "keyword_score" -- "llm" is reserved for the
    extension point in app/extension_points/); `matched_keywords` records
    which configured keywords were found in the company's fundamentals
    description, as supporting evidence even when the tag itself came from
    the seed list.
    """

    __tablename__ = "company_theme_tag"
    __table_args__ = (UniqueConstraint("company_id", "theme_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"))
    theme_id: Mapped[int] = mapped_column(ForeignKey("theme.id"))
    source: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[float] = mapped_column(Float)
    # JSONB (not the generic, portable JSON type) because this project is
    # Postgres-only already -- pgvector rules out swapping databases later.
    matched_keywords: Mapped[list[str]] = mapped_column(JSONB, default=list)
