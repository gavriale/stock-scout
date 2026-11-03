from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.tag import CompanyThemeTag
from app.models.theme import Theme


def get_by_ticker(db: Session, ticker: str) -> Company | None:
    return db.execute(select(Company).where(Company.ticker == ticker.upper())).scalar_one_or_none()


def get_companies_by_theme(db: Session, theme_id: int) -> list[Company]:
    stmt = (
        select(Company)
        .join(CompanyThemeTag, CompanyThemeTag.company_id == Company.id)
        .where(CompanyThemeTag.theme_id == theme_id)
        .order_by(Company.ticker)
    )
    return list(db.execute(stmt).scalars().all())


def list_with_themes(db: Session) -> list[tuple[Company, list[str]]]:
    """Every company with the names of the themes it belongs to, ordered by ticker."""
    rows = db.execute(
        select(Company, Theme.name)
        .join(CompanyThemeTag, CompanyThemeTag.company_id == Company.id)
        .join(Theme, Theme.id == CompanyThemeTag.theme_id)
        .order_by(Company.ticker, Theme.name)
    ).all()
    grouped: dict[int, tuple[Company, list[str]]] = {}
    for company, theme_name in rows:
        grouped.setdefault(company.id, (company, []))[1].append(theme_name)
    return list(grouped.values())


def upsert_company(db: Session, *, cik: str, ticker: str, name: str) -> Company:
    company = db.execute(select(Company).where(Company.cik == cik)).scalar_one_or_none()
    if company is None:
        company = Company(cik=cik, ticker=ticker, name=name)
        db.add(company)
    else:
        company.ticker = ticker
        company.name = name
    db.flush()
    return company


def upsert_tag(
    db: Session, *, company_id: int, theme_id: int, source: str, confidence: float
) -> CompanyThemeTag:
    tag = db.execute(
        select(CompanyThemeTag).where(
            CompanyThemeTag.company_id == company_id,
            CompanyThemeTag.theme_id == theme_id,
        )
    ).scalar_one_or_none()
    if tag is None:
        tag = CompanyThemeTag(
            company_id=company_id,
            theme_id=theme_id,
            source=source,
            confidence=confidence,
            matched_keywords=[],
        )
        db.add(tag)
    else:
        tag.source = source
        tag.confidence = confidence
    db.flush()
    return tag


def update_tag_keywords(
    db: Session, *, company_id: int, theme_id: int, matched_keywords: list[str]
) -> None:
    tag = db.execute(
        select(CompanyThemeTag).where(
            CompanyThemeTag.company_id == company_id,
            CompanyThemeTag.theme_id == theme_id,
        )
    ).scalar_one_or_none()
    if tag is not None:
        tag.matched_keywords = matched_keywords
        db.flush()
