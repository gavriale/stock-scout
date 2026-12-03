"""The discounted-cash-flow arithmetic of Steps 4-6: the DCF itself, the sensitivity grids, and
the reverse DCF. Pure functions over floats in billions; ported from the TSLA model script
(TSLA-2026-11-29-model.py) and checked against its numbers in the golden tests.
"""

from collections.abc import Callable
from dataclasses import dataclass

TERMINAL_FLOOR_NOTE = "g2 halfway between g1 and the long-run rate"


@dataclass(frozen=True)
class DcfInputs:
    a1: float  # FCF_0, the cash-flow base
    g1: float  # growth in years 1-5
    g2: float  # growth in years 6-10
    r: float  # discount rate
    multiple: float  # terminal FCF multiple M
    shares: float  # billions
    net_cash: float  # billions of dollars


@dataclass
class DcfYear:
    t: int
    fcf: float
    discount_factor: float
    pv: float


@dataclass
class DcfResult:
    inputs: DcfInputs
    years: list[DcfYear]
    sum_pv: float
    terminal_value: float
    pv_terminal: float
    equity_value: float
    value_per_share: float
    terminal_share: float  # PV of the terminal value as a share of the operating value


def halfway(g1: float, long_run: float) -> float:
    """g2: growth fades halfway from g1 toward the long-run rate."""
    return (g1 + long_run) / 2


def run_dcf(inputs: DcfInputs, years: int = 10, fade_after: int = 5) -> DcfResult:
    fcf = inputs.a1
    rows: list[DcfYear] = []
    for t in range(1, years + 1):
        fcf *= 1 + (inputs.g1 if t <= fade_after else inputs.g2)
        factor = 1 / (1 + inputs.r) ** t
        rows.append(DcfYear(t, fcf, factor, fcf * factor))
    sum_pv = sum(y.pv for y in rows)
    terminal = rows[-1].fcf * inputs.multiple
    pv_terminal = terminal / (1 + inputs.r) ** years
    equity = sum_pv + pv_terminal + inputs.net_cash
    return DcfResult(
        inputs=inputs,
        years=rows,
        sum_pv=sum_pv,
        terminal_value=terminal,
        pv_terminal=pv_terminal,
        equity_value=equity,
        value_per_share=equity / inputs.shares,
        terminal_share=pv_terminal / (sum_pv + pv_terminal) if sum_pv + pv_terminal else 0.0,
    )


def value_per_share(inputs: DcfInputs) -> float:
    return run_dcf(inputs).value_per_share


def present_value_of_100(r: float, years: int = 10) -> float:
    """The time-value line: what $100 received in `years` years is worth today."""
    return 100 / (1 + r) ** years


def solve_increasing(
    fn: Callable[[float], float], lo: float, hi: float, target: float, iterations: int
) -> float | None:
    """The x in [lo, hi] where the increasing function fn(x) equals target, by bisection: test the
    midpoint, keep the half that still contains the target, repeat. None when the target is not
    inside [fn(lo), fn(hi)] (no such x exists in the range)."""
    if not fn(lo) <= target <= fn(hi):
        return None
    for _ in range(iterations):
        mid = (lo + hi) / 2
        if fn(mid) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


@dataclass
class ReverseDcf:
    implied_growth: float | None  # the constant 10-year growth the price needs
    check_value: float | None  # the DCF at that growth: should equal the price
    implied_fcf_year10: float | None
    required_a1: float | None  # the base FCF the price needs at the BASE growth rates
    reason: str | None = None


def reverse_dcf(
    base: DcfInputs, price: float, lower: float, upper: float, iterations: int, long_run: float
) -> ReverseDcf:
    def at_growth(g: float) -> float:
        return value_per_share(
            DcfInputs(base.a1, g, g, base.r, base.multiple, base.shares, base.net_cash)
        )

    growth = solve_increasing(at_growth, lower, upper, price, iterations)
    if growth is None:
        return ReverseDcf(
            None, None, None, None, "the price is outside what any growth in the range gives"
        )
    required = solve_increasing(
        lambda a1: value_per_share(
            DcfInputs(a1, base.g1, base.g2, base.r, base.multiple, base.shares, base.net_cash)
        ),
        0.0,
        max(base.a1 * 1000, 1000.0),
        price,
        iterations,
    )
    return ReverseDcf(
        implied_growth=growth,
        check_value=at_growth(growth),
        implied_fcf_year10=base.a1 * (1 + growth) ** 10,
        required_a1=required,
    )


def sensitivity_g1_r(
    base: DcfInputs, g1_values: list[float], r_values: list[float], long_run: float
) -> list[list[float]]:
    """Rows are g1 (with g2 halfway to the long-run rate), columns are r."""
    return [
        [
            value_per_share(
                DcfInputs(
                    base.a1, g1, halfway(g1, long_run), r, base.multiple, base.shares, base.net_cash
                )
            )
            for r in r_values
        ]
        for g1 in g1_values
    ]


def sensitivity_a1_m(
    base: DcfInputs, a1_values: list[float], multiples: list[float]
) -> list[list[float]]:
    """Rows are A1, columns are the terminal multiple."""
    return [
        [
            value_per_share(DcfInputs(a1, base.g1, base.g2, base.r, m, base.shares, base.net_cash))
            for m in multiples
        ]
        for a1 in a1_values
    ]
