from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.security import require_api_key
from app.db.session import get_db
from app.repositories import valuation_repo
from app.schemas.valuation import StoredValuationSummary

router = APIRouter(
    prefix="/valuations", tags=["valuation"], dependencies=[Depends(require_api_key)]
)


@router.get("")
def list_stored_valuations(db: Session = Depends(get_db)) -> list[StoredValuationSummary]:
    """The companies that have a stored valuation, the newest stored one of each, most recently
    stored first. The web page's ticker suggestions come from here. Read one with
    GET /companies/{ticker}/valuation/latest."""
    return [
        StoredValuationSummary(
            ticker=row.ticker,
            company_name=row.company_name or row.ticker,
            stored_at=row.created_at,
            as_of=row.as_of,
            ai=row.ai,
            customized=row.customized,
        )
        for row in valuation_repo.latest_per_ticker(db)
    ]
