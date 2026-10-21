from datetime import date
from decimal import Decimal
from typing import Any

from app.clients.sec.fixture import fixture_company_facts
from app.services.config_loader import load_financial_metrics_config
from app.services.xbrl_facts import ExtractedFact, extract_facts

CIK = "0001234567"
OURS = f"{CIK}-26-000001"  # the accession the fixture facts are tagged with
CONFIG = load_financial_metrics_config()


def by_metric(facts: list[ExtractedFact]) -> dict[str, list[ExtractedFact]]:
    grouped: dict[str, list[ExtractedFact]] = {}
    for f in facts:
        grouped.setdefault(f.metric, []).append(f)
    return grouped


def test_picks_current_and_prior_year_for_this_filing_only() -> None:
    result = extract_facts(fixture_company_facts(CIK), OURS, CONFIG)

    cash = by_metric(result.facts)["cash"]
    assert [(f.period_end, f.value) for f in cash] == [
        (date(2025, 12, 31), Decimal("120000000")),
        (date(2024, 12, 31), Decimal("90000000")),
    ]
    assert result.fiscal_year_end == date(2025, 12, 31)


def test_quarterly_filings_and_other_accessions_are_ignored() -> None:
    # The fixture has a 10-Q cash value of 80M and an older 10-K's 90M under a
    # different accession; neither may leak into this filing's figures.
    result = extract_facts(fixture_company_facts(CIK), OURS, CONFIG)

    values = {f.value for f in by_metric(result.facts)["cash"]}
    assert Decimal("80000000") not in values


def test_falls_back_to_the_second_tag_alias_and_ignores_non_annual_periods() -> None:
    result = extract_facts(fixture_company_facts(CIK), OURS, CONFIG)

    revenue = by_metric(result.facts)["revenue"]
    assert revenue[0].xbrl_tag == "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
    # The fixture also holds a 3-month revenue figure ending the same day;
    # it must not be picked over the full-year one.
    assert [f.value for f in revenue] == [Decimal("150000000"), Decimal("100000000")]
    assert revenue[0].period_start == date(2025, 1, 1)


def test_balance_sheet_values_have_no_start_date() -> None:
    result = extract_facts(fixture_company_facts(CIK), OURS, CONFIG)

    assert by_metric(result.facts)["total_assets"][0].period_start is None


def test_metric_with_no_matching_tag_is_reported_missing_not_guessed() -> None:
    result = extract_facts(fixture_company_facts(CIK), OURS, CONFIG)

    assert result.metrics_missing == ["long_term_debt"]
    assert "long_term_debt" not in by_metric(result.facts)


def test_filing_with_no_facts_marks_everything_missing() -> None:
    result = extract_facts(fixture_company_facts(CIK), "0000000000-00-000000", CONFIG)

    assert result.facts == []
    assert result.fiscal_year_end is None
    assert result.metrics_missing == [m.name for m in CONFIG.metrics]


def test_empty_payload_does_not_crash() -> None:
    result = extract_facts({}, OURS, CONFIG)

    assert result.facts == []
    assert len(result.metrics_missing) == len(CONFIG.metrics)


def test_first_tag_with_only_prior_year_data_is_skipped() -> None:
    payload: dict[str, Any] = fixture_company_facts(CIK)
    # Company stopped using the primary cash tag this year: it only has last
    # year's value, while the alias carries the current year.
    gaap = payload["facts"]["us-gaap"]
    gaap["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"] = [
        {"end": "2024-12-31", "val": 90_000_000, "accn": OURS, "form": "10-K"}
    ]
    gaap["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"] = {
        "units": {
            "USD": [
                {"end": "2025-12-31", "val": 125_000_000, "accn": OURS, "form": "10-K"},
            ]
        }
    }

    cash = by_metric(extract_facts(payload, OURS, CONFIG).facts)["cash"]

    assert cash[0].xbrl_tag.endswith("RestrictedCashAndRestrictedCashEquivalents")
    assert cash[0].value == Decimal("125000000")


def test_values_stay_exact_decimals() -> None:
    payload = fixture_company_facts(CIK)
    payload["facts"]["us-gaap"]["Assets"]["units"]["USD"][0]["val"] = 1234.56

    assets = by_metric(extract_facts(payload, OURS, CONFIG).facts)["total_assets"]

    assert assets[0].value == Decimal("1234.56")


def test_convertible_notes_tag_counts_as_debt() -> None:
    # Regression from a real filing: Planet Labs reports its debt only as
    # us-gaap:ConvertibleNotesPayable, which the first version of the config
    # did not list, so debt wrongly showed as missing.
    payload = fixture_company_facts(CIK)
    payload["facts"]["us-gaap"]["ConvertibleNotesPayable"] = {
        "units": {"USD": [{"end": "2025-12-31", "val": 446_884_000, "accn": OURS, "form": "10-K"}]}
    }

    result = extract_facts(payload, OURS, CONFIG)

    debt = by_metric(result.facts)["long_term_debt"]
    assert debt[0].value == Decimal("446884000")
    assert debt[0].xbrl_tag == "us-gaap:ConvertibleNotesPayable"
    assert result.metrics_missing == []
