"""Reading the valuation report's inputs out of an XBRL company-facts payload (synthetic, shaped
like SEC's real one)."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.services.config_loader import load_valuation_history_config
from app.services.history_calc import TTM, build_columns
from app.services.history_facts import extract_history

CONFIG = load_valuation_history_config()
B = 1_000_000_000


def row(
    end: str,
    value: float,
    start: str | None = None,
    form: str = "10-K",
    filed: str = "2026-02-01",
    accn: str = "A-26-1",
    unit_scale: int = B,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "end": end,
        "val": int(value * unit_scale),
        "accn": accn,
        "form": form,
        "filed": filed,
    }
    if start:
        entry["start"] = start
    return entry


def payload(**tags: list[dict[str, Any]]) -> dict[str, Any]:
    """tags: "taxonomy:Tag" written as taxonomy__Tag (us_gaap__Revenues) -> list of rows, all in
    the tag's unit (shares for the two share counts, USD otherwise)."""
    facts: dict[str, Any] = {}
    for key, rows in tags.items():
        taxonomy, name = key.split("__")
        taxonomy = taxonomy.replace("_", "-")  # keyword names cannot hold a hyphen: us_gaap
        unit = (
            "shares"
            if name in {"CommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding"}
            else "USD"
        )
        facts.setdefault(taxonomy, {})[name] = {"units": {unit: rows}}
    return {"facts": facts}


def revenue_rows() -> list[dict[str, Any]]:
    return [
        # 2023 comes from an older tag name (below); 2024 and 2025 from the newer one.
        row("2024-12-31", 100, "2024-01-01", filed="2025-02-01", accn="A-25-1"),
        row("2025-12-31", 400, "2025-01-01"),
        # the 2024 figure restated by the later 10-K: the most recently filed value must win
        row("2024-12-31", 101, "2024-01-01"),
        # a quarter and a stub, which must never be taken for a year
        row("2025-12-31", 120, "2025-10-01"),
        row("2025-06-30", 30, "2025-05-01"),
    ]


def base_payload() -> dict[str, Any]:
    ten_q = {"form": "10-Q", "filed": "2026-11-01", "accn": "A-26-9"}
    return payload(
        us_gaap__RevenueFromContractWithCustomerExcludingAssessedTax=[
            *revenue_rows(),
            # the 10-Q: nine months this year and last, the quarter alone, all ending at the
            # quarter end or a year before it
            row("2026-09-30", 330, "2026-01-01", **ten_q),
            row("2026-09-30", 120, "2026-07-01", **ten_q),
            row("2025-09-30", 280, "2025-01-01", **ten_q),
        ],
        us_gaap__SalesRevenueNet=[
            row("2023-12-31", 80, "2023-01-01", filed="2024-02-01", accn="A-24-1")
        ],
        us_gaap__NetCashProvidedByUsedInOperatingActivities=[
            row("2024-12-31", 20, "2024-01-01"),
            row("2025-12-31", 50, "2025-01-01"),
            row("2026-09-30", 45, "2026-01-01", **ten_q),
            row("2025-09-30", 35, "2025-01-01", **ten_q),
        ],
        us_gaap__PaymentsToAcquirePropertyPlantAndEquipment=[
            row("2025-12-31", 30, "2025-01-01"),
        ],
        us_gaap__CashAndCashEquivalentsAtCarryingValue=[
            row("2024-12-31", 40),
            row("2025-12-31", 60),
            row("2026-09-30", 70, **ten_q),
            row("2025-12-31", 60, **ten_q),  # the 10-Q repeats the last year end: not a new quarter
        ],
        us_gaap__LongTermDebtNoncurrent=[row("2025-12-31", 10), row("2026-09-30", 12, **ten_q)],
        us_gaap__CommonStockSharesOutstanding=[
            row("2025-12-31", 3, unit_scale=B),
            row("2026-09-30", 3.1, unit_scale=B, **ten_q),
        ],
        dei__EntityCommonStockSharesOutstanding=[
            row("2026-10-15", 3.3, unit_scale=B, **ten_q),
            row("2026-02-10", 3.0, unit_scale=B),
        ],
    )


def test_annual_series_uses_one_tag_per_year_and_the_latest_restatement() -> None:
    facts = extract_history(base_payload(), CONFIG)

    revenue = facts.annual["revenue"]
    assert {y: p.value for y, p in revenue.items()} == {
        2023: Decimal(80 * B),
        2024: Decimal(101 * B),  # restated: the later filing wins over the 100 first reported
        2025: Decimal(400 * B),
    }
    assert revenue[2023].tag == "us-gaap:SalesRevenueNet"  # an older year, an older tag name
    assert revenue[2025].tag == "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
    assert facts.fiscal_year_ends == {
        2023: date(2023, 12, 31),
        2024: date(2024, 12, 31),
        2025: date(2025, 12, 31),
    }


