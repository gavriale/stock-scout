"""The discounted-cash-flow arithmetic of Steps 4-6: the DCF itself, the sensitivity grids, and
the reverse DCF. Pure functions over floats in billions; ported from the TSLA model script
(TSLA-2026-11-29-model.py) and checked against its numbers in the golden tests.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace

TERMINAL_FLOOR_NOTE = "g2 halfway between g1 and the long-run rate"


@dataclass(frozen=True)
class DcfInputs:
    """The inputs of one DCF. Two models share this type:

    - cash-flow model (`margin_end` is None): `a1` is FCF_0 and the cash flow itself grows at g1,
      then g2;
    - revenue-margin model (`margin_end` is set): `a1` is revenue_0, revenue grows at g1, then g2,
      and FCF_t = revenue_t x margin_t, where the margin moves in a straight line from
      `margin_start` (today's FCF - SBC margin) to `margin_end` (A6) in year 10.
    Everything after the projection (PV, terminal value, net cash, per share) is identical.
    """

    a1: float  # FCF_0 (cash-flow model) or revenue_0 (revenue-margin model)
    g1: float  # growth in years 1-5
    g2: float  # growth in years 6-10
    r: float  # discount rate
    multiple: float  # terminal FCF multiple M, applied to the year-10 FCF
    shares: float  # billions
    net_cash: float  # billions of dollars
    margin_start: float | None = None  # revenue-margin model: today's (FCF - SBC) margin
    margin_end: float | None = None  # revenue-margin model: the year-10 margin (A6)

    @property
    def is_margin_model(self) -> bool:
        return self.margin_end is not None

    def margin_at(self, t: int, years: int = 10) -> float:
        """The margin in year t: a straight line from margin_start (t = 0) to margin_end."""
        assert self.margin_start is not None and self.margin_end is not None
        return self.margin_start + (self.margin_end - self.margin_start) * t / years


@dataclass
class DcfYear:
    t: int
    fcf: float
    discount_factor: float
    pv: float
    revenue: float | None = None  # revenue-margin model only
    margin: float | None = None  # revenue-margin model only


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
    level = inputs.a1  # FCF_0, or revenue_0 in the revenue-margin model
    rows: list[DcfYear] = []
    for t in range(1, years + 1):
        level *= 1 + (inputs.g1 if t <= fade_after else inputs.g2)
        factor = 1 / (1 + inputs.r) ** t
        if inputs.is_margin_model:
            margin = inputs.margin_at(t, years)
            fcf = level * margin
            rows.append(DcfYear(t, fcf, factor, fcf * factor, revenue=level, margin=margin))
        else:
            rows.append(DcfYear(t, level, factor, level * factor))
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
    # revenue-margin model: the year-10 margin (A6) the price needs at the BASE growth rates, and
    # the year-10 revenue the implied growth leads to
    required_margin: float | None = None
    implied_revenue_year10: float | None = None


def reverse_dcf(
    base: DcfInputs,
    price: float,
    lower: float,
    upper: float,
    iterations: int,
    long_run: float,
    margin_bounds: tuple[float, float] = (-0.5, 1.0),
) -> ReverseDcf:
    """What the price assumes. Cash-flow model: the constant 10-year growth, and the FCF_0 the
    price needs at the base growth rates. Revenue-margin model: the constant 10-year revenue growth
    at the base A6 margin, and the A6 margin the price needs at the base growth rates."""

    def at_growth(g: float) -> float:
        return value_per_share(replace(base, g1=g, g2=g))

    growth = solve_increasing(at_growth, lower, upper, price, iterations)
    if growth is None:
        return ReverseDcf(
            None, None, None, None, "the price is outside what any growth in the range gives"
        )
    if base.is_margin_model:
        assert base.margin_end is not None
        revenue_10 = base.a1 * (1 + growth) ** 10
        required_margin = solve_increasing(
            lambda m: value_per_share(replace(base, margin_end=m)),
            margin_bounds[0],
            margin_bounds[1],
            price,
            iterations,
        )
        return ReverseDcf(
            implied_growth=growth,
            check_value=at_growth(growth),
            implied_fcf_year10=revenue_10 * base.margin_end,
            required_a1=None,
            required_margin=required_margin,
            implied_revenue_year10=revenue_10,
        )
    required = solve_increasing(
        lambda a1: value_per_share(replace(base, a1=a1)),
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
        [value_per_share(replace(base, g1=g1, g2=halfway(g1, long_run), r=r)) for r in r_values]
        for g1 in g1_values
    ]


def sensitivity_a1_m(
    base: DcfInputs, a1_values: list[float], multiples: list[float]
) -> list[list[float]]:
    """Rows are A1, columns are the terminal multiple."""
    return [
        [value_per_share(replace(base, a1=a1, multiple=m)) for m in multiples] for a1 in a1_values
    ]


def sensitivity_margin_g1(
    base: DcfInputs, margin_values: list[float], g1_values: list[float], long_run: float
) -> list[list[float]]:
    """Revenue-margin model. Rows are A6 (the year-10 margin), columns are A2 (g1, with g2 halfway
    to the long-run rate, as in the cash-flow grid)."""
    return [
        [
            value_per_share(replace(base, margin_end=m, g1=g1, g2=halfway(g1, long_run)))
            for g1 in g1_values
        ]
        for m in margin_values
    ]


def sensitivity_multiple_r(
    base: DcfInputs, multiples: list[float], r_values: list[float]
) -> list[list[float]]:
    """Revenue-margin model. Rows are A5 (the terminal multiple), columns are r."""
    return [[value_per_share(replace(base, multiple=m, r=r)) for r in r_values] for m in multiples]
