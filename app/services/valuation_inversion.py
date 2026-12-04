"""Step 7: Munger's inversion. Three scenarios (bear, base, bull), each a DCF with its own values;
the expected value, the maximum buy price, the downside and upside, and the four decision rules.

The risk table is research (the company's risk factors, calls, news): it comes from the caller or
from the later language-model step, never from this code. Scenario defaults are rules in
config/valuation_model.yaml; an override goes through the same gate as the ledger (a value outside
its usual range needs a written reason).
"""

from dataclasses import dataclass, field, replace

from app.services.config_models import ValuationModelConfig
from app.services.history_calc import HistoryAnalysis
from app.services.report_doc import Step, Table, frac_pct, num, pct, usd
from app.services.valuation_assumptions import (
    CASH_FLOW,
    REVENUE_MARGIN,
    AssumptionRejectedError,
    Override,
    validate_override,
)
from app.services.valuation_dcf import DcfInputs, DcfResult, halfway, run_dcf, solve_increasing
from app.services.valuation_model import Valuation, a1_alternatives
from app.services.valuation_steps import make_block, tv_share_text

SCENARIO_IDS = ("A1", "A2", "A3", "A5")
MARGIN_SCENARIO_IDS = ("A2", "A3", "A6")  # the revenue-margin model's scenarios move these
STORIES = {
    "bear": "The cash flow is cut to the stricter base and growth stalls.",
    "base": "History continues: the ledger's assumptions.",
    "bull": "Growth at the cap with the multiple of a wide moat, unless overridden.",
}


@dataclass
class Scenario:
    name: str
    inputs: DcfInputs
    result: DcfResult
    probability: float
    outside_range: list[str] = field(default_factory=list)


@dataclass
class Inversion:
    scenarios: dict[str, Scenario]
    expected_value: float
    max_buy: float
    downside: float | None  # fraction of the price lost in the bear case
    upside: float  # fraction of the price gained in the bull case
    ratio: float | None
    rules: list[tuple[str, str, bool]]  # (rule, the check with numbers, passed)
    probabilities_are_defaults: bool


def resolve_probabilities(
    given: dict[str, float] | None, config: ValuationModelConfig
) -> tuple[dict[str, float], bool]:
    if given is None:
        return dict(config.probabilities), True
    if set(given) != {"bear", "base", "bull"}:
        raise AssumptionRejectedError("probabilities need exactly the keys bear, base and bull.")
    if any(not 0 <= p <= 1 for p in given.values()) or abs(sum(given.values()) - 1) > 1e-6:
        raise AssumptionRejectedError("probabilities must each be between 0 and 1 and sum to 1.")
    return dict(given), given == config.probabilities


def build_scenarios(
    analysis: HistoryAnalysis,
    valuation: Valuation,
    overrides: dict[str, dict[str, Override]],
    probabilities: dict[str, float],
    config: ValuationModelConfig,
) -> dict[str, Scenario] | None:
    """The three scenarios, or None when the base DCF could not be computed."""
    base_inputs = valuation.base_inputs
    if base_inputs is None or valuation.base is None:
        return None
    unknown = set(overrides) - {"bear", "bull"}
    if unknown:
        raise AssumptionRejectedError(
            f"Scenario overrides exist for bear and bull, not {sorted(unknown)}."
        )
    if base_inputs.is_margin_model:
        return _build_margin_scenarios(valuation, base_inputs, overrides, probabilities, config)
    alternatives = dict(a1_alternatives(analysis, config.defaults.a1_years))
    bases = {
        "fcf_minus_sbc": alternatives.get("average FCF − SBC"),
        "ttm_owner_earnings": alternatives.get("TTM owner earnings"),
    }
    long_run = config.defaults.terminal_growth
    scenarios = {"base": Scenario("base", base_inputs, valuation.base, probabilities["base"])}
    for name in ("bear", "bull"):
        rule = config.scenarios[name]
        mine = overrides.get(name, {})
        outside = [
            id
            for id, o in mine.items()
            if not validate_override(_check_id(id, CASH_FLOW), o, config)
        ]
        a1 = mine["A1"].value if "A1" in mine else bases.get(rule.a1)
        if a1 is None or a1 <= 0:
            return None  # the scenario's cash-flow base is missing or not positive
        g1 = mine["A2"].value if "A2" in mine else rule.g1
        g2 = mine["A3"].value if "A3" in mine else halfway(g1, long_run)
        multiple = (
            mine["A5"].value if "A5" in mine else config.defaults.terminal_multiple[rule.moat]
        )
        inputs = DcfInputs(
            a1, g1, g2, base_inputs.r, multiple, base_inputs.shares, base_inputs.net_cash
        )
        scenarios[name] = Scenario(
            name, inputs, run_dcf(inputs, config.projection_years), probabilities[name], outside
        )
    return {k: scenarios[k] for k in ("bear", "base", "bull")}


