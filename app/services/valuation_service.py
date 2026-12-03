"""The valuation report for one company: read SEC and the price, run the model, build it."""

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.market_data.prices import PriceData, PriceProvider
from app.clients.sec import SecFilingClient
from app.core.exceptions import CompanyNotFoundError, UpstreamProviderError
from app.repositories import company_repo
from app.schemas.valuation import ValuationRequest
from app.services.config_loader import load_valuation_history_config, load_valuation_model_config
from app.services.history_service import history_report, prepare_history
from app.services.report_builder import build_report
from app.services.report_doc import Report
from app.services.valuation_assumptions import Override
from app.services.valuation_model import compute_valuation


async def build_valuation_report(
    db: Session,
    sec_client: SecFilingClient,
    prices: PriceProvider,
    ticker: str,
    request: ValuationRequest,
) -> Report:
    company = await run_in_threadpool(company_repo.get_by_ticker, db, ticker)
    if company is None:
        raise CompanyNotFoundError(f"Unknown ticker '{ticker.upper()}' -- is it in the seed lists?")
    payload = await sec_client.get_company_facts(company.cik)

    price_data: PriceData | None = None
    price_problem: str | None = None
    try:
        price_data = await prices.get_price_data(company.ticker)
    except UpstreamProviderError as exc:
        price_problem = exc.message

    history_config = load_valuation_history_config()
    model = load_valuation_model_config()
    splits = [(s.on, s.ratio) for s in price_data.splits] if price_data else None
    context = prepare_history(payload, history_config, splits)
    history = history_report(company.ticker, company.name, context, history_config, price_data)

    price = (
        request.price
        if request.price is not None
        else (price_data.quote.price if price_data else None)
    )
    price_as_of = price_data.quote.as_of if price_data and request.price is None else None
    overrides = {id: Override(o.value, o.reason) for id, o in request.overrides.items()}
    valuation = compute_valuation(context.analysis, price, price_as_of, overrides, None, model)
    report = build_report(
        company.ticker, company.name, context, history, price_data, valuation, history_config, model
    )
    if price_problem:
        report.notes.append(f"Price unavailable: {price_problem}")
    if request.price is not None:
        report.notes.append(f"The price {request.price:g} was supplied by the caller.")
    return report
