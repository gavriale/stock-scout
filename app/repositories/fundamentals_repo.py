from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.clients.market_data.base import CompanyFundamentals
from app.models.fundamentals import FundamentalsSnapshot


def get_fresh_snapshots(
    db: Session, company_ids: list[int], not_before: datetime, source: str
) -> dict[int, FundamentalsSnapshot]:
    """Most recent *fresh* (fetched_at >= not_before) snapshot per company,
    for every id in `company_ids`, in one query. Only snapshots from `source` (the provider's
    name) count: after switching providers, rows saved by the old one (say synthetic fixture
    data) must never be served as if the new one had fetched them.

    This is the whole caching layer: the screening service only calls the
    real provider for a company missing from the returned dict, which
    keeps us well under free-tier rate limits (see Settings.
    fundamentals_cache_ttl_hours).

    Batched on purpose: an earlier version of this looked up one company
    at a time (a classic N+1 -- one query to list the theme's companies,
    then one more per company here), fine at 8 seeded companies but a real
    cost once the universe grows. Same "latest row per group" shape as
    screen_repo.get_latest_results: find each company's max fetched_at
    among its fresh rows, then join back to pull the full row.
    """
    if not company_ids:
        return {}

    latest_per_company = (
        select(
            FundamentalsSnapshot.company_id,
            func.max(FundamentalsSnapshot.fetched_at).label("max_fetched_at"),
        )
        .where(
            FundamentalsSnapshot.company_id.in_(company_ids),
            FundamentalsSnapshot.fetched_at >= not_before,
            FundamentalsSnapshot.source == source,
        )
        .group_by(FundamentalsSnapshot.company_id)
        .subquery()
    )

    stmt = select(FundamentalsSnapshot).join(
        latest_per_company,
        (FundamentalsSnapshot.company_id == latest_per_company.c.company_id)
        & (FundamentalsSnapshot.fetched_at == latest_per_company.c.max_fetched_at),
    )
    rows = db.execute(stmt).scalars().all()
    return {row.company_id: row for row in rows}


def create_snapshot(
    db: Session, company_id: int, fundamentals: CompanyFundamentals, source: str
) -> FundamentalsSnapshot:
    snapshot = FundamentalsSnapshot(
        company_id=company_id,
        as_of_date=fundamentals.as_of_date,
        pe_ratio=fundamentals.pe_ratio,
        eps=fundamentals.eps,
        revenue_growth_yoy=fundamentals.revenue_growth_yoy,
        gross_margin=fundamentals.gross_margin,
        debt_to_equity=fundamentals.debt_to_equity,
        cash=fundamentals.cash,
        cash_burn_quarterly=fundamentals.cash_burn_quarterly,
        description=fundamentals.description,
        source=source,
    )
    db.add(snapshot)
    db.flush()
    return snapshot


def snapshot_to_fundamentals(snapshot: FundamentalsSnapshot) -> CompanyFundamentals:
    return CompanyFundamentals(
        symbol="",  # caller fills in the ticker; not stored on the snapshot row itself
        description=snapshot.description,
        pe_ratio=snapshot.pe_ratio,
        eps=snapshot.eps,
        revenue_growth_yoy=snapshot.revenue_growth_yoy,
        gross_margin=snapshot.gross_margin,
        debt_to_equity=snapshot.debt_to_equity,
        cash=snapshot.cash,
        cash_burn_quarterly=snapshot.cash_burn_quarterly,
        as_of_date=snapshot.as_of_date,
    )
