"""Golden test: the Step 2 arithmetic must reproduce the TSLA report (2026-11-29).

The inputs are in tests/fixtures/tsla_2026_11_29.json (copied from the report's model script).
The EXPECTED numbers below are the ones printed in the report, written out by hand, so a
rounding or formula change shows up here. "Within rounding" = the report's own precision.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from app.services.config_loader import load_valuation_history_config
from app.services.history_anomalies import detect_anomalies
from app.services.history_calc import (
    TTM,
    Column,
    HistoryAnalysis,
    analyse,
    cagr,
    split_suspected_year,
)

DATA: dict[str, Any] = json.loads(
    (Path(__file__).parent.parent / "fixtures" / "tsla_2026_11_29.json").read_text(encoding="utf-8")
)
CONFIG = load_valuation_history_config()


def tsla_columns(split_adjusted: bool = True) -> list[Column]:
    columns = []
    for i, year in enumerate(DATA["years"]):
        columns.append(
            Column(
                label=str(year),
                revenue=DATA["revenue"][i],
                operating_income=DATA["operating_income"][i],
                pretax_income=DATA["pretax_income"].get(str(year)),
                net_income=DATA["net_income"][i],
                ocf=DATA["ocf"][i],
                capex=DATA["capex"][i],
                sbc=DATA["sbc"][i],
                d_and_a=DATA["d_and_a"][i],
                equity=DATA["equity"][i],
                cash=DATA["cash"][i],
                debt=DATA["debt"][i],
                shares=DATA["shares"][i],
                shares_balance_sheet=DATA["shares"][i],
            )
        )
    q = DATA["quarters"]
    columns.append(
        Column(
            label=TTM,
            revenue=sum(q["revenue"]),
            operating_income=sum(q["operating_income"]),
            net_income=sum(q["net_income"]),
            ocf=sum(q["ocf"]),
            capex=sum(q["capex"]),
            sbc=sum(q["sbc"]),
            d_and_a=sum(q["d_and_a"]),
            equity=DATA["latest_balance"]["equity"],
            cash=DATA["latest_balance"]["cash"],
            # The reference report's net cash (35.029) is built on current + long-term debt, so
            # this hand-made column keeps that as its debt; `_column` now prefers a reported total.
            debt=DATA["latest_balance"]["debt"],
            debt_reported=DATA["reported_total_debt_latest"],
            debt_from_parts=DATA["latest_balance"]["debt"],  # current + long-term: the cross-check
            shares=DATA["cover_shares"],
            shares_balance_sheet=DATA["balance_sheet_shares_latest"],
        )
    )
    return columns


@pytest.fixture(scope="module")
def tsla() -> HistoryAnalysis:
    return analyse(tsla_columns(), CONFIG, [])


def block(analysis: HistoryAnalysis, id: str) -> dict[str, Any]:
    return next(b for b in analysis.blocks if b.id == id).results


def test_free_cash_flow_2025_and_ttm(tsla: HistoryAnalysis) -> None:
    results = block(tsla, "2.1")
    assert results["fcf_2025"] == pytest.approx(6.220, abs=5e-4)
    assert results["fcf_ttm"] == pytest.approx(3.303, abs=5e-4)
    assert results["fcf_margin_ttm_pct"] == pytest.approx(3.2, abs=0.05)


def test_substitution_strings_show_the_arithmetic(tsla: HistoryAnalysis) -> None:
    lines = next(b for b in tsla.blocks if b.id == "2.1").substitution
    assert "FCF 2025 = 14.747 − 8.527 = 6.220" in lines
    assert "FCF TTM = 18.710 − 15.407 = 3.303" in lines


def test_fcf_minus_sbc(tsla: HistoryAnalysis) -> None:
    results = block(tsla, "2.2")
    assert results["fcf_minus_sbc_ttm"] == pytest.approx(-0.997, abs=5e-4)
    assert results["fcf_minus_sbc_2023"] == pytest.approx(2.545, abs=5e-4)
    assert results["fcf_minus_sbc_2024"] == pytest.approx(1.582, abs=5e-4)
    assert results["fcf_minus_sbc_2025"] == pytest.approx(3.395, abs=5e-4)


def test_growth_rates(tsla: HistoryAnalysis) -> None:
    by_label = {g.label: g for g in tsla.growth}
    assert by_label["Revenue, 10 years"].value_pct == pytest.approx(37.09, abs=0.01)
    assert by_label["Revenue, 5 years"].value_pct == pytest.approx(24.63, abs=0.01)
    assert by_label["FCF, 5 years"].value_pct == pytest.approx(18.16, abs=0.01)
    assert by_label["FCF, from the peak (2022 → 2025)"].value_pct == pytest.approx(-6.26, abs=0.01)


def test_ten_year_fcf_growth_is_not_computable_because_2015_is_negative(
    tsla: HistoryAnalysis,
) -> None:
    ten = next(g for g in tsla.growth if g.label == "FCF, 10 years")
    assert ten.value_pct is None
    assert ten.reason


def test_cagr_refuses_a_non_positive_base() -> None:
    assert cagr(-2.0, 6.0, 5) is None
    assert cagr(2.0, -6.0, 5) is None
    assert cagr(0.0, 6.0, 5) is None
    assert cagr(100.0, 121.0, 2) == pytest.approx(0.10)


def test_roic(tsla: HistoryAnalysis) -> None:
    results = block(tsla, "2.4")
    assert results["roic_pct_2025"] == pytest.approx(7.41, abs=0.01)
    assert results["roic_peak_year"] == "2022"
    assert results["roic_peak_pct"] == pytest.approx(38.17, abs=0.01)
    assert results["years_above_bar"] == ["2021", "2022", "2023"]  # "only three years (2021–2023)"
    lines = next(b for b in tsla.blocks if b.id == "2.4").substitution
    assert lines[0] == (
        "ROIC 2025 ≈ 4.355 × 0.79 / (82.137 + 8.376 − 44.059) = 3.440 / 46.454 = 7.41%"
    )


def test_ttm_roic_is_left_blank_like_the_report(tsla: HistoryAnalysis) -> None:
    assert tsla.derived[TTM].roic_pct is None


def test_down_years_dilution_and_net_cash(tsla: HistoryAnalysis) -> None:
    results = block(tsla, "2.5")
    assert results["years_fcf_fell"] == ["2017", "2023", "2024"]
    assert results["year_pairs_compared"] == 10
    assert results["shares_growth_decade_pct"] == pytest.approx(83.46, abs=0.01)
    assert results["shares_growth_to_cover_pct"] == pytest.approx(105.55, abs=0.01)
    assert results["sbc_pct_revenue_2025"] == pytest.approx(2.98, abs=0.01)
    assert results["sbc_pct_revenue_ttm"] == pytest.approx(4.15, abs=0.01)
    assert results["net_cash_latest"] == pytest.approx(35.029, abs=5e-4)
    assert results["net_cash_worst_year"] == "2018"
    assert results["net_cash_worst"] == pytest.approx(-9.33, abs=0.005)


# The report's summary table, one row per metric: 2015..2025, then TTM. The report prints two
# decimals (one for the percentages), so compare at that precision.
SUMMARY = {
    "revenue": [4.05, 7.00, 11.76, 21.46, 24.58, 31.54, 53.82, 81.46, 96.77, 97.69, 94.83, 103.57],
    "operating_margin_pct": [-17.7, -9.5, -13.9, -1.8, -0.3, 6.3, 12.4, 16.8, 9.2, 7.2, 4.6, 3.3],
    "fcf": [-2.16, -1.56, -4.14, -0.22, 0.97, 2.70, 3.48, 7.55, 4.36, 3.58, 6.22, 3.30],
    "fcf_minus_sbc": [-2.36, -1.90, -4.61, -0.97, 0.07, 0.97, 1.36, 5.99, 2.55, 1.58, 3.40, -1.00],
    "owner_earnings": [-1.15, -1.41, -2.16, -0.55, -0.65, 1.89, 6.46, 9.62, 6.78, 7.56, 5.77, 7.71],
    "fcf_margin_pct": [-53.4, -22.3, -35.2, -1.0, 3.9, 8.6, 6.5, 9.3, 4.5, 3.7, 6.6, 3.2],
    "roic_pct": [-20.5, -5.2, -10.0, -2.2, -0.4, 9.8, 23.8, 38.2, 16.3, 11.2, 7.4, None],
    "net_cash": [-1.68, -5.30, -8.61, -9.33, -7.66, 6.11, 8.83, 16.44, 19.52, 22.94, 35.68, 35.03],
}


@pytest.mark.parametrize("metric", sorted(SUMMARY))
def test_summary_table_matches_the_report(tsla: HistoryAnalysis, metric: str) -> None:
    expected = SUMMARY[metric]
    one_decimal = metric.endswith("_pct")
    for column, want in zip(tsla.columns, expected, strict=True):
        got = column.revenue if metric == "revenue" else getattr(tsla.derived[column.label], metric)
        if want is None:
            assert got is None, f"{metric} {column.label}"
        else:
            assert got is not None, f"{metric} {column.label}"
            assert got == pytest.approx(
                want, abs=0.051 if one_decimal else 0.0051
            ), f"{metric} {column.label}"


# --- anomalies ---------------------------------------------------------------------------


def test_anomaly_rules_find_what_the_report_found(tsla: HistoryAnalysis) -> None:
    found = {a.id: a for a in detect_anomalies(tsla.columns, tsla.derived, CONFIG.thresholds)}

    assert found["tax_benefit"].values["year"] == "2023"
    assert found["tax_benefit"].values["excess"] == pytest.approx(5.001, abs=5e-4)

    assert found["capex_surge"].values["ratio"] == pytest.approx(2.3, abs=0.01)
    assert found["capex_surge"].values["d_and_a"] == pytest.approx(6.704, abs=5e-4)

    mismatch = found["share_count_mismatch"]
    assert mismatch.values["cover"] == pytest.approx(3.952757946)
    assert mismatch.values["balance_sheet"] == pytest.approx(3.541)
    assert mismatch.values["used"] == mismatch.values["cover"]  # never picked silently: both shown
    assert "3.541" in mismatch.detail and "3.953" in mismatch.detail

    assert found["debt_mismatch"].values["reported_total"] == pytest.approx(16.445)
    assert found["debt_mismatch"].values["from_parts"] == pytest.approx(10.418)
    assert found["debt_mismatch"].values["used"] == pytest.approx(16.445)  # the total wins

    assert "shares_not_split_adjusted" not in found  # the fixture's counts are split-adjusted


def test_rules_stay_quiet_when_inputs_are_missing() -> None:
    columns = [Column(label="2024"), Column(label=TTM)]
    analysis = analyse(columns, CONFIG, [])

    assert detect_anomalies(columns, analysis.derived, CONFIG.thresholds) == []


def test_unadjusted_share_counts_are_flagged_and_dilution_is_not_computed() -> None:
    columns = tsla_columns()
    for column in columns[:6]:  # the years before the 2020 five-for-one split, as XBRL reports them
        assert column.shares is not None
        column.shares = column.shares / 5
        column.shares_balance_sheet = column.shares
    analysis = analyse(columns, CONFIG, [])

    assert split_suspected_year(columns, CONFIG.thresholds.split_suspect_ratio) is not None
    results = block(analysis, "2.5")
    assert results["shares_growth_decade_pct"] is None
    flagged = detect_anomalies(columns, analysis.derived, CONFIG.thresholds)
    assert "shares_not_split_adjusted" in {a.id for a in flagged}


def test_missing_inputs_give_missing_outputs_not_zero() -> None:
    column = Column(label="2024", ocf=10.0)  # no CapEx

    analysis = analyse([column], CONFIG, [])

    assert analysis.derived["2024"].fcf is None
    assert analysis.derived["2024"].fcf_minus_sbc is None


def test_every_block_hands_over_to_the_next_step(tsla: HistoryAnalysis) -> None:
    # SKILL.md: each step ends with a one-line transition; "what it means" and the pitfall are
    # the language-model step's, so they start empty.
    for b in tsla.blocks:
        assert b.transition
        assert b.what_it_means is None and b.pitfall is None


def test_fcf_margin_stability_is_reported(tsla: HistoryAnalysis) -> None:
    results = block(tsla, "2.1")
    assert results["fcf_margin_min_year"] == "2015"
    assert results["fcf_margin_min_pct"] == pytest.approx(-53.4, abs=0.05)
    assert results["fcf_margin_max_year"] == "2022"
    assert results["fcf_margin_max_pct"] == pytest.approx(9.3, abs=0.05)
    assert results["fcf_margin_stdev_pct"] > 0


def test_interest_income_overlap_and_dividend_noise_are_found_when_the_data_shows_them() -> None:
    from datetime import date

    columns = tsla_columns()
    columns[-1].interest_income = 1.75  # TTM: about 9% of OCF, with 35 of net cash
    analysis = analyse(columns, CONFIG, [])
    noise = [(date(2026, 3, 31), 0.04), (date(2026, 6, 30), 0.03)]

    found = {a.id: a for a in detect_anomalies(columns, analysis.derived, CONFIG.thresholds, noise)}

    assert "1.750" in found["interest_income_overlap"].detail
    assert found["interest_income_overlap"].values["net_cash"] == pytest.approx(35.029, abs=5e-4)
    assert "2 dividend payment(s)" in found["dividend_noise"].detail

    columns[-1].dividends_paid = 0.5  # SEC shows a payment too: a real dividend, not noise
    columns[-1].interest_income = 0.1  # and the interest is too small to matter
    again = {a.id for a in detect_anomalies(columns, analysis.derived, CONFIG.thresholds, noise)}
    assert "dividend_noise" not in again and "interest_income_overlap" not in again
