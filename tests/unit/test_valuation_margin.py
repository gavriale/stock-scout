"""The revenue-margin model: the golden numbers of the reference Planet Labs report, the rule that
switches to it, its ledger, scenarios, grids, reverse DCF and the report text it produces."""

from datetime import date
from typing import Any

import pytest
from tests.unit.test_history_facts import payload, row

from app.services.config_loader import (
    load_valuation_history_config,
    load_valuation_model_config,
)
from app.services.history_service import prepare_history
from app.services.valuation_assumptions import (
    AssumptionRejectedError,
    Override,
    choose_model,
)
from app.services.valuation_dcf import DcfInputs, reverse_dcf, run_dcf
from app.services.valuation_inversion import (
    build_scenarios,
    invert,
    resolve_probabilities,
    step7,
)
from app.services.valuation_model import compute_valuation
from app.services.valuation_steps import step3, step4, step6
from app.services.valuation_summary import step11

HISTORY = load_valuation_history_config()
MODEL = load_valuation_model_config()

# --- the golden numbers -------------------------------------------------------------------------
# The reference Planet Labs report: A1 378.3M of revenue, A2 25%, A3 14%, A4 12%, A5 15, A6 15% from
# a starting margin of -10.3%, net cash 366.8M. Its share count is not stated; 359.594M, Planet's
# diluted weighted-average count in SEC's data, reproduces its base value, so it is used here.
SHARES = 0.359594052
GOLDEN = DcfInputs(0.3783, 0.25, 0.14, 0.12, 15, SHARES, 0.3668, -0.103, 0.15)
# A price at which both reverse-DCF figures of the reference hold within rounding (growth 28.2%,
# margin 28.3%); the reference's own price is not stated.
GOLDEN_PRICE = 11.64


def test_golden_base_value_per_share() -> None:
    assert run_dcf(GOLDEN).value_per_share == pytest.approx(6.30, abs=0.005)


def test_golden_the_margin_moves_in_a_straight_line_to_a6_in_year_10() -> None:
    years = run_dcf(GOLDEN).years

    assert years[0].margin == pytest.approx(-0.103 + (0.15 + 0.103) / 10)
    assert years[-1].margin == pytest.approx(0.15)  # A6 is reached in year 10, not before
    steps = [b.margin - a.margin for a, b in zip(years, years[1:], strict=False)]
    assert max(steps) - min(steps) < 1e-12  # equal steps: a straight line
    assert years[-1].fcf == pytest.approx(years[-1].revenue * 0.15)  # FCF_t = revenue_t x margin_t


def test_golden_reverse_dcf_growth_and_margin() -> None:
    rd = reverse_dcf(GOLDEN, GOLDEN_PRICE, -0.5, 2.0, 200, 0.03, (-0.5, 1.0))

    assert rd.implied_growth is not None and rd.required_margin is not None
    assert rd.implied_growth * 100 == pytest.approx(28.2, abs=0.1)  # growth at the A6 margin
    assert rd.required_margin * 100 == pytest.approx(28.3, abs=0.1)  # margin at the base growth
    assert rd.check_value == pytest.approx(GOLDEN_PRICE, abs=0.01)
    assert rd.implied_revenue_year10 == pytest.approx(0.3783 * (1 + rd.implied_growth) ** 10)


def test_default_scenarios_move_growth_by_ten_points_and_set_the_margin() -> None:
    rule = MODEL.margin_model.scenarios
    assert (rule["bear"].growth_shift_pp, rule["bear"].end_margin) == (-10, 0.05)
    assert (rule["bull"].growth_shift_pp, rule["bull"].end_margin) == (10, 0.25)


