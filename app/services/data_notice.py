"""A plain sentence saying how current a brief's numbers are.

A brief built from a 10-K filed in February is, by November, ten months out of
date for anything the company has reported since. Readers should never have to
work that out, so every brief states it. Pure function: no database, no model.
"""

from collections.abc import Sequence

from app.models.filing import Filing
from app.models.financial_fact import FinancialFact


def build_data_notice(filing: Filing, facts: Sequence[FinancialFact]) -> str:
    filed = filing.filing_date.isoformat()
    if not facts:
        return (
            f"Text is from the 10-K filed {filed}. No financial figures are stored for it, "
            "so this brief has none; run the financials ingest to add them."
        )
    year_end = max(f.period_end for f in facts).isoformat()
    return (
        f"Figures are annual, from the 10-K for the fiscal year ended {year_end} "
        f"(filed {filed}). Quarterly reports filed after it are not included."
    )
