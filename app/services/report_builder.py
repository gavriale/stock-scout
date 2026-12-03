"""Assemble the valuation report document from the computed parts."""

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.clients.market_data.prices import PriceData
from app.services.config_models import ValuationHistoryConfig, ValuationModelConfig
from app.services.history_doc import history_steps
from app.services.history_service import HistoryContext, HistoryReport, first_year_close
from app.services.report_doc import Opening, Report, Step, num, pct, usd
from app.services.valuation_assumptions import Override
from app.services.valuation_dcf import DcfInputs, run_dcf
from app.services.valuation_graham import step10
from app.services.valuation_inversion import (
    Inversion,
    build_scenarios,
    invert,
    resolve_probabilities,
    step7,
)
from app.services.valuation_management import step9
from app.services.valuation_moat import MoatAssessment, step8
from app.services.valuation_model import Valuation
from app.services.valuation_steps import step3, step4, step5, step6
from app.services.valuation_summary import step11


@dataclass
class ReportInputs:
    """What the caller can add to the computed parts (Slice D)."""

    scenario_overrides: dict[str, dict[str, Override]] = field(default_factory=dict)
    probabilities: dict[str, float] | None = None
    risks: list[dict[str, str]] = field(default_factory=list)
    about: str | None = None


def bottom_line(name: str, valuation: Valuation, inversion: Inversion | None = None) -> str:
    base, price = valuation.base, valuation.price
    if price is None:
        return f"No price is available for {name}, so the report cannot compare value with price."
    if base is None:
        worth = (
            f"{name} is worth {num(valuation.market_cap, 1)} billion in the market"
            if valuation.market_cap is not None
            else f"the market cap of {name} cannot be computed (no share count)"
        )
        return (
            f"At {usd(price)}, {worth}. The assumption ledger is incomplete, so no DCF value "
            "is computed (see Step 3)."
        )
    value = base.value_per_share
    line = (
        f"At {usd(price)} (close on {valuation.price_as_of}), {name} is worth "
        f"${valuation.market_cap:,.1f} billion in the market. A DCF anchored to the cash flow the "
        f"business has already proven gives {usd(value)} per share in the base case"
    )
    if inversion is not None:
        line += f" and {usd(inversion.scenarios['bull'].result.value_per_share)} in the bull case"
    line += "."
    if valuation.option_value is not None and valuation.market_cap and valuation.option_value > 0:
        line += (
            f" So about {pct(valuation.option_value / valuation.market_cap * 100, 1)} of the "
            "market cap is a bet on something other than the cash flow the business has proven."
        )
    return line + ' This is the value under the assumptions below, not "the fair value".'


def disclosure(ticker: str, name: str, model: ValuationModelConfig) -> str | None:
    if ticker.upper() in {t.upper() for t in model.opening.disclosure_tickers}:
        return model.opening.disclosure_text.format(company=name)
    return None


def _share_count_note(context: HistoryContext, inversion: Inversion | None) -> list[str]:
    """When the cover-page and balance-sheet share counts disagree, show what the other count
    would give (the report never picks one silently)."""
    anomaly = next((a for a in context.anomalies if a.id == "share_count_mismatch"), None)
    if anomaly is None or inversion is None:
        return []
    alt = anomaly.values["balance_sheet"]
    shown = {}
    for name in ("base", "bull"):
        i = inversion.scenarios[name].inputs
        shown[name] = run_dcf(
            DcfInputs(i.a1, i.g1, i.g2, i.r, i.multiple, alt, i.net_cash)
        ).value_per_share
    return [
        f"With the balance-sheet share count ({num(alt)} billion) instead of the cover page's "
        f"({num(anomaly.values['cover'])}), the base value is {usd(shown['base'])} and the bull "
        f"value {usd(shown['bull'])}."
    ]


def build_report(
    ticker: str,
    name: str,
    context: HistoryContext,
    history: HistoryReport,
    price: PriceData | None,
    valuation: Valuation,
    moat: MoatAssessment,
    history_config: ValuationHistoryConfig,
    model: ValuationModelConfig,
    inputs: ReportInputs | None = None,
) -> Report:
    inputs = inputs or ReportInputs()
    probabilities, defaults = resolve_probabilities(inputs.probabilities, model)
    scenarios = build_scenarios(
        context.analysis, valuation, inputs.scenario_overrides, probabilities, model
    )
    inversion = (
        invert(scenarios, valuation.price, defaults, model)
        if scenarios is not None and valuation.price is not None
        else None
    )
    dividend_years = {d.year for d, _ in price.dividends} if price is not None else None
    first_close = first_year_close(context.facts, price)

    steps: list[Step] = [
        *history_steps(history, history_config),
        step3(valuation, model),
        step4(valuation, model),
        step5(valuation, model),
        step6(valuation, context.analysis, model),
        step7(inversion, valuation, inputs.risks, _share_count_note(context, inversion), model),
        step8(moat, valuation, model, history_config),
        step9(context.analysis, valuation, first_close, model),
        step10(context.analysis, valuation, dividend_years, model),
        step11(valuation, inversion, context.analysis, moat, history_config, model),
    ]
    notes = list(context.notes)
    return Report(
        ticker=ticker,
        company_name=name,
        as_of=date.today(),
        opening=Opening(
            bottom_line=bottom_line(name, valuation, inversion),
            flow=model.opening.flow,
            about=inputs.about,
            disclaimer=model.opening.disclaimer,
            disclosure=disclosure(ticker, name, model),
        ),
        steps=steps,
        glossary=[(term, definition) for term, definition in model.glossary],
        sources=_sources(price),
        notes=notes,
        stages_built=["1-2", "3-6", "7-11"],
    )


def _sources(price: PriceData | None) -> list[str]:
    sources: list[Any] = [
        "SEC EDGAR XBRL company facts (data.sec.gov): statements and cover-page share count."
    ]
    if price is not None:
        sources.append(
            f"Price, split list, dividends and monthly closes: {price.source} (Yahoo Finance, "
            "unofficial)."
        )
    return sources
