from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.screen import ScreenResult
from app.models.theme import Theme


def record_result(
    db: Session,
    *,
    company_id: int,
    theme_id: int,
    score: float,
    status: str,
    reasons: list[str],
    scoring_config_version: str,
) -> ScreenResult:
    result = ScreenResult(
        company_id=company_id,
        theme_id=theme_id,
        score=score,
        status=status,
        reasons=reasons,
        scoring_config_version=scoring_config_version,
    )
    db.add(result)
    db.flush()
    return result


def get_latest_results(db: Session, theme_id: int) -> list[tuple[ScreenResult, Company]]:
    """The most recent ScreenResult per company for this theme.

    screen_result is append-only (a new row every run), so "latest" is a
    classic "latest row per group" query: find each company's max
    computed_at, then join back to pull the full row for that timestamp.
    """
    latest_per_company = (
        select(
            ScreenResult.company_id,
            func.max(ScreenResult.computed_at).label("max_computed_at"),
        )
        .where(ScreenResult.theme_id == theme_id)
        .group_by(ScreenResult.company_id)
        .subquery()
    )

    stmt = (
        select(ScreenResult, Company)
        .join(Company, Company.id == ScreenResult.company_id)
        .join(
            latest_per_company,
            (ScreenResult.company_id == latest_per_company.c.company_id)
            & (ScreenResult.computed_at == latest_per_company.c.max_computed_at),
        )
        .where(ScreenResult.theme_id == theme_id)
        .order_by(Company.ticker)
    )
    return [(row.ScreenResult, row.Company) for row in db.execute(stmt)]


def get_latest_for_company(db: Session, company_id: int) -> list[tuple[ScreenResult, Theme]]:
    """The company's most recent ScreenResult in each theme it was screened
    for. Same "latest row per group" shape as get_latest_results, grouped by
    theme instead of by company.
    """
    latest_per_theme = (
        select(
            ScreenResult.theme_id,
            func.max(ScreenResult.computed_at).label("max_computed_at"),
        )
        .where(ScreenResult.company_id == company_id)
        .group_by(ScreenResult.theme_id)
        .subquery()
    )
    stmt = (
        select(ScreenResult, Theme)
        .join(Theme, Theme.id == ScreenResult.theme_id)
        .join(
            latest_per_theme,
            (ScreenResult.theme_id == latest_per_theme.c.theme_id)
            & (ScreenResult.computed_at == latest_per_theme.c.max_computed_at),
        )
        .where(ScreenResult.company_id == company_id)
        .order_by(Theme.slug)
    )
    return [(row.ScreenResult, row.Theme) for row in db.execute(stmt)]


def is_company_active(db: Session, company_id: int) -> bool:
    """True if the company's most recent screen result in ANY theme is
    "active". `Company.is_active` is not used for this: screening records
    results per theme, so "active" is derived from them rather than kept as
    a second flag that could drift out of sync.
    """
    latest_per_theme = (
        select(
            ScreenResult.theme_id,
            func.max(ScreenResult.computed_at).label("max_computed_at"),
        )
        .where(ScreenResult.company_id == company_id)
        .group_by(ScreenResult.theme_id)
        .subquery()
    )
    stmt = (
        select(func.count())
        .select_from(ScreenResult)
        .join(
            latest_per_theme,
            (ScreenResult.theme_id == latest_per_theme.c.theme_id)
            & (ScreenResult.computed_at == latest_per_theme.c.max_computed_at),
        )
        .where(ScreenResult.company_id == company_id, ScreenResult.status == "active")
    )
    return db.execute(stmt).scalar_one() > 0
