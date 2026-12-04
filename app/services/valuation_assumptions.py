"""Step 3: the assumption ledger.

Every assumption has an ID (A1-A7), a value, a reason and a source. The defaults come from rules in
config/valuation_model.yaml; a caller can override any of them. An override outside the allowed
range is accepted only with a written reason, and a `hard` range is never crossed: the code
validates every value, so a model-proposed adjustment (a later step) goes through the same gate.
"""

import math
from dataclasses import dataclass, field

from app.core.exceptions import AppError
from app.services.config_models import ValuationModelConfig
from app.services.history_calc import TTM, Column, HistoryAnalysis
from app.services.report_doc import frac_pct, num
from app.services.valuation_dcf import halfway

CASH_FLOW = "cash_flow"
REVENUE_MARGIN = "revenue_margin"
AUTO = "auto"

IDS = ("A1", "A2", "A3", "A4", "A5", "A6", "A7")  # the cash-flow model's ledger
MARGIN_IDS = ("A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8")  # the revenue-margin model's
LABELS = {
    "A1": "FCF_0, cash-flow base",
    "A2": "g1, growth in years 1–5",
    "A3": "g2, growth in years 6–10",
    "A4": "r, discount rate",
    "A5": "M, terminal FCF multiple",
    "A6": "Shares (billions)",
    "A7": "Net cash",
}
MARGIN_LABELS = {
    "A1": "Revenue_0, TTM revenue",
    "A2": "g1, revenue growth in years 1–5",
    "A3": "g2, revenue growth in years 6–10",
    "A4": "r, discount rate",
    "A5": "M, terminal multiple on year-10 FCF",
    "A6": "Year-10 (FCF − SBC) margin",
    "A7": "Net cash (convertible notes counted as debt)",
    "A8": "Shares (billions)",
}


UNITS = {
    "A1": "billions of dollars",
    "A2": "fraction (0.12 means 12%)",
    "A3": "fraction (0.12 means 12%)",
    "A4": "fraction (0.12 means 12%)",
    "A5": "a multiple",
    "A6": "billions of shares",
    "A7": "billions of dollars",
}
MARGIN_UNITS = {
    "A1": "billions of dollars (revenue)",
    "A2": "fraction (0.12 means 12%)",
    "A3": "fraction (0.12 means 12%)",
    "A4": "fraction (0.12 means 12%)",
    "A5": "a multiple of year-10 FCF",
    "A6": "fraction (a margin: 0.15 means 15%)",
    "A7": "billions of dollars",
    "A8": "billions of shares",
}


def units_for(model: str) -> dict[str, str]:
    return MARGIN_UNITS if model == REVENUE_MARGIN else UNITS


def ids_for(model: str) -> tuple[str, ...]:
    return MARGIN_IDS if model == REVENUE_MARGIN else IDS


def labels_for(model: str) -> dict[str, str]:
    return MARGIN_LABELS if model == REVENUE_MARGIN else LABELS


class AssumptionRejectedError(AppError):
    status_code = 422


@dataclass(frozen=True)
class Override:
    value: float
    reason: str | None = None


@dataclass
class Assumption:
    id: str
    label: str
    value: float | None
    reason: str
    source: str  # "rule default" or "override"
    default: float | None  # what the rule alone would give
    outside_range: bool = False  # an override accepted only because it carries a reason


@dataclass
class Ledger:
    items: dict[str, Assumption]
    moat_rating: str
    notes: list[str] = field(default_factory=list)
    model: str = CASH_FLOW
    # revenue-margin model: today's (FCF - SBC) margin, the starting point of the margin's straight
    # line. A fact from the filings, not an assumption (None when SEC has no figure for it).
    margin_start: float | None = None

    def value(self, id: str) -> float | None:
        return self.items[id].value

    def complete(self) -> bool:
        if self.model == REVENUE_MARGIN and self.margin_start is None:
            return False
        return all(a.value is not None for a in self.items.values())


def validate_override(
    id: str, override: Override, config: ValuationModelConfig, model: str = CASH_FLOW
) -> bool:
    """True when the value is inside its range, False when it is accepted outside it with a
    reason. Raises AssumptionRejectedError for anything else."""
    ids = ids_for(model)
    if id not in ids:
        raise AssumptionRejectedError(
            f"Unknown assumption '{id}'; the ledger has {', '.join(ids)}."
        )
    if not math.isfinite(override.value):
        raise AssumptionRejectedError(f"{id} must be a finite number.")
    ranges = config.margin_model.ranges if model == REVENUE_MARGIN else config.ranges
    allowed = ranges.get(id)
    if allowed is None:
        return True
    # A hard bound is exclusive: the model is meaningless AT zero shares or a zero cash-flow base.
    below = allowed.min is not None and (
        override.value <= allowed.min if allowed.hard else override.value < allowed.min
    )
    above = allowed.max is not None and (
        override.value >= allowed.max if allowed.hard else override.value > allowed.max
    )
    if not (below or above):
        return True
    low = "-" if allowed.min is None else allowed.min
    high = "-" if allowed.max is None else allowed.max
    bounds = f"[{low}, {high}]"
    if allowed.hard:
        raise AssumptionRejectedError(
            f"{id} = {override.value:g} is outside {bounds}, which is never allowed."
        )
    reason = (override.reason or "").strip()
    if len(reason) < config.min_justification_chars:
        raise AssumptionRejectedError(
            f"{id} = {override.value:g} is outside {bounds}: give a written reason of at least "
            f"{config.min_justification_chars} characters."
        )
    return False


