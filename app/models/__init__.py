# Import every model module here so Base.metadata (used by Alembic
# autogenerate) knows about all of them, just by importing this package --
# same reason a Hibernate/EF Core entity-scan needs to see every entity class.
from app.models.brief import Brief
from app.models.company import Company
from app.models.filing import Filing, FilingChunk
from app.models.financial_fact import FinancialFact
from app.models.fundamentals import FundamentalsSnapshot
from app.models.screen import ScreenResult
from app.models.tag import CompanyThemeTag
from app.models.theme import Theme
from app.models.valuation_job import ValuationJobEvent, ValuationJobRecord
from app.models.valuation_record import ValuationRecord

__all__ = [
    "Brief",
    "Company",
    "CompanyThemeTag",
    "Filing",
    "FilingChunk",
    "FinancialFact",
    "FundamentalsSnapshot",
    "ScreenResult",
    "Theme",
    "ValuationJobEvent",
    "ValuationJobRecord",
    "ValuationRecord",
]