def test_golden_scenarios_from_the_stated_defaults() -> None:
    """The defaults the spec states (growth -10 / +10 points, margin 5% / 25%) give bear 1.40 and
    bull 21.29. The reference report prints 1.20 and 21.41: its own bear and bull inputs are not
    given, and these defaults do not reproduce them (bull is 0.6% away, bear is not close)."""
    from dataclasses import replace

    bear = run_dcf(replace(GOLDEN, g1=0.15, g2=0.04, margin_end=0.05)).value_per_share
    bull = run_dcf(replace(GOLDEN, g1=0.35, g2=0.24, margin_end=0.25)).value_per_share

    assert bear == pytest.approx(1.40, abs=0.01)
    assert bull == pytest.approx(21.29, abs=0.01)
    # the reference's bear (1.20) is reached with growth 10% then 0% and a 5% margin
    reference_bear = run_dcf(replace(GOLDEN, g1=0.10, g2=0.0, margin_end=0.05)).value_per_share
    assert reference_bear == pytest.approx(1.20, abs=0.005)


# --- a loss-making company -----------------------------------------------------------------------

TEN_Q = {"form": "10-Q", "filed": "2026-11-01", "accn": "A-26-9"}


def _year(y: int, value: float) -> dict[str, Any]:
    return row(f"{y}-12-31", value, f"{y}-01-01")


def loss_maker(ytd_ocf: float = 0.01) -> dict[str, Any]:
    """Six fiscal years of a growing company that burns cash, plus a 10-Q (so there is a TTM).
    Values are in billions. FCF (OCF - CapEx) was negative in 4 of the last 5 years."""
    revenue = {2020: 0.10, 2021: 0.15, 2022: 0.22, 2023: 0.30, 2024: 0.40, 2025: 0.52}
    ocf = {2020: -0.06, 2021: -0.07, 2022: -0.08, 2023: -0.05, 2024: -0.02, 2025: 0.02}
    return payload(
        us_gaap__RevenueFromContractWithCustomerExcludingAssessedTax=[
            *[_year(y, v) for y, v in revenue.items()],
            row("2026-09-30", 0.50, "2026-01-01", **TEN_Q),
            row("2025-09-30", 0.36, "2025-01-01", **TEN_Q),
        ],
        us_gaap__NetCashProvidedByUsedInOperatingActivities=[
            *[_year(y, v) for y, v in ocf.items()],
            row("2026-09-30", ytd_ocf, "2026-01-01", **TEN_Q),
            row("2025-09-30", 0.0, "2025-01-01", **TEN_Q),
        ],
        us_gaap__PaymentsToAcquirePropertyPlantAndEquipment=[
            *[_year(y, 0.02) for y in revenue],
            row("2026-09-30", 0.015, "2026-01-01", **TEN_Q),
            row("2025-09-30", 0.014, "2025-01-01", **TEN_Q),
        ],
        us_gaap__ShareBasedCompensation=[
            *[_year(y, 0.03) for y in revenue],
            row("2026-09-30", 0.025, "2026-01-01", **TEN_Q),
            row("2025-09-30", 0.022, "2025-01-01", **TEN_Q),
        ],
        us_gaap__CashAndCashEquivalentsAtCarryingValue=[
            row("2025-12-31", 0.40),
            row("2026-09-30", 0.45, **TEN_Q),
        ],
        us_gaap__LongTermDebtNoncurrent=[row("2025-12-31", 0.30), row("2026-09-30", 0.30, **TEN_Q)],
        dei__EntityCommonStockSharesOutstanding=[row("2026-10-15", 0.3, unit_scale=10**9, **TEN_Q)],
    )


def analysis_of(data: dict[str, Any]) -> Any:
    return prepare_history(data, HISTORY).analysis


def test_the_model_switches_when_free_cash_flow_was_negative_in_three_of_five_years() -> None:
    analysis = analysis_of(loss_maker(ytd_ocf=0.03))  # TTM FCF is positive: only the history rule

    model, reason = choose_model(analysis, MODEL)

    assert model == "revenue_margin"
    assert reason is not None and "negative in 4 of the last 5" in reason


def test_the_model_switches_when_ttm_free_cash_flow_is_not_positive() -> None:
    analysis = analysis_of(loss_maker(ytd_ocf=-0.05))

    model, reason = choose_model(analysis, MODEL)

    assert model == "revenue_margin"
    assert reason is not None and "Trailing-twelve-month free cash flow" in reason


