from datetime import date
from decimal import Decimal

from app.models.financial_fact import FinancialFact
from app.services.brief_sources import fact_sources, quarterly_sources, yoy_sources

LABELS = {"cash": "Cash", "revenue": "Revenue", "net_income": "Net income"}


def annual(metric: str, value: str, end: date, start: date | None = None) -> FinancialFact:
    return FinancialFact(
        metric=metric,
        xbrl_tag=f"us-gaap:{metric}",
        period_start=start,
        period_end=end,
        value=Decimal(value),
        unit="USD",
        source_form="10-K",
        source_accession="A-10K",
        source_filed=date(2026, 2, 11),
        fiscal_period="FY",
    )


def quarter(metric: str, value: str, end: date, start: date | None = None) -> FinancialFact:
    return FinancialFact(
        metric=metric,
        xbrl_tag=f"us-gaap:{metric}",
        period_start=start,
        period_end=end,
        value=Decimal(value),
        unit="USD",
        source_form="10-Q",
        source_accession="A-10Q",
        source_filed=date(2026, 8, 6),
        fiscal_period="Q2",
    )


FY_REVENUE = annual("revenue", "1000", date(2025, 12, 31), date(2025, 1, 1))
YTD_REVENUE = quarter("revenue", "600", date(2026, 6, 30), date(2026, 1, 1))
YTD_REVENUE_LAST_YEAR = quarter("revenue", "500", date(2025, 6, 30), date(2025, 1, 1))
FY_CASH = annual("cash", "200", date(2025, 12, 31))
CASH_NOW = quarter("cash", "250", date(2026, 6, 30))
ALL = [FY_REVENUE, YTD_REVENUE, YTD_REVENUE_LAST_YEAR, FY_CASH, CASH_NOW]


def lines(facts: list[FinancialFact], metrics: list[str] | None = None) -> list[str]:
    return [s.text for s in quarterly_sources(facts, LABELS, metrics)]


def test_a_balance_is_compared_with_the_last_fiscal_year_end() -> None:
    text = lines(ALL, ["cash"])[0]

    assert text == (
        "Cash: 250 USD as of 2026-06-30 (Q2 10-Q filed 2026-08-06) vs. 200 USD at the fiscal "
        "year end 2025-12-31; change +50 USD (+25.0%)."
    )


def test_a_flow_is_the_year_to_date_against_the_same_period_a_year_earlier() -> None:
    text = lines(ALL, ["revenue"])[0]

    assert text == (
        "Revenue, year to date (2026-01-01 to 2026-06-30; Q2 10-Q filed 2026-08-06): 600 USD "
        "vs. 500 USD for the same period a year earlier (2025-01-01 to 2025-06-30); "
        "change +100 USD (+20.0%)."
    )


def test_trailing_twelve_months_adds_the_year_to_date_and_drops_the_same_period_last_year() -> None:
    text = lines(ALL, ["revenue"])[1]

    assert text.startswith("Revenue, trailing twelve months to 2026-06-30: 1,100 USD")
    # 1000 + 600 - 500, and the three figures are named so the reader can check them.
    assert "1,000" in text and "600" in text and "500" in text


def test_trailing_twelve_months_cites_all_three_figures() -> None:
    sources = quarterly_sources(ALL, LABELS, ["revenue"])

    labels = [c.label for c in sources[1].citations]
    assert len(labels) == 3
    assert any("2025-01-01 to 2025-12-31" not in label and "10-Q" not in label for label in labels)
    assert sum("(Q2 10-Q)" in label for label in labels) == 2  # the two quarterly figures


def test_no_trailing_twelve_months_when_the_periods_do_not_join_up() -> None:
    # The year to date starts 90 days after the fiscal year ended: adding them would skip months.
    late_start = quarter("revenue", "300", date(2026, 6, 30), date(2026, 4, 1))
    last_year = quarter("revenue", "250", date(2025, 6, 30), date(2025, 4, 1))

    texts = lines([FY_REVENUE, late_start, last_year], ["revenue"])

    assert len(texts) == 1 and "year to date" in texts[0]


def test_no_trailing_twelve_months_without_the_prior_year_period() -> None:
    texts = lines([FY_REVENUE, YTD_REVENUE], ["revenue"])

    assert len(texts) == 1
    assert texts[0].endswith("600 USD.")  # no comparison invented


def test_a_52_week_year_that_ends_a_few_days_early_still_joins_up() -> None:
    fiscal_year = annual("revenue", "1000", date(2025, 12, 27), date(2024, 12, 29))
    to_date = quarter("revenue", "600", date(2026, 6, 27), date(2025, 12, 28))
    last_year = quarter("revenue", "500", date(2025, 6, 28), date(2024, 12, 29))

    assert any("trailing twelve months" in t for t in lines([fiscal_year, to_date, last_year]))


def test_a_loss_is_compared_by_the_size_of_the_prior_value() -> None:
    last_year = annual("net_income", "-100", date(2025, 12, 31), date(2025, 1, 1))
    to_date = quarter("net_income", "-40", date(2026, 6, 30), date(2026, 1, 1))
    prior = quarter("net_income", "-80", date(2025, 6, 30), date(2025, 1, 1))

    text = lines([last_year, to_date, prior])[0]

    assert "change +40 USD (+50.0%)" in text  # a smaller loss is an improvement


def test_no_percentage_when_the_prior_value_is_zero() -> None:
    to_date = quarter("net_income", "40", date(2026, 6, 30), date(2026, 1, 1))
    prior = quarter("net_income", "0", date(2025, 6, 30), date(2025, 1, 1))

    text = lines([to_date, prior])[0]

    assert "change +40 USD." in text and "%" not in text


def test_metrics_can_be_restricted_or_left_open() -> None:
    assert len(lines(ALL, ["cash"])) == 1
    assert len(lines(ALL)) == 3  # cash, revenue year to date, revenue trailing
    assert lines(ALL, ["net_income"]) == []


def test_without_any_quarterly_figures_there_are_no_quarterly_lines() -> None:
    assert lines([FY_REVENUE, FY_CASH]) == []


def test_quarterly_labels_name_the_span_and_the_report_so_they_are_not_mistaken_for_a_year() -> (
    None
):
    cited = quarterly_sources(ALL, LABELS, ["revenue"])[0].citations[0]

    assert cited.label == "us-gaap:revenue, 2026-01-01 to 2026-06-30 (Q2 10-Q)"
    assert cited.kind == "xbrl_fact"


def test_the_annual_lines_ignore_quarterly_rows() -> None:
    # fact_sources and yoy_sources describe fiscal years; mixing a half year in would mislead.
    sources, gaps = fact_sources(ALL, ["revenue"], LABELS)

    assert [s.text for s in sources] == ["Revenue: 1,000 USD (2025-01-01 to 2025-12-31)."]
    assert gaps == []
    assert yoy_sources(ALL, LABELS) == []  # only one annual year of each, so no year-on-year line
