"""Golden tests for Steps 3-6: the TSLA report's values go through the assumption ledger as
overrides (its judgment calls), and must reproduce its DCF, margin of safety and reverse DCF within
rounding. The rule defaults are tested separately, on their own."""

import pytest
from tests.unit.test_history_calc import tsla_columns

from app.services.config_loader import load_valuation_history_config, load_valuation_model_config
from app.services.history_calc import TTM, Column, analyse
from app.services.valuation_assumptions import (
    AssumptionRejectedError,
    Override,
    build_ledger,
)
from app.services.valuation_dcf import (
    DcfInputs,
    halfway,
    present_value_of_100,
    run_dcf,
    solve_increasing,
)
from app.services.valuation_model import compute_valuation

MODEL = load_valuation_model_config()
HISTORY = load_valuation_history_config()
PRICE = 400.0
TSLA_OVERRIDES = {  # the report's judgment calls (Step 3's ledger), g2 follows from the rule
    "A2": Override(0.12, "The report cuts the 18.2% FCF CAGR to 12% (margins have eroded)."),
    "A4": Override(0.11, "Cyclical company, dependence on one person."),
    "A5": Override(16, "Narrow moat, with a premium for the energy and software businesses."),
}


@pytest.fixture(scope="module")
def tsla_valuation():  # type: ignore[no-untyped-def]
    analysis = analyse(tsla_columns(), HISTORY, [])
    return compute_valuation(analysis, PRICE, None, TSLA_OVERRIDES, None, MODEL)


def analysis_of(columns: list[Column]):  # type: ignore[no-untyped-def]
    return analyse(columns, HISTORY, [])


# --- the report's numbers, through the ledger ----------------------------------------


def test_ledger_reproduces_the_reports_assumptions(tsla_valuation) -> None:  # type: ignore[no-untyped-def]
    ledger = tsla_valuation.ledger
    assert ledger.value("A1") == pytest.approx(6.702, abs=5e-4)  # average owner earnings 2023-25
    assert ledger.value("A2") == 0.12
    assert ledger.value("A3") == pytest.approx(0.075)  # halfway between 12% and 3%
    assert ledger.value("A4") == 0.11
    assert ledger.value("A5") == 16
    assert ledger.value("A6") == pytest.approx(3.952757946)  # the cover-page count
    assert ledger.value("A7") == pytest.approx(35.029, abs=5e-4)


def test_base_dcf_is_49_81(tsla_valuation) -> None:  # type: ignore[no-untyped-def]
    base = tsla_valuation.base
    assert base.value_per_share == pytest.approx(49.81, abs=0.02)
    assert base.sum_pv == pytest.approx(66.298, abs=0.01)
    assert base.pv_terminal == pytest.approx(95.554, abs=0.01)
    assert base.equity_value == pytest.approx(196.881, abs=0.02)
    assert base.terminal_share == pytest.approx(0.590, abs=0.001)
    assert base.years[0].fcf == pytest.approx(7.507, abs=0.001)
    assert base.years[9].fcf == pytest.approx(16.957, abs=0.005)


def test_bear_and_bull_scenarios_reproduce_the_report() -> None:
    shares, net_cash = 3.952757946, 35.029
    bear = run_dcf(DcfInputs(2.507, 0.05, halfway(0.05, 0.03), 0.11, 12, shares, net_cash))
    bull = run_dcf(DcfInputs(7.706, 0.40, halfway(0.40, 0.03), 0.11, 25, shares, net_cash))

    assert bear.value_per_share == pytest.approx(17.70, abs=0.02)
    assert bear.terminal_share == pytest.approx(0.471, abs=0.001)
    assert bull.value_per_share == pytest.approx(315.06, abs=0.05)
    assert bull.terminal_share == pytest.approx(0.798, abs=0.001)


def test_the_time_value_line() -> None:
    assert present_value_of_100(0.11) == pytest.approx(35.22, abs=0.005)


def test_sensitivity_grids_match_the_report(tsla_valuation) -> None:  # type: ignore[no-untyped-def]
    g = tsla_valuation.grids
    expected = [[43.81, 41.39, 39.18], [52.94, 49.81, 46.95], [78.45, 73.30, 68.61]]
    # the report's grid has r across 10/11/12% and g1 down 8/12/20%
    assert g.g1_values == pytest.approx([0.08, 0.12, 0.2])
    for got_row, want_row in zip(g.g1_by_r, expected, strict=True):
        assert got_row == pytest.approx(want_row, abs=0.05)
    a1_rows = [[21.92, 24.18, 29.27], [43.76, 49.81, 63.41], [48.99, 55.94, 71.57]]
    assert g.a1_values == pytest.approx([2.507, 6.702, 7.706], abs=5e-4)
    assert g.multiples == [12, 16, 25]
    for got_row, want_row in zip(g.a1_by_multiple, a1_rows, strict=True):
        assert got_row == pytest.approx(want_row, abs=0.05)


