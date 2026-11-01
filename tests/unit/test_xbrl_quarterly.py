from datetime import date
from decimal import Decimal
from typing import Any

from app.clients.sec.fixture import fixture_company_facts
from app.services.config_loader import load_financial_metrics_config
from app.services.xbrl_facts import ExtractedFact, extract_facts, extract_quarterly_facts

CIK = "0001234567"
OURS = f"{CIK}-26-000001"  # the 10-K
Q1 = f"{CIK}-26-000007"  # the fixture's Q1 2026 10-Q
Q2 = f"{CIK}-26-000009"  # added by some tests: a later Q2 10-Q
CONFIG = load_financial_metrics_config()
FY_END = date(2025, 12, 31)


def quarterly(payload: dict[str, Any], year_end: date = FY_END) -> list[ExtractedFact]:
    return extract_quarterly_facts(payload, CONFIG, year_end).facts


def by_metric(facts: list[ExtractedFact]) -> dict[str, list[ExtractedFact]]:
    grouped: dict[str, list[ExtractedFact]] = {}
    for fact in facts:
        grouped.setdefault(fact.metric, []).append(fact)
    return grouped


def entry(
    end: str,
    val: int,
    accn: str,
    start: str | None = None,
    filed: str = "2026-08-06",
    fp: str = "Q2",
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "end": end,
        "val": val,
        "accn": accn,
        "form": "10-Q",
        "filed": filed,
        "fp": fp,
    }
    if start:
        row["start"] = start
    return row


def add_q2(payload: dict[str, Any]) -> dict[str, Any]:
    """A later 10-Q (Q2 2026) laid out like a real one: the 3-month and the 6-month
    period for the current and the prior year, and the fiscal year end repeated."""
    gaap = payload["facts"]["us-gaap"]
    gaap["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"] += [
        entry("2026-06-30", 90_000_000, Q2),
        entry("2025-12-31", 120_000_000, Q2),
    ]
    gaap["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"] += [
        entry("2026-06-30", 100_000_000, Q2, start="2026-01-01"),  # six months
        entry("2026-06-30", 60_000_000, Q2, start="2026-04-01"),  # the quarter alone
        entry("2025-06-30", 70_000_000, Q2, start="2025-01-01"),  # six months, a year earlier
        entry("2025-06-30", 40_000_000, Q2, start="2025-04-01"),
        entry(
            "2025-03-31", 30_000_000, Q2, start="2025-01-01"
        ),  # stray: a quarter ending elsewhere
    ]
    return payload


def test_reads_the_quarter_end_balance_sheet_and_ignores_the_repeated_year_end() -> None:
    facts = by_metric(quarterly(fixture_company_facts(CIK)))

    cash = facts["cash"]
    assert [(f.period_end, f.value) for f in cash] == [(date(2026, 3, 31), Decimal("80000000"))]
    # The 10-Q also lists the fiscal year end (120M) and, for equity, an older quarter end:
    # neither is the quarter end, so neither is kept.
    assert [f.period_end for f in facts["stockholders_equity"]] == [date(2026, 3, 31)]


def test_flows_are_the_year_to_date_with_the_same_period_a_year_earlier() -> None:
    revenue = by_metric(quarterly(fixture_company_facts(CIK)))["revenue"]

    assert [(f.period_start, f.period_end, f.value) for f in revenue] == [
        (date(2026, 1, 1), date(2026, 3, 31), Decimal("40000000")),
        (date(2025, 1, 1), date(2025, 3, 31), Decimal("30000000")),
    ]


def test_every_figure_says_which_report_it_came_from() -> None:
    result = extract_quarterly_facts(fixture_company_facts(CIK), CONFIG, FY_END)

    assert (result.accession, result.fiscal_period, result.period_end, result.filed) == (
        Q1,
        "Q1",
        date(2026, 3, 31),
        date(2026, 5, 6),
    )
    assert {f.source_form for f in result.facts} == {"10-Q"}
    assert {f.source_accession for f in result.facts} == {Q1}
    assert {f.fiscal_period for f in result.facts} == {"Q1"}