def test_quarters_and_stubs_are_never_taken_for_a_year() -> None:
    facts = extract_history(base_payload(), CONFIG)

    assert facts.annual["revenue"][2025].value == Decimal(400 * B)  # not the 120 quarter


def test_trailing_twelve_months_is_last_year_plus_year_to_date_minus_prior_year_to_date() -> None:
    facts = extract_history(base_payload(), CONFIG)

    assert facts.quarter_end == date(2026, 9, 30)
    assert facts.ttm["revenue"] == Decimal((400 + 330 - 280) * B)  # not the 3-month 120
    assert facts.ttm["operating_cash_flow"] == Decimal((50 + 45 - 35) * B)


def test_a_flow_without_a_year_to_date_pair_has_no_ttm_instead_of_a_guess() -> None:
    facts = extract_history(base_payload(), CONFIG)

    assert "capex" not in facts.ttm  # the payload has no 10-Q CapEx


def test_balance_sheet_at_the_quarter_end_and_the_cover_page_count() -> None:
    facts = extract_history(base_payload(), CONFIG)

    assert facts.quarter_instants["cash"].value == Decimal(70 * B)
    assert facts.quarter_instants["debt_noncurrent"].value == Decimal(12 * B)
    assert facts.cover_shares is not None
    assert facts.cover_shares.end == date(2026, 10, 15)  # the newest cover value
    assert facts.cover_shares.value == Decimal(int(3.3 * B))


def test_no_newer_quarter_means_no_ttm_column() -> None:
    plain = base_payload()
    for taxonomy in plain["facts"].values():
        for tag in taxonomy.values():
            for unit, rows in tag["units"].items():
                tag["units"][unit] = [r for r in rows if r["form"] != "10-Q"]

    facts = extract_history(plain, CONFIG)
    columns, _ = build_columns(facts)

    assert facts.quarter_end is None
    assert [c.label for c in columns] == ["2023", "2024", "2025"]


def test_columns_are_in_billions_and_cash_includes_short_term_investments_when_present() -> None:
    data = base_payload()
    data["facts"]["us-gaap"]["ShortTermInvestments"] = {
        "units": {"USD": [row("2025-12-31", 5), row("2026-09-30", 6, form="10-Q")]}
    }

    columns, notes = build_columns(extract_history(data, CONFIG))

    by_label = {c.label: c for c in columns}
    assert by_label["2025"].cash == 65.0  # 60 + 5
    assert by_label["2025"].revenue == 400.0
    assert by_label[TTM].cash == 76.0  # 70 + 6 at the quarter end
    assert by_label[TTM].revenue == 450.0
    assert by_label[TTM].shares == 3.3  # the cover-page count; the balance-sheet one is kept apart
    assert by_label[TTM].shares_balance_sheet == 3.1
    assert not any(n.startswith("short_term_investments") for n in notes)


def test_an_optional_part_nobody_reported_is_noted_not_hidden() -> None:
    _, notes = build_columns(extract_history(base_payload(), CONFIG))

    assert any(n.startswith("short_term_investments") for n in notes)
    assert any(n.startswith("debt_current") for n in notes)


def test_required_metrics_without_any_value_are_listed_as_missing() -> None:
    facts = extract_history(base_payload(), CONFIG)

    assert "operating_income" in facts.metrics_missing
    assert "revenue" not in facts.metrics_missing
    assert "short_term_investments" not in facts.metrics_missing  # optional: never a gap


def test_an_empty_payload_gives_an_empty_history_not_an_error() -> None:
    facts = extract_history({"facts": {}}, CONFIG)
    columns, _ = build_columns(facts)

    assert columns == []
    assert "revenue" in facts.metrics_missing


def test_assembled_report_flags_the_missing_price_and_reports_both_share_counts() -> None:
    from app.services.history_service import assemble_history

    report = assemble_history("TEST", "Test Co", base_payload(), CONFIG)

    rows = {r.item: r for r in report.data_table}
    assert rows["Price"].missing is True  # no price source yet: shown as missing, never invented
    assert rows["Shares outstanding (cover page)"].value == "3,300,000,000"
    assert rows["Shares outstanding (cover page)"].as_of == date(2026, 10, 15)
    assert report.fiscal_years == ["2023", "2024", "2025"]
    assert [b.id for b in report.blocks] == ["2.1", "2.2", "2.3", "2.4", "2.5"]
    mismatch = next(a for a in report.anomalies if a.id == "share_count_mismatch")
    assert mismatch.values["cover"] == 3.3 and mismatch.values["balance_sheet"] == 3.1