def test_margin_of_safety_is_minus_703_percent(tsla_valuation) -> None:  # type: ignore[no-untyped-def]
    assert tsla_valuation.margin_of_safety * 100 == pytest.approx(-703.08, abs=0.2)


def test_reverse_dcf_needs_41_59_percent_growth(tsla_valuation) -> None:  # type: ignore[no-untyped-def]
    rd = tsla_valuation.reverse
    assert rd.implied_growth * 100 == pytest.approx(41.59, abs=0.01)
    assert rd.check_value == pytest.approx(400.0, abs=0.01)  # the solve lands on the price
    assert rd.implied_fcf_year10 == pytest.approx(217.08, abs=0.1)
    assert rd.required_a1 == pytest.approx(64.023, abs=0.05)
    assert tsla_valuation.market_cap == pytest.approx(1581.1, abs=0.1)
    assert tsla_valuation.option_value == pytest.approx(1384.2, abs=0.2)
    assert tsla_valuation.option_per_share == pytest.approx(350.19, abs=0.02)


def test_bisection_gives_none_when_the_target_is_out_of_range() -> None:
    assert solve_increasing(lambda x: x, 0.0, 1.0, 5.0, 50) is None
    assert solve_increasing(lambda x: x, 0.0, 1.0, 0.25, 50) == pytest.approx(0.25)


# --- the rule defaults, on their own ----------------------------------------------------


def test_default_a1_a2_a3_come_from_the_rules() -> None:
    ledger = build_ledger(analysis_of(tsla_columns()), None, None, {}, MODEL)

    assert ledger.value("A1") == pytest.approx(6.702, abs=5e-4)
    # FCF 5-year CAGR 18.16% with a 25% haircut = 13.62%, under the 15% cap
    assert ledger.value("A2") == pytest.approx(0.1816 * 0.75, abs=0.0005)
    assert ledger.value("A3") == pytest.approx((ledger.value("A2") + 0.03) / 2)  # type: ignore[operator]
    assert ledger.items["A2"].source == "rule default"


def test_a2_is_capped_at_15_percent() -> None:
    columns = tsla_columns()
    for c in columns[-6:-1]:  # make FCF grow fast: 5-year CAGR far above 15% / 0.75
        assert c.ocf is not None
        c.ocf *= 3
    ledger = build_ledger(analysis_of(columns), None, None, {}, MODEL)

    assert ledger.value("A2") == 0.15


def test_a2_is_left_empty_when_growth_cannot_be_computed() -> None:
    columns = tsla_columns()
    columns[-7].ocf = -50.0  # 2020, the 5-year base year, has negative FCF
    ledger = build_ledger(analysis_of(columns), None, None, {}, MODEL)

    assert ledger.value("A2") is None
    assert ledger.value("A3") is None  # nothing to fade from
    assert "cannot be computed" in ledger.items["A2"].reason
    assert not ledger.complete()


def test_discount_rate_rules() -> None:
    tsla = analysis_of(tsla_columns())
    assert build_ledger(tsla, 1581.0, None, {}, MODEL).value("A4") == 0.11  # neither rule applies

    stable = tsla_columns()
    for c in stable:
        c.ocf, c.capex = 20.0, 5.0  # positive FCF in every year
    assert build_ledger(analysis_of(stable), 100.0, None, {}, MODEL).value("A4") == 0.09
    assert build_ledger(analysis_of(stable), 40.0, None, {}, MODEL).value("A4") == 0.11  # too small
    assert build_ledger(analysis_of(stable), None, None, {}, MODEL).value("A4") == 0.11  # no price

    risky = tsla_columns()
    for c in risky[-5:-1]:
        c.ocf, c.capex = 1.0, 5.0  # negative FCF in 4 of the last 5 fiscal years
    assert build_ledger(analysis_of(risky), 1581.0, None, {}, MODEL).value("A4") == 0.12