def test_annual_facts_record_their_own_source() -> None:
    facts = extract_facts(fixture_company_facts(CIK), OURS, CONFIG).facts

    assert {f.source_form for f in facts} == {"10-K"}
    assert {f.source_accession for f in facts} == {OURS}
    assert {f.fiscal_period for f in facts} == {"FY"}
    assert {f.source_filed for f in facts} == {date(2026, 3, 1)}


def test_the_most_recently_filed_10q_is_used_and_its_longest_period_is_the_year_to_date() -> None:
    result = extract_quarterly_facts(add_q2(fixture_company_facts(CIK)), CONFIG, FY_END)
    revenue = by_metric(result.facts)["revenue"]

    assert (result.accession, result.fiscal_period, result.period_end) == (
        Q2,
        "Q2",
        date(2026, 6, 30),
    )
    # Six months, not the 3-month period that also ends on 2026-06-30...
    assert (revenue[0].period_start, revenue[0].value) == (date(2026, 1, 1), Decimal("100000000"))
    # ...and its counterpart is the six months a year earlier, not the 3-month or the stray one.
    assert (revenue[1].period_start, revenue[1].period_end, revenue[1].value) == (
        date(2025, 1, 1),
        date(2025, 6, 30),
        Decimal("70000000"),
    )
    assert len(revenue) == 2


def test_a_10k_filed_after_the_10q_makes_the_10q_obsolete() -> None:
    # The stored 10-K is for a fiscal year ending after the latest 10-Q's quarter.
    result = extract_quarterly_facts(fixture_company_facts(CIK), CONFIG, date(2026, 12, 31))

    assert result.facts == [] and result.accession is None


def test_no_10q_in_the_payload_means_no_quarterly_figures() -> None:
    payload = fixture_company_facts(CIK)
    for concept in payload["facts"]["us-gaap"].values():
        concept["units"]["USD"] = [r for r in concept["units"]["USD"] if r["form"] == "10-K"]

    assert extract_quarterly_facts(payload, CONFIG, FY_END).facts == []


def test_amended_quarterly_reports_are_not_used() -> None:
    payload = fixture_company_facts(CIK)
    for concept in payload["facts"]["us-gaap"].values():
        for row in concept["units"]["USD"]:
            if row["form"] == "10-Q":
                row["form"] = "10-Q/A"

    assert extract_quarterly_facts(payload, CONFIG, FY_END).facts == []


def test_the_second_tag_alias_is_used_when_the_first_has_nothing_for_the_quarter() -> None:
    payload = fixture_company_facts(CIK)
    gaap = payload["facts"]["us-gaap"]
    gaap["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"] = [
        r
        for r in gaap["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"]
        if r["form"] == "10-K"
    ]
    gaap["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"] = {
        "units": {"USD": [entry("2026-03-31", 85_000_000, Q1, fp="Q1", filed="2026-05-06")]}
    }

    cash = by_metric(quarterly(payload))["cash"]

    assert cash[0].xbrl_tag.endswith("RestrictedCashAndRestrictedCashEquivalents")
    assert cash[0].value == Decimal("85000000")


def test_a_flow_with_no_prior_year_counterpart_keeps_only_the_current_period() -> None:
    payload = fixture_company_facts(CIK)
    rows = payload["facts"]["us-gaap"]["NetIncomeLoss"]["units"]["USD"]
    rows[:] = [r for r in rows if r["end"] != "2025-03-31"]

    net_income = by_metric(quarterly(payload))["net_income"]

    assert [f.value for f in net_income] == [Decimal("-5000000")]


def test_metrics_the_quarter_does_not_report_are_simply_absent() -> None:
    facts = by_metric(quarterly(fixture_company_facts(CIK)))

    assert "long_term_debt" not in facts  # nothing is estimated or carried over from the 10-K


def test_empty_payload_does_not_crash() -> None:
    assert extract_quarterly_facts({}, CONFIG, FY_END).facts == []
