"""A plain sentence saying how current a brief's numbers are.

A brief built from a 10-K filed in February is, by November, ten months out of
date for anything the company has reported since. Readers should never have to
work that out, so every brief states it. Pure function: no database, no model.
"""

from collections.abc import Sequence

from app.models.filing import Filing
from app.models.financial_fact import FinancialFact
from app.services.brief_sources import is_quarterly


def build_data_notice(filing: Filing, facts: Sequence[FinancialFact]) -> str:
    filed = filing.filing_date.isoformat()
    if not facts:
        return (
            f"Text is from the 10-K filed {filed}. No financial figures are stored for it, "
            "so this brief has none; run the financials ingest to add them."
        )
    annual = [f for f in facts if not is_quarterly(f)]
    quarterly = [f for f in facts if is_quarterly(f)]
    year_end = max(f.period_end for f in annual).isoformat() if annual else "unknown"
    if not quarterly:
        return (
            f"Figures are annual, from the 10-K for the fiscal year ended {year_end} "
            f"(filed {filed}). No quarterly report newer than it is stored."
        )
    newest = max(quarterly, key=lambda f: f.period_end)
    report = f"{newest.fiscal_period or 'quarterly'} {newest.source_form}"
    when = f", filed {newest.source_filed.isoformat()}" if newest.source_filed else ""
    return (
        f"Annual figures: fiscal year ended {year_end} (10-K filed {filed}). "
        f"Latest quarterly figures: {report} for the period ended "
        f"{newest.period_end.isoformat()}{when}. Year-to-date and trailing-twelve-month "
        "figures are computed from these."
    )
