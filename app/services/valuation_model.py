"""The numbers of Steps 3-6 for one company: the ledger, the base DCF, the margin of safety, the
reverse DCF and the sensitivity grids. Later steps (inversion, summary) build on this object."""

from dataclasses import dataclass
from datetime import date

from app.services.config_models import ValuationModelConfig
from app.services.history_calc import TTM, HistoryAnalysis
from app.services.valuation_assumptions import Ledger, Override, build_ledger
from app.services.valuation_dcf import (
    DcfInputs,
    DcfResult,
    ReverseDcf,
    reverse_dcf,
    run_dcf,
    sensitivity_a1_m,
    sensitivity_g1_r,
)


@dataclass
class Grids:
    g1_values: list[float]
    r_values: list[float]
    g1_by_r: list[list[float]]
    a1_values: list[float]
    a1_labels: list[str]
    multiples: list[float]
    a1_by_multiple: list[list[float]]


@dataclass
class Valuation:
    ledger: Ledger
    price: float | None
    price_as_of: date | None
    market_cap: float | None  # billions
    base_inputs: DcfInputs | None
    base: DcfResult | None
    grids: Grids | None
    margin_of_safety: float | None  # fraction
    reverse: ReverseDcf | None
    option_value: float | None  # market cap minus the base equity value, billions
    option_per_share: float | None


def a1_alternatives(analysis: HistoryAnalysis, years: int) -> list[tuple[str, float | None]]:
    """The three cash-flow bases the report weighs: average FCF - SBC (the stricter), average
    owner earnings (the base), and TTM owner earnings (the most recent)."""
    fy = [c for c in analysis.columns if c.label != TTM][-years:]

    def mean(values: list[float | None]) -> float | None:
        return sum(values) / len(values) if values and None not in values else None  # type: ignore[arg-type]

    ttm = analysis.derived.get(TTM)
    return [
        ("average FCF − SBC", mean([analysis.derived[c.label].fcf_minus_sbc for c in fy])),
        ("average owner earnings", mean([analysis.derived[c.label].owner_earnings for c in fy])),
        ("TTM owner earnings", ttm.owner_earnings if ttm else None),
    ]


def compute_valuation(
    analysis: HistoryAnalysis,
    price: float | None,
    price_as_of: date | None,
    overrides: dict[str, Override],
    moat_rating: str | None,
    config: ValuationModelConfig,
) -> Valuation:
    latest = next((c for c in analysis.columns if c.label == TTM), None) or (
        analysis.columns[-1] if analysis.columns else None
    )
    shares_for_cap = latest.shares if latest else None
    market_cap = price * shares_for_cap if price is not None and shares_for_cap else None
    ledger = build_ledger(analysis, market_cap, moat_rating, overrides, config)

    if not ledger.complete():
        return Valuation(
            ledger, price, price_as_of, market_cap, None, None, None, None, None, None, None
        )

    v = ledger.value
    inputs = DcfInputs(
        a1=v("A1") or 0.0,
        g1=v("A2") or 0.0,
        g2=v("A3") or 0.0,
        r=v("A4") or 0.0,
        multiple=v("A5") or 0.0,
        shares=v("A6") or 0.0,
        net_cash=v("A7") or 0.0,
    )
    base = run_dcf(inputs, config.projection_years)
    long_run = config.defaults.terminal_growth
    sens = config.sensitivity
    g1_values = [inputs.g1 + pp / 100 for pp in sens.g1_offsets_pp]
    r_values = [inputs.r + pp / 100 for pp in sens.r_offsets_pp]
    alternatives = a1_alternatives(analysis, config.defaults.a1_years)
    a1_pairs = [(label, a1) for label, a1 in alternatives if a1 is not None]
    # the middle row is the ledger's A1, whatever rule or override produced it
    a1_pairs = (
        [a1_pairs[0], ("the ledger's A1", inputs.a1), a1_pairs[-1]]
        if len(a1_pairs) >= 2
        else [("the ledger's A1", inputs.a1)]
    )
    low, high = sens.multiple_extremes
    multiples = [low, inputs.multiple, high]
    grids = Grids(
        g1_values=g1_values,
        r_values=r_values,
        g1_by_r=sensitivity_g1_r(inputs, g1_values, r_values, long_run),
        a1_values=[a1 for _, a1 in a1_pairs],
        a1_labels=[label for label, _ in a1_pairs],
        multiples=multiples,
        a1_by_multiple=sensitivity_a1_m(inputs, [a1 for _, a1 in a1_pairs], multiples),
    )
    mos = (
        None
        if price is None or base.value_per_share <= 0
        else (base.value_per_share - price) / base.value_per_share
    )
    reverse = None
    option = option_per_share = None
    if price is not None:
        rd = config.reverse_dcf
        reverse = reverse_dcf(inputs, price, rd.lower, rd.upper, rd.iterations, long_run)
        if market_cap is not None:
            option = market_cap - base.equity_value
            option_per_share = price - base.value_per_share
    return Valuation(
        ledger,
        price,
        price_as_of,
        market_cap,
        inputs,
        base,
        grids,
        mos,
        reverse,
        option,
        option_per_share,
    )
