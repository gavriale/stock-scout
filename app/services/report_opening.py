"""The top of the report: the bottom line (verdict first, short sentences), the disclosure, and
Step 0, the quick screen.

Everything here is code. In the AI step the language model supplies a few phrases (how the margin of
safety compares with Graham's threshold, the main risk in a few words, the lines about the company);
without it each phrase has a plain default, so the opening reads the same either way.

Step 0 asks one question before the long work: even under generous assumptions, could this
business be worth the price? A1 is the best of two cash-flow bases, growth is the best of two
historical rates (capped), the discount rate is low and the terminal multiple high. If that ceiling
is below the price the verdict is Stop (the report still runs, and says the screen failed).
"""

from dataclasses import dataclass
from typing import Any

from app.services.config_models import ValuationModelConfig
from app.services.history_calc import TTM, HistoryAnalysis, cagr
from app.services.report_doc import MINUS, Opening, frac_pct, num, usd
from app.services.valuation_assumptions import REVENUE_MARGIN
from app.services.valuation_dcf import DcfInputs, halfway, run_dcf
from app.services.valuation_model import Valuation, a1_alternatives

NOT_INVESTMENT_ADVICE = "This is not investment advice."


@dataclass
class QuickScreen:
    a1: float  # A1_ceiling, billions
    g1: float  # fraction
    g2: float
    discount_rate: float
    multiple: float
    ceiling: float  # value per share under these assumptions
    ratio: float | None  # ceiling / price
    verdict: str | None  # "Continue" (ceiling above the price), "Stop", or None (no price)


def ceiling_value(
    a1: float, g1: float, long_run: float, r: float, multiple: float, shares: float, net_cash: float
) -> float:
    """The DCF per share at the screen's generous assumptions (g2 halfway to the long-run rate)."""
    inputs = DcfInputs(a1, g1, halfway(g1, long_run), r, multiple, shares, net_cash)
    return run_dcf(inputs).value_per_share


def _growth_inputs(analysis: HistoryAnalysis, config: ValuationModelConfig) -> list[float]:
    """The historical rates the screen may use: the revenue CAGR over the long window and the
    operating-income CAGR over the short one (fractions). A rate that cannot be computed is left
    out, never replaced by a guess."""
    qs = config.quick_screen
    rates: list[float] = []
    revenue = next(
        (g for g in analysis.growth if g.label == f"Revenue, {qs.revenue_cagr_years} years"), None
    )
    if revenue is not None and revenue.value_pct is not None:
        rates.append(revenue.value_pct / 100)
    years = [c for c in analysis.columns if c.label != TTM]
    if years:
        n = qs.operating_income_cagr_years
        by_label = {c.label: c.operating_income for c in years}
        start_label = str(int(years[-1].label) - n)
        rate = cagr(by_label.get(start_label), by_label.get(years[-1].label), n)
        if rate is not None:
            rates.append(rate)
    return rates


def quick_screen(
    analysis: HistoryAnalysis, valuation: Valuation, config: ValuationModelConfig
) -> tuple[QuickScreen | None, str | None]:
    """Step 0. Returns (the screen, None), or (None, why it could not be computed)."""
    qs = config.quick_screen
    bases = dict(a1_alternatives(analysis, config.defaults.a1_years))
    candidates = [
        v for k in ("average FCF − SBC", "TTM owner earnings") if (v := bases.get(k)) is not None
    ]
    if not candidates:
        return None, "The cash-flow bases (FCF − SBC, owner earnings) are not available."
    rates = _growth_inputs(analysis, config)
    if not rates:
        return (
            None,
            "Neither the long revenue growth nor the operating-income growth can be computed.",
        )
    shares_id = "A8" if valuation.model == REVENUE_MARGIN else "A6"
    shares = valuation.ledger.value(shares_id)
    net_cash = valuation.ledger.value("A7")
    if not shares or net_cash is None:
        return None, "The share count or the net cash is missing."
    a1 = max(candidates)
    g1 = min(max(rates), qs.growth_cap)
    long_run = config.defaults.terminal_growth
    ceiling = ceiling_value(
        a1, g1, long_run, qs.discount_rate, qs.terminal_multiple, shares, net_cash
    )
    price = valuation.price
    ratio = None if price is None or price <= 0 else ceiling / price
    verdict = None if price is None else ("Continue" if ceiling > price else "Stop")
    screen = QuickScreen(
        a1,
        g1,
        halfway(g1, long_run),
        qs.discount_rate,
        qs.terminal_multiple,
        ceiling,
        ratio,
        verdict,
    )
    return screen, None


