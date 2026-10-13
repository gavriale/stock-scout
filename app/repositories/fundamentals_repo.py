from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.market_data.base import CompanyFundamentals
from app.models.fundamentals import FundamentalsSnapshot


def get_fresh_snapshot(
    db: Session, company_id: int, not_before: datetime
) -> FundamentalsSnapshot | None:
    """Most recent snapshot for this company, if it's newer than `not_before`.

    This is the whole caching layer: the screening service only calls the
    real provider when this returns None, which keeps us well under free-
    tier rate limits (see Settings.fundamentals_cache_ttl_hours).
    """
    stmt = (
        select(FundamentalsSnapshot)
        .where(
            FundamentalsSnapshot.company_id == company_id,
            FundamentalsSnapshot.fetched_at >= not_before,
        )
        .order_by(FundamentalsSnapshot.fetched_at.desc())
        .limit(1)
    )
    return db.execute(stmt).scalar_one_or_none()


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
