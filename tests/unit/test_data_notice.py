from datetime import date
from decimal import Decimal

from app.models.filing import Filing
from app.models.financial_fact import FinancialFact
from app.services.data_notice import build_data_notice

FILING = Filing(filing_date=date(2026, 2, 11))


def fact(end: date) -> FinancialFact:
    return FinancialFact(
        metric="cash",
        xbrl_tag="us-gaap:Cash",
        period_start=None,
        period_end=end,
        value=Decimal("1"),
        unit="USD",
    )


def test_says_which_fiscal_year_and_filing_the_figures_come_from() -> None:
    notice = build_data_notice(FILING, [fact(date(2025, 12, 31)), fact(date(2024, 12, 31))])

    assert "fiscal year ended 2025-12-31" in notice  # the latest period, not the prior year
    assert "filed 2026-02-11" in notice
    assert "Quarterly reports filed after it are not included" in notice


def test_says_so_when_there_are_no_figures_at_all() -> None:
    notice = build_data_notice(FILING, [])

    assert "10-K filed 2026-02-11" in notice
    assert "No financial figures are stored" in notice
