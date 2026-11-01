from datetime import date
from decimal import Decimal

from app.models.filing import Filing
from app.models.financial_fact import FinancialFact
from app.services.data_notice import build_data_notice

FILING = Filing(filing_date=date(2026, 2, 11))


def fact(end: date, quarterly: bool = False) -> FinancialFact:
    return FinancialFact(
        metric="cash",
        xbrl_tag="us-gaap:Cash",
        period_start=None,
        period_end=end,
        value=Decimal("1"),
        unit="USD",
        source_form="10-Q" if quarterly else "10-K",
        source_filed=date(2026, 8, 6) if quarterly else date(2026, 2, 11),
        fiscal_period="Q2" if quarterly else "FY",
    )


def test_annual_only_says_which_fiscal_year_and_that_no_newer_quarter_is_stored() -> None:
    notice = build_data_notice(FILING, [fact(date(2025, 12, 31)), fact(date(2024, 12, 31))])

    assert "fiscal year ended 2025-12-31" in notice  # the latest period, not the prior year
    assert "filed 2026-02-11" in notice
    assert "No quarterly report newer than it is stored" in notice


def test_with_quarterly_figures_it_names_the_annual_year_and_the_latest_quarter() -> None:
    facts = [fact(date(2025, 12, 31)), fact(date(2026, 6, 30), quarterly=True)]

    notice = build_data_notice(FILING, facts)

    assert "Annual figures: fiscal year ended 2025-12-31 (10-K filed 2026-02-11)" in notice
    assert (
        "Latest quarterly figures: Q2 10-Q for the period ended 2026-06-30, filed 2026-08-06"
        in notice
    )
    assert "computed from these" in notice
    assert "not stored" not in notice


def test_says_so_when_there_are_no_figures_at_all() -> None:
    notice = build_data_notice(FILING, [])

    assert "10-K filed 2026-02-11" in notice
    assert "No financial figures are stored" in notice