def test_a_company_with_positive_cash_flow_keeps_the_cash_flow_model() -> None:
    from tests.unit.test_history_facts import base_payload

    model, reason = choose_model(analysis_of(base_payload()), MODEL)

    assert (model, reason) == ("cash_flow", None)


def test_the_caller_can_force_either_model() -> None:
    analysis = analysis_of(loss_maker())

    assert choose_model(analysis, MODEL, "cash_flow") == ("cash_flow", None)
    assert choose_model(analysis, MODEL, "revenue_margin")[0] == "revenue_margin"


def value(overrides: dict[str, Override] | None = None, price: float | None = 10.0) -> Any:
    analysis = analysis_of(loss_maker())
    return analysis, compute_valuation(
        analysis, price, date(2026, 12, 4), overrides or {}, None, MODEL
    )


def test_the_ledger_defaults_follow_the_rules() -> None:
    _, v = value()

    assert v.model == "revenue_margin" and v.ledger.model == "revenue_margin"
    item = v.ledger.items
    assert item["A1"].value == pytest.approx(0.66)  # TTM revenue: 0.52 + 0.50 - 0.36
    cagr = (0.52 / 0.10) ** (1 / 5) - 1
    assert item["A2"].value == pytest.approx(cagr * 0.75)  # the 5-year CAGR, 25% haircut
    assert item["A3"].value == pytest.approx((item["A2"].value + 0.03) / 2)
    assert (item["A4"].value, item["A5"].value, item["A6"].value) == (0.12, 15, 0.15)
    assert item["A7"].value == pytest.approx(0.15)  # cash 0.45 - debt 0.30
    assert item["A8"].value == pytest.approx(0.3)  # shares
    # the margin starts from today's TTM (FCF - SBC) margin: (0.009 - 0.033) / 0.66
    assert v.ledger.margin_start == pytest.approx(-0.024 / 0.66, abs=1e-6)
    assert v.base is not None and v.base_inputs is not None
    assert v.base_inputs.margin_end == 0.15 and v.base_inputs.a1 == pytest.approx(0.66)


def test_value_price_and_margin_of_safety_are_always_given_even_when_negative() -> None:
    _, v = value(price=1000.0)  # far above any value

    assert v.base is not None and v.margin_of_safety is not None
    assert v.margin_of_safety == pytest.approx(
        (v.base.value_per_share - 1000.0) / v.base.value_per_share
    )
    assert v.margin_of_safety < 0 and v.price == 1000.0


def test_overrides_use_the_models_ranges_and_ids() -> None:
    reason = "Management guides to a 30% margin at scale, a view the history does not yet show."
    _, ok = value({"A6": Override(0.30, reason)})
    assert ok.ledger.items["A6"].outside_range is False  # 30% is inside [-20%, 50%]

    with pytest.raises(AssumptionRejectedError, match="written reason"):
        value({"A6": Override(0.60)})  # outside the range, no reason
    _, accepted = value({"A6": Override(0.60, reason)})
    assert accepted.ledger.items["A6"].outside_range is True
    with pytest.raises(AssumptionRejectedError, match="never allowed"):
        value({"A8": Override(0.0)})  # zero shares: a hard bound


def test_the_scenarios_move_a2_a3_and_a6_and_nothing_else() -> None:
    analysis, v = value()
    probabilities, _ = resolve_probabilities(None, MODEL)

    scenarios = build_scenarios(analysis, v, {}, probabilities, MODEL)

    assert scenarios is not None
    base, bear, bull = (scenarios[k].inputs for k in ("base", "bear", "bull"))
    assert bear.g1 == pytest.approx(base.g1 - 0.10) and bear.g2 == pytest.approx(base.g2 - 0.10)
    assert bull.g1 == pytest.approx(base.g1 + 0.10) and bull.g2 == pytest.approx(base.g2 + 0.10)
    assert (bear.margin_end, bull.margin_end) == (0.05, 0.25)
    for s in (bear, bull):  # everything else is shared with the base
        assert (s.a1, s.r, s.multiple, s.shares, s.net_cash, s.margin_start) == (
            base.a1, base.r, base.multiple, base.shares, base.net_cash, base.margin_start,
        )  # fmt: skip
    values = [scenarios[k].result.value_per_share for k in ("bear", "base", "bull")]
    assert values == sorted(values)


