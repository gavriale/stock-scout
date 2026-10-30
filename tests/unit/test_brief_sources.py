from datetime import date
from decimal import Decimal

from app.models.financial_fact import FinancialFact
from app.services.brief_sources import fact_sources, number_sources, yoy_sources

LABELS = {"cash": "Cash", "revenue": "Revenue", "net_income": "Net income"}


def fact(
    metric: str, value: str, end: date, start: date | None = None, tag: str = "us-gaap:X"
) -> FinancialFact:
    # SQLAlchemy models can be built without a database session, so pure
    # functions that take them are unit-testable like any other object.
    return FinancialFact(
        metric=metric,
        xbrl_tag=tag,
        period_start=start,
        period_end=end,
        value=Decimal(value),
        unit="USD",
    )


CASH_NOW = fact("cash", "120000000", date(2025, 12, 31), tag="us-gaap:Cash")
CASH_PRIOR = fact("cash", "90000000", date(2024, 12, 31), tag="us-gaap:Cash")
REV_NOW = fact("revenue", "150000000", date(2025, 12, 31), date(2025, 1, 1))
REV_PRIOR = fact("revenue", "100000000", date(2024, 12, 31), date(2024, 1, 1))


def test_fact_sources_list_latest_year_first_with_a_citation_each() -> None:
    sources, gaps = fact_sources([CASH_PRIOR, CASH_NOW], ["cash"], LABELS)

    assert [s.text for s in sources] == [
        "Cash: 120,000,000 USD (as of 2025-12-31).",
        "Cash: 90,000,000 USD (as of 2024-12-31).",
    ]
    assert gaps == []
    citation = sources[0].citations[0]
    assert (citation.kind, citation.xbrl_tag, citation.period_end) == (
        "xbrl_fact",
        "us-gaap:Cash",
        date(2025, 12, 31),
    )


def test_duration_facts_show_their_period() -> None:
    sources, _ = fact_sources([REV_NOW], ["revenue"], LABELS)

    assert sources[0].text == "Revenue: 150,000,000 USD (2025-01-01 to 2025-12-31)."


def test_metric_with_no_stored_figure_is_a_gap_not_a_source() -> None:
    sources, gaps = fact_sources([CASH_NOW], ["cash", "net_income"], LABELS)

    assert len(sources) == 1
    assert gaps == ["Net income"]


def test_yoy_computes_change_and_percentage_in_code() -> None:
    sources = yoy_sources([REV_NOW, REV_PRIOR], LABELS)

    assert len(sources) == 1
    assert sources[0].text == (
        "Revenue: 150,000,000 USD (2025-01-01 to 2025-12-31) vs. "
        "100,000,000 USD (2024-01-01 to 2024-12-31); change +50,000,000 USD (+50.0%)."
    )
    # Both years are cited, so a reader can check both numbers.
    assert [c.period_end for c in sources[0].citations] == [date(2025, 12, 31), date(2024, 12, 31)]


def test_yoy_skips_metrics_with_only_one_year() -> None:
    assert yoy_sources([CASH_NOW], LABELS) == []


def test_yoy_omits_percentage_when_prior_value_is_zero() -> None:
    zero = fact("net_income", "0", date(2024, 12, 31), date(2024, 1, 1))
    now = fact("net_income", "5000000", date(2025, 12, 31), date(2025, 1, 1))

    text = yoy_sources([now, zero], LABELS)[0].text

    assert text.endswith("change +5,000,000 USD.")
    assert "%" not in text


def test_yoy_percentage_uses_absolute_prior_for_a_loss() -> None:
    # A loss shrinking from -10M to -4M is a +6M improvement, shown as +60.0%.
    prior = fact("net_income", "-10000000", date(2024, 12, 31), date(2024, 1, 1))
    now = fact("net_income", "-4000000", date(2025, 12, 31), date(2025, 1, 1))

    assert "(+60.0%)" in yoy_sources([now, prior], LABELS)[0].text


def test_number_sources_assigns_s1_s2_in_order() -> None:
    sources, _ = fact_sources([CASH_NOW, CASH_PRIOR], ["cash"], LABELS)

    assert [s.id for s in number_sources(sources)] == ["S1", "S2"]