def build_ledger(
    analysis: HistoryAnalysis,
    market_cap_billion: float | None,
    moat_rating: str | None,
    overrides: dict[str, Override],
    config: ValuationModelConfig,
) -> Ledger:
    """The seven assumptions, from rules plus any validated overrides. A default that the data
    cannot support is left empty (value None) and says why; the caller then has to override it."""
    outside = {id: not validate_override(id, o, config) for id, o in overrides.items()}
    d = config.defaults
    years = [c for c in analysis.columns if c.label != TTM]
    ttm = next((c for c in analysis.columns if c.label == TTM), None)
    rating = moat_rating or d.default_moat

    defaults: dict[str, tuple[float | None, str]] = {}
    defaults["A1"] = _a1(analysis, years, ttm, d.a1_years)

    def final(id: str) -> float | None:
        return overrides[id].value if id in overrides else defaults[id][0]

    defaults["A2"] = _a2(analysis, d.growth_basis_years, d.haircut, d.growth_cap)
    g1 = final("A2")
    defaults["A3"] = (
        (None, "g1 is not set, so there is nothing to fade from.")
        if g1 is None
        else (
            halfway(g1, d.terminal_growth),
            f"Halfway between g1 ({frac_pct(g1, 1)}) and {frac_pct(d.terminal_growth)}. "
            "Growth fades as competition arrives and the target markets fill up, toward a rate "
            "close to economic growth.",
        )
    )
    defaults["A4"] = _a4(analysis, years, market_cap_billion, config)
    multiple = d.terminal_multiple.get(rating)
    note = "" if moat_rating else " (the moat step has not run, so the default rating is used)"
    defaults["A5"] = (
        multiple,
        f"Moat rating '{rating}'{note} gives a terminal FCF multiple of {num(multiple, 0)}."
        if multiple is not None
        else f"No multiple is configured for the rating '{rating}'.",
    )
    shares_source = ttm or (years[-1] if years else None)
    if shares_source is None or not shares_source.shares:
        defaults["A6"] = (
            None,
            "No share count is available (neither a cover page nor a balance sheet).",
        )
    else:
        defaults["A6"] = (
            shares_source.shares,
            "The cover-page share count (the newest count, including shares issued but unvested)."
            if shares_source.label == TTM
            else "The balance-sheet share count of the latest fiscal year (no newer cover page).",
        )
    latest = ttm or (years[-1] if years else None)
    net_cash = None if latest is None else analysis.derived[latest.label].net_cash
    defaults["A7"] = (
        net_cash,
        "Cash and short-term investments minus debt at the latest balance sheet."
        if net_cash is not None
        else "Cash or debt is missing.",
    )

    items: dict[str, Assumption] = {}
    for id in IDS:
        default, reason = defaults[id]
        if id in overrides:
            o = overrides[id]
            items[id] = Assumption(
                id,
                LABELS[id],
                o.value,
                (o.reason or "Set by the caller.").strip(),
                "override",
                default,
                outside_range=outside[id],
            )
        else:
            items[id] = Assumption(id, LABELS[id], default, reason, "rule default", default)
    return Ledger(items, rating)