def test_dividends_and_buybacks_are_collected_when_reported() -> None:
    data = base_payload()
    data["facts"]["us-gaap"]["PaymentsOfDividends"] = {
        "units": {"USD": [row("2025-12-31", 2, "2025-01-01")]}
    }

    columns, notes = build_columns(extract_history(data, CONFIG))

    assert {c.label: c.dividends_paid for c in columns}["2025"] == 2.0
    assert not any(n.startswith("dividends_paid") for n in notes)
    assert any(n.startswith("buybacks") for n in notes)  # nobody reported it: noted, not hidden


def test_a_company_whose_only_debt_is_convertible_notes_still_has_its_debt_and_net_cash() -> None:
    """Planet Labs reports no long-term-debt tag, only ConvertibleNotesPayable (and its securities
    as available-for-sale): without that tag its debt, and so its net cash, was missing."""
    data = payload(
        us_gaap__Revenues=[row("2025-12-31", 10, "2025-01-01")],  # gives the year its column
        us_gaap__CashAndCashEquivalentsAtCarryingValue=[
            row("2025-12-31", 0.4)
        ],  # row() values are in billions
        us_gaap__AvailableForSaleSecuritiesDebtSecuritiesCurrent=[row("2025-12-31", 0.45)],
        us_gaap__ConvertibleNotesPayable=[row("2025-12-31", 0.448)],
    )

    facts = extract_history(data, CONFIG)
    columns, _ = build_columns(facts)

    column = next(c for c in columns if c.label == "2025")
    assert column.debt == pytest.approx(0.448)  # in billions
    assert column.cash == pytest.approx(0.850)  # cash and equivalents plus the securities


def test_oracles_borrowings_tags_count_as_its_debt_so_its_net_cash_is_not_missing() -> None:
    """Oracle's latest 10-Q reports short-term borrowings as NotesPayableCurrent and long-term ones
    as LongTermNotesAndLoans, and no other debt tag: without them its debt, so its net cash and
    the whole assumption ledger, was missing."""
    data = payload(
        us_gaap__Revenues=[row("2025-12-31", 10, "2025-01-01")],
        us_gaap__CashAndCashEquivalentsAtCarryingValue=[row("2025-12-31", 36.4)],
        us_gaap__NotesPayableCurrent=[row("2025-12-31", 7.6)],
        us_gaap__LongTermNotesAndLoans=[row("2025-12-31", 117.7)],
    )

    columns, _ = build_columns(extract_history(data, CONFIG))

    column = next(c for c in columns if c.label == "2025")
    assert column.debt == pytest.approx(125.3)  # current plus long-term, in billions
    assert column.cash == pytest.approx(36.4)


def test_a_reported_total_debt_wins_over_adding_current_and_long_term_debt() -> None:
    """Adding current and long-term debt can count a part twice (one tag may already include the
    other), so a total the company reports is used when present; the parts are the fallback."""
    both = payload(
        us_gaap__Revenues=[row("2025-12-31", 10, "2025-01-01")],
        us_gaap__DebtCurrent=[row("2025-12-31", 0.2)],
        us_gaap__LongTermDebtNoncurrent=[row("2025-12-31", 0.5)],
        us_gaap__DebtLongtermAndShorttermCombinedAmount=[row("2025-12-31", 0.6)],
    )
    parts_only = payload(
        us_gaap__Revenues=[row("2025-12-31", 10, "2025-01-01")],
        us_gaap__DebtCurrent=[row("2025-12-31", 0.2)],
        us_gaap__LongTermDebtNoncurrent=[row("2025-12-31", 0.5)],
    )

    with_total = next(
        c for c in build_columns(extract_history(both, CONFIG))[0] if c.label == "2025"
    )
    without = next(
        c for c in build_columns(extract_history(parts_only, CONFIG))[0] if c.label == "2025"
    )

    assert with_total.debt == pytest.approx(0.6)  # not 0.7
    assert with_total.debt_from_parts == pytest.approx(0.7)
    assert without.debt == pytest.approx(0.7) and without.debt_reported is None


def test_nvidias_current_securities_tag_counts_as_cash_so_net_cash_is_not_understated() -> None:
    """NVIDIA's latest 10-Q tags its current marketable securities DebtSecuritiesCurrent (the older
    MarketableSecuritiesCurrent stops a year earlier), so without it net cash was -10.9 billion
    (cash 22.4 minus debt 33.4) instead of about +23 billion."""
    data = payload(
        us_gaap__Revenues=[row("2025-12-31", 10, "2025-01-01")],
        us_gaap__CashAndCashEquivalentsAtCarryingValue=[row("2025-12-31", 22.443)],
        us_gaap__DebtSecuritiesCurrent=[row("2025-12-31", 34.143)],
        us_gaap__LongTermDebt=[row("2025-12-31", 33.366)],
    )

    column = next(c for c in build_columns(extract_history(data, CONFIG))[0] if c.label == "2025")

    assert column.cash == pytest.approx(22.443 + 34.143)
    assert column.cash - column.debt == pytest.approx(23.22, abs=0.01)  # type: ignore[operator]