def _plain_pct(x: float) -> str:
    return f"{x * 100:.2f}".rstrip("0").rstrip(".") + "%"


def screen_line(screen: QuickScreen | None, why_not: str | None) -> str:
    """The Step 0 line, with its verdict in bold."""
    if screen is None:
        return f"**Step 0, quick screen: not computed.** {why_not}"
    if screen.verdict is None:
        return (
            "**Step 0, quick screen: not computed.** There is no price to compare the ceiling "
            f"value ({usd(screen.ceiling)}) with."
        )
    ratio = "n/a" if screen.ratio is None else f"{screen.ratio:.1f}×"
    line = (
        f"**Step 0, quick screen: {screen.verdict}.** Ceiling value under generous assumptions "
        f"(A1 = {num(screen.a1, 2)}, growth {_plain_pct(screen.g1)}, M = {screen.multiple:g}): "
        f"{usd(screen.ceiling)}, {ratio} the price."
    )
    if screen.verdict == "Stop":
        line += " The screen failed: even these assumptions do not reach the price."
    return line


# --- the bottom line ---------------------------------------------------------------------------


def graham_phrase(mos: float | None, config: ValuationModelConfig) -> str:
    """How the margin of safety compares with Graham's 25-30% threshold, in a short phrase."""
    low, high = config.margin_of_safety_min, config.margin_of_safety_high
    span = f"Graham's {frac_pct(low)}–{frac_pct(high)} threshold"
    if mos is None:
        return "which means nothing here, because the base value is not positive"
    if mos >= high:
        return f"above {span}"
    if mos >= low:
        return "right at Graham's threshold"
    if mos >= 0:
        return f"below {span}"
    return f"below {span}: the price is above the value"


def munger_sentence(price: float, base: float, config: ValuationModelConfig) -> str:
    """Munger's test, in code (no model): is the price at the value or below it? Pass or fail, with
    how far the price is from the value, both measured on the value."""
    gap = price / base - 1  # positive: the price is above the value
    tolerance = config.fair_value.tolerance
    how_far = f"{abs(gap) * 100:.0f}%"
    head = "Munger's test, buying at or below the value:"
    if gap <= 0:
        where = "at the value" if gap == 0 else f"{how_far} below the value"
        return f"{head} met, the price is {where}."
    if gap <= tolerance:
        return (
            f"{head} met, the price is {how_far} above the value, inside the "
            f"{tolerance * 100:.0f}% tolerance."
        )
    return f"{head} not met, the price is {how_far} above the value."


def main_risk_default(numbers: dict[str, Any]) -> str:
    """The plain main-risk phrase, chosen by the growth the bottom line talks about."""
    if numbers.get("growth_word") == "revenue growth":
        return "slower revenue growth and a lower margin"
    return "a cut cash flow and stalled growth"


def opening_numbers(
    valuation: Valuation, inversion: Any, analysis: HistoryAnalysis | None
) -> dict[str, Any]:
    """What the bottom line is composed from, as plain values."""
    base = None if valuation.base is None else valuation.base.value_per_share
    bear = None if inversion is None else inversion.scenarios["bear"].result.value_per_share
    reverse = valuation.reverse
    reverse_g = (
        None if reverse is None or reverse.implied_growth is None else reverse.implied_growth * 100
    )
    margin_model = valuation.model == REVENUE_MARGIN
    history = None
    if analysis is not None:
        label = "Revenue, 5 years" if margin_model else "FCF, 5 years"
        history = next((g.value_pct for g in analysis.growth if g.label == label), None)
    return {
        "price": valuation.price,
        "price_date": None if valuation.price_as_of is None else str(valuation.price_as_of),
        "base": base,
        "bear": bear,
        "mos": valuation.margin_of_safety,
        "reverse_g": reverse_g,  # percent a year
        "history_g": history,  # percent a year, the same measure
        "growth_word": "revenue growth" if margin_model else "growth",
        "ledger_complete": valuation.base is not None,
        "has_share_count": valuation.market_cap is not None,
    }