def test_a_scenario_override_goes_through_the_same_gate_and_only_for_a2_a3_a6() -> None:
    analysis, v = value()
    probabilities, _ = resolve_probabilities(None, MODEL)

    scenarios = build_scenarios(
        analysis, v, {"bear": {"A6": Override(0.02, "Competition caps the margin at 2%.")}},
        probabilities, MODEL,
    )  # fmt: skip
    assert scenarios is not None and scenarios["bear"].inputs.margin_end == 0.02
    with pytest.raises(AssumptionRejectedError, match="A2, A3, A6"):
        build_scenarios(analysis, v, {"bear": {"A5": Override(12)}}, probabilities, MODEL)


def test_the_two_sensitivity_grids_are_a6_by_a2_and_a5_by_r() -> None:
    _, v = value()

    g = v.margin_grids
    assert v.grids is None and g is not None
    assert len(g.margin_values) == len(g.g1_values) == 3 and len(g.margin_by_g1[0]) == 3
    assert g.multiples[1] == 15 and len(g.multiple_by_r) == 3 == len(g.multiple_by_r[0])
    # the middle cell of the first grid is the base value; the grids' value rises with the margin
    assert g.margin_by_g1[1][1] == pytest.approx(v.base.value_per_share)  # type: ignore[union-attr]
    assert g.margin_by_g1[0][1] < g.margin_by_g1[1][1] < g.margin_by_g1[2][1]
    assert g.multiple_by_r[1][1] == pytest.approx(v.base.value_per_share)  # type: ignore[union-attr]


def test_the_report_steps_say_why_the_model_switched_and_show_the_revenue_margin_maths() -> None:
    analysis, v = value()
    probabilities, defaults = resolve_probabilities(None, MODEL)
    scenarios = build_scenarios(analysis, v, {}, probabilities, MODEL)
    assert scenarios is not None and v.price is not None
    inversion = invert(scenarios, v.price, defaults, MODEL)

    s3 = step3(v, MODEL).blocks[0]
    s4 = step4(v, MODEL).blocks[0]
    s6 = step6(v, analysis, MODEL).blocks[0]
    s7 = step7(inversion, v, [], [], MODEL).blocks[0]

    assert any("revenue-margin model" in b and "negative" in b for b in s3.bullets)  # the why
    assert [r[0] for r in s3.tables[0].rows] == [f"A{i}" for i in range(1, 9)]
    assert "FCF_t = Revenue_t × margin_t" in (s4.formula or "")
    assert [r[0] for r in s4.tables[0].rows][:3] == ["Revenue", "Margin (FCF − SBC)", "FCF"]
    assert s4.tables[1].title and "A6 × A2" in s4.tables[1].title
    assert s4.tables[2].title and "A5 × r" in s4.tables[2].title
    assert "revenue growth" in (s6.headline or "") and "margin" in (s6.headline or "")
    assert s6.results["required_margin_pct"] is not None
    rows7 = [r[0] for r in s7.tables[1].rows]
    assert "A6 (year-10 margin)" in rows7
    assert "margin reaches 5%" in s7.tables[1].rows[rows7.index("The story")][1]


def test_step_11_ranks_the_revenue_margin_assumptions() -> None:
    analysis, v = value()
    probabilities, defaults = resolve_probabilities(None, MODEL)
    scenarios = build_scenarios(analysis, v, {}, probabilities, MODEL)
    assert scenarios is not None and v.price is not None
    from app.services.valuation_moat import assess_moat

    moat = assess_moat(analysis, {}, MODEL, HISTORY)
    inversion = invert(scenarios, v.price, defaults, MODEL)

    block = step11(v, inversion, analysis, moat, HISTORY, MODEL).blocks[0]

    ranked = [name for name, _ in block.results["assumptions_by_effect"]]
    assert set(ranked) == {"A2, g1", "A6, year-10 margin", "A5, M", "A4, r"}
    questions = " ".join(block.bullets)
    assert "year-10 margin A6" in questions and "(A8)" in questions