def _build_margin_scenarios(
    valuation: Valuation,
    base_inputs: DcfInputs,
    overrides: dict[str, dict[str, Override]],
    probabilities: dict[str, float],
    config: ValuationModelConfig,
) -> dict[str, Scenario] | None:
    """Bear and bull for the revenue-margin model: each moves A2 and A3 (by the configured number
    of percentage points) and sets its own year-10 margin A6; everything else is the base's."""
    assert valuation.base is not None
    scenarios = {"base": Scenario("base", base_inputs, valuation.base, probabilities["base"])}
    for name in ("bear", "bull"):
        rule = config.margin_model.scenarios[name]
        mine = overrides.get(name, {})
        outside = [
            id
            for id, o in mine.items()
            if not validate_override(_check_id(id, REVENUE_MARGIN), o, config, REVENUE_MARGIN)
        ]
        shift = rule.growth_shift_pp / 100
        inputs = replace(
            base_inputs,
            g1=mine["A2"].value if "A2" in mine else base_inputs.g1 + shift,
            g2=mine["A3"].value if "A3" in mine else base_inputs.g2 + shift,
            margin_end=mine["A6"].value if "A6" in mine else rule.end_margin,
        )
        scenarios[name] = Scenario(
            name, inputs, run_dcf(inputs, config.projection_years), probabilities[name], outside
        )
    return {k: scenarios[k] for k in ("bear", "base", "bull")}


def _check_id(id: str, model: str = CASH_FLOW) -> str:
    allowed = MARGIN_SCENARIO_IDS if model == REVENUE_MARGIN else SCENARIO_IDS
    if id not in allowed:
        raise AssumptionRejectedError(
            f"A scenario can override {', '.join(allowed)}, not '{id}' (the rest is shared)."
        )
    return id


def invert(
    scenarios: dict[str, Scenario],
    price: float,
    probabilities_are_defaults: bool,
    config: ValuationModelConfig,
) -> Inversion:
    bear, base, bull = (scenarios[k].result.value_per_share for k in ("bear", "base", "bull"))
    expected = sum(s.probability * s.result.value_per_share for s in scenarios.values())
    inv = config.inversion
    max_buy = expected * inv.max_buy_fraction
    downside = (price - bear) / price
    upside = (bull - price) / price
    ratio = (bull - price) / (price - bear) if price > bear else None
    cheap_only_bull = price > base and price <= bull
    if price <= base:
        cheap_text = f"{usd(price)} is at or below the base value {usd(base)}"
    elif cheap_only_bull:
        cheap_text = (
            f"{usd(price)} is above the base value {usd(base)} and below only the bull "
            f"value {usd(bull)}"
        )
    else:
        cheap_text = f"{usd(price)} is above even the bull value {usd(bull)}"
    rules = [
        (
            "Price below the maximum buy price",
            f"{num(price, 2)} {'<' if price < max_buy else '>'} {num(max_buy, 2)}",
            price < max_buy,
        ),
        (
            "Bear-case loss tolerable",
            f"{pct(downside * 100, 1)} {'decline' if downside > 0 else 'gain'} "
            f"(tolerable up to {frac_pct(inv.tolerable_bear_loss)})",
            downside <= inv.tolerable_bear_loss,
        ),
        (
            f"Upside/downside ratio of at least {inv.required_ratio:g}",
            "no downside: the price is at or below the bear value" if ratio is None else num(ratio),
            ratio is None or ratio >= inv.required_ratio,
        ),
        ('"Cheap only in the bull case" = not cheap', cheap_text, price <= base),
    ]
    return Inversion(
        scenarios, expected, max_buy, downside, upside, ratio, rules, probabilities_are_defaults
    )