def test_terminal_multiple_follows_the_moat_rating() -> None:
    analysis = analysis_of(tsla_columns())
    values = {
        r: build_ledger(analysis, None, r, {}, MODEL).value("A5")
        for r in ("none", "narrow", "wide")
    }

    assert values == {"none": 12, "narrow": 14, "wide": 19}
    assert build_ledger(analysis, None, None, {}, MODEL).value("A5") == 14  # no moat step yet
    assert "has not run" in build_ledger(analysis, None, None, {}, MODEL).items["A5"].reason


def test_a3_follows_an_overridden_a2_unless_it_is_overridden_too() -> None:
    analysis = analysis_of(tsla_columns())

    followed = build_ledger(analysis, None, None, {"A2": Override(0.10)}, MODEL)
    pinned = build_ledger(analysis, None, None, {"A2": Override(0.10), "A3": Override(0.05)}, MODEL)

    assert followed.value("A3") == pytest.approx(0.065)
    assert pinned.value("A3") == 0.05
    assert pinned.items["A3"].default == pytest.approx(0.065)  # the rule's own value is kept


def test_a6_and_a7_come_from_the_latest_columns() -> None:
    columns = tsla_columns()
    ledger = build_ledger(analysis_of(columns), None, None, {}, MODEL)
    assert ledger.value("A6") == columns[-1].shares  # the TTM column carries the cover-page count

    without_ttm = [c for c in columns if c.label != TTM]
    ledger = build_ledger(analysis_of(without_ttm), None, None, {}, MODEL)
    assert ledger.value("A6") == without_ttm[-1].shares
    assert "balance-sheet" in ledger.items["A6"].reason


# --- the gate on overrides ----------------------------------------------------------------


def test_override_outside_the_range_needs_a_written_reason() -> None:
    analysis = analysis_of(tsla_columns())

    with pytest.raises(AssumptionRejectedError, match="written reason"):
        build_ledger(analysis, None, None, {"A2": Override(0.40)}, MODEL)
    with pytest.raises(AssumptionRejectedError, match="written reason"):
        build_ledger(analysis, None, None, {"A2": Override(0.40, "too short")}, MODEL)

    ledger = build_ledger(
        analysis,
        None,
        None,
        {
            "A2": Override(
                0.40, "Robotaxi and energy succeed: growth far above the cap, on purpose."
            )
        },
        MODEL,
    )
    assert ledger.value("A2") == 0.40
    assert ledger.items["A2"].outside_range is True
    assert ledger.items["A2"].source == "override"


def test_hard_ranges_are_never_crossed_and_unknown_ids_are_refused() -> None:
    analysis = analysis_of(tsla_columns())
    long_reason = "A perfectly good written reason that is long enough."

    with pytest.raises(AssumptionRejectedError, match="never allowed"):
        build_ledger(analysis, None, None, {"A1": Override(-1.0, long_reason)}, MODEL)
    with pytest.raises(AssumptionRejectedError, match="never allowed"):
        build_ledger(analysis, None, None, {"A6": Override(0.0, long_reason)}, MODEL)
    with pytest.raises(AssumptionRejectedError, match="Unknown assumption"):
        build_ledger(analysis, None, None, {"A9": Override(1.0, long_reason)}, MODEL)
    with pytest.raises(AssumptionRejectedError, match="finite"):
        build_ledger(analysis, None, None, {"A2": Override(float("nan"), long_reason)}, MODEL)


def test_an_incomplete_ledger_computes_no_dcf_and_says_so() -> None:
    columns = tsla_columns()
    columns[-7].ocf = -50.0
    valuation = compute_valuation(analysis_of(columns), PRICE, None, {}, None, MODEL)

    assert valuation.base is None and valuation.reverse is None
    assert valuation.margin_of_safety is None


def test_without_a_price_the_dcf_still_runs_but_nothing_is_compared() -> None:
    valuation = compute_valuation(
        analysis_of(tsla_columns()), None, None, TSLA_OVERRIDES, None, MODEL
    )

    assert valuation.base is not None
    assert valuation.margin_of_safety is None and valuation.reverse is None


def test_a_missing_share_count_is_said_so_and_the_bottom_line_does_not_print_n_a() -> None:
    from app.services.report_builder import bottom_line

    columns = tsla_columns()
    for c in columns:
        c.shares = None
    analysis = analysis_of(columns)
    valuation = compute_valuation(analysis, PRICE, None, {}, None, MODEL)

    assert valuation.ledger.value("A6") is None
    assert "No share count is available" in valuation.ledger.items["A6"].reason
    assert "n/a" not in bottom_line("Acme", valuation)
    assert "No share count is available, so there is no value per share" in bottom_line(
        "Acme", valuation
    )