def _mean(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if len(known) == len(values) and values else None


def _a1(
    analysis: HistoryAnalysis, years: list[Column], ttm: Column | None, n: int
) -> tuple[float | None, str]:
    last = years[-n:]
    oe = [analysis.derived[c.label].owner_earnings for c in last]
    base = _mean(oe)
    if len(last) < n or base is None:
        return None, f"Owner earnings for the last {n} fiscal years are not all available."
    alt_fcf_sbc = _mean([analysis.derived[c.label].fcf_minus_sbc for c in last])
    alt_ttm = analysis.derived[TTM].owner_earnings if ttm else None
    parts = " + ".join(num(v) for v in oe)
    reason = (
        f"Average owner earnings (OCF − D&A − SBC) for {last[0].label}–{last[-1].label}: "
        f"({parts}) / {n}. Capital spending is mostly growth investment, so plain FCF would "
        f"penalize twice. Alternatives: {num(alt_fcf_sbc)} (average FCF − SBC), {num(alt_ttm)} "
        "(TTM owner earnings)."
    )
    if base <= 0:
        return None, reason + " The average is not positive, so no default is proposed."
    return base, reason


def _a2(
    analysis: HistoryAnalysis, basis_years: int, haircut: float, cap: float
) -> tuple[float | None, str]:
    label = f"FCF, {basis_years} years"
    growth = next((g for g in analysis.growth if g.label == label), None)
    if growth is None or growth.value_pct is None:
        return (
            None,
            f"{label} growth cannot be computed ({growth.reason if growth else 'no data'}).",
        )
    cut = growth.value_pct / 100 * (1 - haircut)
    value = min(cut, cap)
    capped = " (capped)" if cut > cap else ""
    return value, (
        f"{label} growth is {num(growth.value_pct, 1)}%; with a {frac_pct(haircut)} haircut "
        f"that is {frac_pct(cut, 1)}{capped}, and growth above {frac_pct(cap)} needs a reason."
    )


def _a4(
    analysis: HistoryAnalysis,
    years: list[Column],
    market_cap: float | None,
    config: ValuationModelConfig,
) -> tuple[float | None, str]:
    rule = config.defaults.discount_rate
    fcf = [analysis.derived[c.label].fcf for c in years]
    recent = fcf[-rule.risky_lookback_years :]
    negative_recent = sum(1 for v in recent if v is not None and v < 0)
    positive_all = len(fcf) >= rule.stable_positive_years and all(
        v is not None and v > 0 for v in fcf[-rule.stable_positive_years :]
    )
    if market_cap is not None and market_cap > rule.large_market_cap_billion and positive_all:
        return rule.stable, (
            f"Large company (market cap {num(market_cap, 0)}B) with positive FCF in each of the "
            f"last {rule.stable_positive_years} years: {frac_pct(rule.stable)}. The rate is what "
            "the money could earn elsewhere (opportunity cost)."
        )
    if negative_recent >= rule.risky_negative_years:
        return rule.risky, (
            f"FCF was negative in {negative_recent} of the last {rule.risky_lookback_years} "
            f"years: {frac_pct(rule.risky)} (opportunity cost plus a premium for risk)."
        )
    missing = "" if market_cap is not None else " (no price, so the size test could not run)"
    return rule.default, (
        f"Neither the stable nor the risky rule applies{missing}: {frac_pct(rule.default)}. "
        "The rate is what the money could earn elsewhere (opportunity cost), plus a premium "
        "for risk."
    )


def choose_model(
    analysis: HistoryAnalysis, config: ValuationModelConfig, requested: str = AUTO
) -> tuple[str, str | None]:
    """Which model values this company, and why it is not the cash-flow one.

    The revenue-margin model is used automatically when the trailing-twelve-month free cash flow
    (OCF - CapEx) is at or below the configured level, or when it was negative in enough of the
    last fiscal years: there is then no positive cash flow to project. `requested` ("cash_flow" or
    "revenue_margin") overrides the rule. Returns (model, the reason it switched, or None)."""
    if requested == CASH_FLOW:
        return CASH_FLOW, None
    if requested == REVENUE_MARGIN:
        return REVENUE_MARGIN, "The revenue-margin model was asked for."
    rule = config.margin_model.switch
    ttm = analysis.derived.get(TTM)
    if ttm is not None and ttm.fcf is not None and ttm.fcf <= rule.ttm_fcf_at_or_below:
        return REVENUE_MARGIN, (
            f"Trailing-twelve-month free cash flow (OCF − CapEx) is {num(ttm.fcf)} billion, at or "
            f"below {num(rule.ttm_fcf_at_or_below, 0)}: there is no positive cash flow to project."
        )
    years = [c for c in analysis.columns if c.label != TTM][-rule.lookback_years :]
    fcf = [analysis.derived[c.label].fcf for c in years]
    negative = sum(1 for v in fcf if v is not None and v < 0)
    if negative >= rule.negative_fcf_years:
        return REVENUE_MARGIN, (
            f"Free cash flow was negative in {negative} of the last {len(years)} fiscal years "
            f"(the rule is {rule.negative_fcf_years} or more): the history is no base to project."
        )
    return CASH_FLOW, None


def build_margin_ledger(
    analysis: HistoryAnalysis,
    overrides: dict[str, Override],
    config: ValuationModelConfig,
    model_reason: str | None,
) -> Ledger:
    """The revenue-margin model's ledger (A1-A8), from rules plus any validated overrides.

    A1 TTM revenue, A2 revenue growth years 1-5 (the revenue CAGR with a haircut), A3 growth years
    6-10 (halfway to the long-run rate), A4 r, A5 the terminal multiple on year-10 FCF, A6 the
    year-10 (FCF - SBC) margin, A7 net cash with convertible notes counted as debt, A8 shares. The
    margin moves in a straight line from today's (FCF - SBC) margin to A6 by year 10. A default the
    data cannot support is left empty (value None) and says why."""
    outside = {
        id: not validate_override(id, o, config, REVENUE_MARGIN) for id, o in overrides.items()
    }
    m = config.margin_model
    years = [c for c in analysis.columns if c.label != TTM]
    ttm = next((c for c in analysis.columns if c.label == TTM), None)
    latest = ttm or (years[-1] if years else None)
    defaults: dict[str, tuple[float | None, str]] = {}

    revenue = latest.revenue if latest else None
    defaults["A1"] = (
        (revenue, f"Revenue of the latest four quarters ({latest.label}).")
        if revenue is not None and revenue > 0 and latest is not None
        else (None, "No positive revenue figure is available.")
    )

    def final(id: str) -> float | None:
        return overrides[id].value if id in overrides else defaults[id][0]

    label = f"Revenue, {m.growth_basis_years} years"
    growth = next((g for g in analysis.growth if g.label == label), None)
    if growth is None or growth.value_pct is None:
        defaults["A2"] = (
            None,
            f"{label} growth cannot be computed ({growth.reason if growth else 'no data'}).",
        )
    else:
        cut = growth.value_pct / 100 * (1 - m.haircut)
        defaults["A2"] = (
            cut,
            f"{label} growth is {num(growth.value_pct, 1)}%; with a {frac_pct(m.haircut)} haircut "
            f"that is {frac_pct(cut, 1)}.",
        )
    g1 = final("A2")
    long_run = config.defaults.terminal_growth
    defaults["A3"] = (
        (None, "g1 is not set, so there is nothing to fade from.")
        if g1 is None
        else (
            halfway(g1, long_run),
            f"Halfway between g1 ({frac_pct(g1, 1)}) and {frac_pct(long_run)}: growth fades as "
            "the market fills up.",
        )
    )
    defaults["A4"] = (
        m.discount_rate,
        f"{frac_pct(m.discount_rate)} for a company with no positive cash flow yet "
        "(opportunity cost plus a premium for risk).",
    )
    defaults["A5"] = (
        m.terminal_multiple,
        f"{num(m.terminal_multiple, 0)} times year-10 FCF, the model's default (not tied to the "
        "moat rating).",
    )
    margin_start = _ttm_margin(analysis, ttm, years)
    defaults["A6"] = (
        m.end_margin,
        f"The (FCF − SBC) margin in year 10, a default of {frac_pct(m.end_margin)}. It moves in "
        + (
            f"a straight line from today's {frac_pct(margin_start, 1)}."
            if margin_start is not None
            else "a straight line from today's margin, which SEC has no figure for."
        ),
    )
    net_cash = None if latest is None else analysis.derived[latest.label].net_cash
    defaults["A7"] = (
        net_cash,
        "Cash and short-term investments minus debt at the latest balance sheet; convertible "
        "notes are counted as debt, not as equity."
        if net_cash is not None
        else "Cash or debt is missing.",
    )
    shares_source = ttm or (years[-1] if years else None)
    defaults["A8"] = (
        (None, "No share count is available (neither a cover page nor a balance sheet).")
        if shares_source is None or not shares_source.shares
        else (
            shares_source.shares,
            "The cover-page share count (the newest count, including shares issued but unvested)."
            if shares_source.label == TTM
            else "The balance-sheet share count of the latest fiscal year (no newer cover page).",
        )
    )

    items: dict[str, Assumption] = {}
    for id in MARGIN_IDS:
        default, reason = defaults[id]
        if id in overrides:
            o = overrides[id]
            items[id] = Assumption(
                id,
                MARGIN_LABELS[id],
                o.value,
                (o.reason or "Set by the caller.").strip(),
                "override",
                default,
                outside_range=outside[id],
            )
        else:
            items[id] = Assumption(id, MARGIN_LABELS[id], default, reason, "rule default", default)
    notes = [model_reason] if model_reason else []
    return Ledger(items, "n/a", notes, REVENUE_MARGIN, margin_start)


def _ttm_margin(analysis: HistoryAnalysis, ttm: Column | None, years: list[Column]) -> float | None:
    """Today's (FCF - SBC) margin: the TTM column's, else the last fiscal year's."""
    column = ttm or (years[-1] if years else None)
    if column is None or not column.revenue:
        return None
    fcf_minus_sbc = analysis.derived[column.label].fcf_minus_sbc
    return None if fcf_minus_sbc is None else fcf_minus_sbc / column.revenue
