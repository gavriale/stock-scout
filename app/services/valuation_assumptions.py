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

IDS = ("A1", "A2", "A3", "A4", "A5", "A6", "A7")
LABELS = {
    "A1": "FCF_0, cash-flow base",
    "A2": "g1, growth in years 1–5",
    "A3": "g2, growth in years 6–10",
    "A4": "r, discount rate",
    "A5": "M, terminal FCF multiple",
    "A6": "Shares (billions)",
    "A7": "Net cash",
}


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

    def value(self, id: str) -> float | None:
        return self.items[id].value

    def complete(self) -> bool:
        return all(a.value is not None for a in self.items.values())


def validate_override(id: str, override: Override, config: ValuationModelConfig) -> bool:
    """True when the value is inside its range, False when it is accepted outside it with a
    reason. Raises AssumptionRejectedError for anything else."""
    if id not in IDS:
        raise AssumptionRejectedError(
            f"Unknown assumption '{id}'; the ledger has {', '.join(IDS)}."
        )
    if not math.isfinite(override.value):
        raise AssumptionRejectedError(f"{id} must be a finite number.")
    allowed = config.ranges.get(id)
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
