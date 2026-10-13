from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.screen import ScreenResult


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
