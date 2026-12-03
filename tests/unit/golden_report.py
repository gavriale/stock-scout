"""The whole TSLA report (all 11 steps), built offline from the golden payload with the report's
own judgment calls fed in as overrides."""

from dataclasses import dataclass
from datetime import date

from tests.unit.golden_payload import DATA, golden_payload

from app.clients.market_data.prices import MonthlyClose, PriceData, Quote
from app.services.config_loader import load_valuation_history_config, load_valuation_model_config
from app.services.history_service import HistoryContext, history_report, prepare_history
from app.services.report_builder import ReportInputs, build_report
from app.services.report_doc import Report
from app.services.valuation_assumptions import Override
from app.services.valuation_moat import MoatAssessment, assess_moat
from app.services.valuation_model import Valuation, compute_valuation

HISTORY = load_valuation_history_config()
MODEL = load_valuation_model_config()
PRICE = 400.0
OVERRIDES = {
    "A2": Override(0.12, "The report cuts the 18.2% FCF CAGR to 12% (margins have eroded)."),
    "A4": Override(0.11, "Cyclical company, dependence on one person."),
    "A5": Override(16, "Narrow moat, with a premium for the energy and software businesses."),
}
BULL = {
    "bull": {
        "A2": Override(0.40, "Robotaxi and energy succeed: 40% a year for five years, on purpose."),
        "A5": Override(25, "Software-like profitability if the autonomy business works out."),
    }
}
MOAT = {
    "rating": "narrow",
    "rating_reason": "Brand and FSD software, as the report and Morningstar see it, despite ROIC.",
}


@dataclass
class Golden:
    report: Report
    context: HistoryContext
    valuation: Valuation
    moat: MoatAssessment
    price: PriceData


def golden_report(moat_inputs: dict | None = None) -> Golden:  # type: ignore[type-arg]
    price = PriceData(
        quote=Quote(PRICE, date(2026, 11, 27)),
        monthly=[MonthlyClose(date(2015, 12, 1), DATA["first_year_price_split_adjusted"])],
        splits=[],
        dividends=[],
        source="fixture",
    )
    context = prepare_history(golden_payload(), HISTORY)
    history = history_report("TSLA", "Tesla", context, HISTORY, price)
    moat = assess_moat(
        context.analysis, MOAT if moat_inputs is None else moat_inputs, MODEL, HISTORY
    )
    valuation = compute_valuation(
        context.analysis, PRICE, price.quote.as_of, OVERRIDES, moat.rating, MODEL
    )
    report = build_report(
        "TSLA",
        "Tesla",
        context,
        history,
        price,
        valuation,
        moat,
        HISTORY,
        MODEL,
        ReportInputs(scenario_overrides=BULL),
    )
    return Golden(report, context, valuation, moat, price)
