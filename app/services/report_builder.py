"""Assemble the valuation report document from the computed parts."""

from datetime import date

from app.clients.market_data.prices import PriceData
from app.services.config_models import ValuationHistoryConfig, ValuationModelConfig
from app.services.history_doc import history_steps
from app.services.history_service import HistoryContext, HistoryReport
from app.services.report_doc import Opening, Report, Step, num, pct, usd
from app.services.valuation_model import Valuation
from app.services.valuation_steps import step3, step4, step5, step6


def bottom_line(name: str, valuation: Valuation) -> str:
    base, price = valuation.base, valuation.price
    if price is None:
        return f"No price is available for {name}, so the report cannot compare value with price."
    if base is None:
        return (
            f"At {usd(price)}, {name} is worth {num(valuation.market_cap, 1)} billion in the "
            "market. "
            "The assumption ledger is incomplete, so no DCF value is computed (see Step 3)."
        )
    value = base.value_per_share
    line = (
        f"At {usd(price)} (close on {valuation.price_as_of}), {name} is worth "
        f"${valuation.market_cap:,.1f} billion in the market. A DCF anchored to the cash flow the "
        f"business has already proven gives {usd(value)} per share in the base case."
    )
    if valuation.option_value is not None and valuation.market_cap and valuation.option_value > 0:
        line += (
            f" So about {pct(valuation.option_value / valuation.market_cap * 100, 1)} of the "
            "market "
            "cap is a bet on something other than the cash flow the business has proven."
        )
    return line + ' This is the value under the assumptions below, not "the fair value".'


def disclosure(ticker: str, name: str, model: ValuationModelConfig) -> str | None:
    if ticker.upper() in {t.upper() for t in model.opening.disclosure_tickers}:
        return model.opening.disclosure_text.format(company=name)
    return None


def build_report(
    ticker: str,
    name: str,
    context: HistoryContext,
    history: HistoryReport,
    price: PriceData | None,
    valuation: Valuation,
    history_config: ValuationHistoryConfig,
    model: ValuationModelConfig,
) -> Report:
    steps: list[Step] = [
        *history_steps(history, history_config),
        step3(valuation, model),
        step4(valuation, model),
        step5(valuation, model),
        step6(valuation, context.analysis, model),
    ]
    notes = list(context.notes)
    return Report(
        ticker=ticker,
        company_name=name,
        as_of=date.today(),
        opening=Opening(
            bottom_line=bottom_line(name, valuation),
            flow=model.opening.flow,
            about=None,
            disclaimer=model.opening.disclaimer,
            disclosure=disclosure(ticker, name, model),
        ),
        steps=steps,
        sources=_sources(price),
        notes=notes,
        stages_built=["1-2", "3-6"],
    )


def _sources(price: PriceData | None) -> list[str]:
    sources = [
        "SEC EDGAR XBRL company facts (data.sec.gov): statements and cover-page share count."
    ]
    if price is not None:
        sources.append(
            f"Price, split list and monthly closes: {price.source} (Yahoo Finance, unofficial)."
        )
    return sources