def compose_bottom_line(
    name: str,
    numbers: dict[str, Any],
    config: ValuationModelConfig,
    graham: str | None = None,
    main_risk: str | None = None,
    default_risk: str = "",
) -> str:
    """The text after "Bottom line:". Verdict first, short sentences."""
    price = numbers["price"]
    if price is None:
        return (
            f"No price is available for {name}, so the report cannot compare value with price. "
            + NOT_INVESTMENT_ADVICE
        )
    when = (
        f"close, {numbers['price_date']}"
        if numbers["price_date"]
        else "the price was supplied by the caller"
    )
    if not numbers["ledger_complete"]:
        reason = (
            "No share count is available, so there is no value per share. "
            if not numbers["has_share_count"]
            else ""
        )
        return (
            f"{reason}The assumption ledger is incomplete, so no DCF value is computed (see "
            f"Step 3). The price is {usd(price)} ({when}). " + NOT_INVESTMENT_ADVICE
        )
    mos = numbers["mos"]
    phrase = graham or graham_phrase(mos, config)
    if mos is None:
        safety = f"no margin of safety can be computed, {phrase}"
    else:
        shown = f"{mos * 100:.0f}".replace("-", MINUS)
        safety = f"a margin of safety of {shown}%, {phrase}"
    parts = [
        f"Under my assumptions the value is about {usd(numbers['base'])} per share, against a "
        f"price of {usd(price)} ({when}): {safety}."
    ]
    if numbers["base"] is not None and numbers["base"] > 0:
        parts.append(munger_sentence(price, numbers["base"], config))
    implied = numbers["reverse_g"]
    if implied is not None:
        history = numbers["history_g"]
        only = "only " if history is not None and implied < history else ""
        parts.append(f"The price implies {numbers['growth_word']} of {only}{implied:.1f}% a year.")
    if numbers["bear"] is not None:
        risk = main_risk or default_risk
        parts.append(
            f"The main risk is {risk}: in that scenario the value falls to {usd(numbers['bear'])}."
        )
    parts.append(NOT_INVESTMENT_ADVICE)
    return " ".join(parts)


def disclosure_text(
    ticker: str, name: str, config: ValuationModelConfig, relationship: str | None = None
) -> str | None:
    """The text after "Disclosure:", only for a ticker on the list of Anthropic's partners and
    competitors."""
    op = config.opening
    if ticker.upper() not in {t.upper() for t in op.disclosure_tickers}:
        return None
    relation = relationship or op.disclosure_relation_default.format(company=name)
    return op.disclosure_text.format(relationship=relation)


def build_opening(
    ticker: str,
    name: str,
    valuation: Valuation,
    inversion: Any,
    analysis: HistoryAnalysis,
    config: ValuationModelConfig,
    about: str | None,
) -> Opening:
    """The opening with every phrase at its plain default (the language-model step may replace the
    phrases and recompose `bottom_line`)."""
    numbers = opening_numbers(valuation, inversion, analysis)
    screen, why_not = quick_screen(analysis, valuation, config)
    return Opening(
        bottom_line=compose_bottom_line(
            name, numbers, config, default_risk=main_risk_default(numbers)
        ),
        flow=config.opening.flow,
        about=about,
        disclaimer=config.opening.disclaimer,
        disclosure=disclosure_text(ticker, name, config),
        author=config.opening.author or None,
        screen=screen_line(screen, why_not),
        numbers=numbers,
    )
