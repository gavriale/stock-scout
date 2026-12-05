from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.company import Company


def get_by_ticker(db: Session, ticker: str) -> Company | None:
    return db.execute(select(Company).where(Company.ticker == ticker.upper())).scalar_one_or_none()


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