def step7(
    inversion: Inversion | None,
    valuation: Valuation,
    risks: list[dict[str, str]],
    alt_share_note: list[str],
    config: ValuationModelConfig,
) -> Step:
    text = config.blocks["7"]
    risk_rows = [
        [
            r.get("risk", ""),
            r.get("evidence", ""),
            r.get("assumption_hit", ""),
            r.get("value_if_it_materializes", ""),
        ]
        for r in risks
    ]
    risk_table = Table(
        ["Risk", "Evidence", "Assumption hit", "Value if it materializes"],
        risk_rows or [["(none supplied)", "", "", ""]],
        note=None
        if risk_rows
        else (
            "Risk research (risk factors, calls, news) is not done by this code. Supply rows "
            "in the "
            "request, or leave them to the language-model step."
        ),
    )
    if inversion is None or valuation.price is None:
        why = (
            "the price is unavailable"
            if valuation.price is None
            else "the base DCF was not computed"
        )
        block = make_block(
            config,
            "7",
            substitution=[f"Scenarios not computed: {why}."],
            results={},
            tables=[risk_table],
        )
        return Step("7", text.title, [block], transition=text.transition)

    s = inversion.scenarios
    price = valuation.price
    bear, base, bull = (s[k].result.value_per_share for k in ("bear", "base", "bull"))
    header = ["", "Bear", "Base", "Bull"]
    margin_model = valuation.model == REVENUE_MARGIN
    stories = _margin_stories(config) if margin_model else STORIES
    table = Table(
        header,
        [
            [
                "A1 (revenue_0)" if margin_model else "A1",
                *[num(s[k].inputs.a1) for k in ("bear", "base", "bull")],
            ],
            [
                "g1 / g2",
                *[f"{_p(s[k].inputs.g1)} / {_p(s[k].inputs.g2)}" for k in ("bear", "base", "bull")],
            ],
            *(
                [
                    [
                        "A6 (year-10 margin)",
                        *[_p(s[k].inputs.margin_end or 0.0) for k in ("bear", "base", "bull")],
                    ]
                ]
                if margin_model
                else []
            ),
            ["r", *[_p(s[k].inputs.r) for k in ("bear", "base", "bull")]],
            ["M", *[f"{s[k].inputs.multiple:g}" for k in ("bear", "base", "bull")]],
            ["The story", stories["bear"], stories["base"], stories["bull"]],
            [
                "**Value per share**",
                *[f"**{usd(s[k].result.value_per_share)}**" for k in ("bear", "base", "bull")],
            ],
            [
                "Terminal value share",
                *[tv_share_text(s[k].result.terminal_share) for k in ("bear", "base", "bull")],
            ],
        ],
        title="Three scenarios",
    )
    p = {k: s[k].probability for k in ("bear", "base", "bull")}
    prob_label = "/".join(f"{p[k] * 100:g}" for k in ("bear", "base", "bull"))
    substitution = [
        f"E[V] = {p['bear']:g} × {num(bear, 2)} + {p['base']:g} × {num(base, 2)} + "
        f"{p['bull']:g} × {num(bull, 2)} = {usd(inversion.expected_value)}",
        f"maximum buy price = {num(inversion.expected_value, 2)} × "
        f"{config.inversion.max_buy_fraction:g} = "
        f"{usd(inversion.max_buy)}",
        f"downside = ({num(price, 2)} − {num(bear, 2)}) / {num(price, 2)} = "
        f"{pct(inversion.downside * 100) if inversion.downside is not None else 'n/a'}",
        f"upside = ({num(bull, 2)} − {num(price, 2)}) / {num(price, 2)} = "
        f"{pct(inversion.upside * 100)}",
        "ratio = "
        + (
            f"({num(bull, 2)} − {num(price, 2)}) / ({num(price, 2)} − {num(bear, 2)}) = "
            f"{num(inversion.ratio)}"
            if inversion.ratio is not None
            else "n/a (the price is at or below the bear value)"
        ),
    ]
    bullets = [
        f"Probabilities: {prob_label}."
        + (
            " These are placeholders, and you're meant to change them."
            if inversion.probabilities_are_defaults
            else ""
        )
    ]
    if bull < price:
        needed = _bull_growth_needed(s["bull"].inputs, price, config)
        if needed is not None:
            substitution.append(
                f"Reaching {usd(price)} in the bull case needs g1 of {pct(needed * 100)}."
            )
    bullets += alt_share_note
    rd = valuation.reverse
    if rd is not None and rd.implied_growth is not None:
        bullets.append(
            "How the two steps complement each other: the reverse DCF set a bar of "
            f"{pct(rd.implied_growth * 100, 1)} "
            f"annual growth; inversion shows what a failed assumption costs (bear {usd(bear)}) "
            "and whether "
            f"even success reaches the price (bull {usd(bull)})."
        )
    outside = [f"{n}: {', '.join(sc.outside_range)}" for n, sc in s.items() if sc.outside_range]
    if outside:
        bullets.append(
            "Scenario values outside the usual range, accepted with a reason: "
            + "; ".join(outside)
            + "."
        )
    rules = Table(
        ["Decision rule", "Check", "Result"],
        [[name, check, "Pass" if ok else "Fail"] for name, check, ok in inversion.rules],
    )
    block = make_block(
        config,
        "7",
        substitution=substitution,
        results={
            "value_bear": bear,
            "value_base": base,
            "value_bull": bull,
            "expected_value": inversion.expected_value,
            "max_buy_price": inversion.max_buy,
            "downside_pct": None if inversion.downside is None else inversion.downside * 100,
            "upside_pct": inversion.upside * 100,
            "ratio": inversion.ratio,
            "rules_passed": sum(1 for _, _, ok in inversion.rules if ok),
            "rules_total": len(inversion.rules),
            "scenario_inputs": {
                k: {
                    "a1": s[k].inputs.a1,
                    "g1": s[k].inputs.g1,
                    "g2": s[k].inputs.g2,
                    "r": s[k].inputs.r,
                    "multiple": s[k].inputs.multiple,
                    "shares": s[k].inputs.shares,
                    "net_cash": s[k].inputs.net_cash,
                    **({"margin_end": s[k].inputs.margin_end} if margin_model else {}),
                }
                for k in ("bear", "base", "bull")
            },
        },
        tables=[risk_table, table, rules],
        bullets=bullets,
    )
    block.headline = (
        f"E[V] = {usd(inversion.expected_value)}; maximum buy price {usd(inversion.max_buy)}; "
        f"{sum(1 for _, _, ok in inversion.rules if ok)} of {len(inversion.rules)} "
        "decision rules pass"
    )
    return Step("7", text.title, [block], transition=text.transition)


def _p(x: float) -> str:
    return f"{x * 100:.2f}".rstrip("0").rstrip(".") + "%"


def _margin_stories(config: ValuationModelConfig) -> dict[str, str]:
    """The scenario stories of the revenue-margin model, from the configured defaults."""
    out = {"base": "History continues: the ledger's assumptions."}
    for name, rule in config.margin_model.scenarios.items():
        out[name] = (
            f"Revenue growth {rule.growth_shift_pp:+g} points in both phases, and the year-10 "
            f"margin reaches {frac_pct(rule.end_margin)}, unless overridden."
        )
    return out


def _bull_growth_needed(
    inputs: DcfInputs, price: float, config: ValuationModelConfig
) -> float | None:
    long_run = config.defaults.terminal_growth
    rd = config.reverse_dcf

    def value(g1: float) -> float:
        return run_dcf(replace(inputs, g1=g1, g2=halfway(g1, long_run))).value_per_share

    return solve_increasing(value, rd.lower, rd.upper, price, rd.iterations)
