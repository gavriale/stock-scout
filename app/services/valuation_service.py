"""The valuation report for one company: read SEC and the price, run the model, build it."""

from collections.abc import Callable
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.llm.agent_factory import get_agent_model
from app.clients.market_data.prices import PriceData, PriceProvider
from app.clients.sec import SecFilingClient
from app.core.exceptions import CompanyNotFoundError, LlmNotConfiguredError, UpstreamProviderError
from app.models.brief import Brief
from app.repositories import company_repo, filing_repo
from app.schemas.valuation import ValuationRequest
from app.services.ai_cost import CostTracker
from app.services.config_loader import (
    load_valuation_ai_config,
    load_valuation_history_config,
    load_valuation_model_config,
)
from app.services.config_models import ValuationHistoryConfig, ValuationModelConfig
from app.services.history_service import (
    HistoryContext,
    HistoryReport,
    history_report,
    prepare_history,
)
from app.services.report_builder import (
    AiContext,
    ReportInputs,
    UserInputs,
    build_report,
    build_report_ai,
)
from app.services.report_doc import Report
from app.services.valuation_assumptions import Override
from app.services.valuation_moat import assess_moat
from app.services.valuation_model import compute_valuation


async def build_valuation_report(
    db: Session,
    sec_client: SecFilingClient,
    prices: PriceProvider,
    ticker: str,
    request: ValuationRequest,
    use_ai: bool = False,
    cost_report: Callable[[str], None] | None = None,
) -> Report:
    company = await run_in_threadpool(company_repo.get_by_ticker, db, ticker)
    if company is None:
        # Not one of the seeded companies: SEC's own ticker list decides whether it exists.
        listed = await sec_client.resolve_ticker(ticker)
        if listed is None:
            raise CompanyNotFoundError(
                f"Unknown ticker '{ticker.upper()}': SEC has no company listed under it."
            )
        return await build_report_for(
            db, sec_client, prices, listed.ticker, listed.name, listed.cik, request,
            use_ai=use_ai, cost_report=cost_report,
        )  # fmt: skip
    return await build_report_for(
        db, sec_client, prices, company.ticker, company.name, company.cik, request, company.id,
        use_ai=use_ai, cost_report=cost_report,
    )  # fmt: skip


async def build_report_for(
    db: Session | None,
    sec_client: SecFilingClient,
    prices: PriceProvider,
    ticker: str,
    name: str,
    cik: str,
    request: ValuationRequest,
    company_id: int | None = None,
    use_ai: bool = False,
    cost_report: Callable[[str], None] | None = None,
) -> Report:
    """The report for a company given by CIK. `company_id` (a company in the database) only adds
    the stored brief's business summary to the opening. `use_ai` adds the Claude step (research,
    assumptions, written text), which spends money within the caps in config/valuation_ai.yaml;
    `cost_report` receives a line after each model call."""
    payload = await sec_client.get_company_facts(cik)

    price_data: PriceData | None = None
    price_problem: str | None = None
    try:
        price_data = await prices.get_price_data(ticker)
    except UpstreamProviderError as exc:
        price_problem = exc.message

    history_config = load_valuation_history_config()
    model = load_valuation_model_config()
    splits = [(s.on, s.ratio) for s in price_data.splits] if price_data else None
    dividends = price_data.dividends if price_data else None
    context = prepare_history(payload, history_config, splits, dividends)
    history = history_report(ticker, name, context, history_config, price_data)

    price = (
        request.price
        if request.price is not None
        else (price_data.quote.price if price_data else None)
    )
    price_as_of = price_data.quote.as_of if price_data and request.price is None else None
    overrides = {id: Override(o.value, o.reason) for id, o in request.overrides.items()}
    if use_ai:
        return await _build_with_claude(
            ticker, name, cik, sec_client, context, history, price_data, price, price_as_of,
            overrides, request, history_config, model, price_problem, cost_report,
        )  # fmt: skip
    moat = assess_moat(context.analysis, request.moat, model, history_config)
    valuation = compute_valuation(
        context.analysis, price, price_as_of, overrides, moat.rating, model
    )
    scenario_overrides = {
        scenario: {id: Override(o.value, o.reason) for id, o in mine.items()}
        for scenario, mine in request.scenario_overrides.items()
    }
    inputs = ReportInputs(
        scenario_overrides=scenario_overrides,
        probabilities=request.probabilities,
        risks=request.risks,
        about=(
            await run_in_threadpool(_business_summary, db, company_id)
            if db is not None and company_id is not None
            else None
        ),
    )
    report = build_report(
        ticker,
        name,
        context,
        history,
        price_data,
        valuation,
        moat,
        history_config,
        model,
        inputs,
    )
    if price_problem:
        report.notes.append(f"Price unavailable: {price_problem}")
    if request.price is not None:
        report.notes.append(f"The price {request.price:g} was supplied by the caller.")
    return report


def _business_summary(db: Session, company_id: int) -> str | None:
    """The business-summary section of a stored brief, if the company has one (it costs nothing:
    only LLM-written briefs are stored, and nothing is generated here)."""
    filing = filing_repo.get_latest_for_company(db, company_id)
    if filing is None:
        return None
    brief = (
        db.execute(
            select(Brief).where(Brief.filing_id == filing.id).order_by(Brief.created_at.desc())
        )
        .scalars()
        .first()
    )
    if brief is None:
        return None
    for section in brief.sections:
        if section.get("id") == "business_summary":
            texts = [str(i.get("text", "")) for i in section.get("items", [])[:2]]
            return " ".join(t for t in texts if t) or None
    return None


async def _build_with_claude(
    ticker: str,
    name: str,
    cik: str,
    sec_client: SecFilingClient,
    context: HistoryContext,
    history: HistoryReport,
    price_data: PriceData | None,
    price: float | None,
    price_as_of: date | None,
    overrides: dict[str, Override],
    request: ValuationRequest,
    history_config: ValuationHistoryConfig,
    model: ValuationModelConfig,
    price_problem: str | None,
    cost_report: Callable[[str], None] | None,
) -> Report:
    ai_config = load_valuation_ai_config()
    llm = get_agent_model(ai_config)
    if llm is None:
        raise LlmNotConfiguredError(
            "The Claude step is off: set VALUATION_AI_PROVIDER to claude (needs ANTHROPIC_API_KEY) "
            "or fake."
        )
    cost = CostTracker(ai_config.pricing, ai_config.budget_abort_usd, cost_report)
    user = UserInputs(
        overrides=overrides,
        scenario_overrides={
            scenario: {id: Override(o.value, o.reason) for id, o in mine.items()}
            for scenario, mine in request.scenario_overrides.items()
        },
        probabilities=request.probabilities,
        risks=request.risks,
        moat=request.moat,
    )
    report = await build_report_ai(
        ticker, name, context, history, price_data, price, price_as_of, user,
        history_config, model, AiContext(llm, cost, ai_config, sec_client, cik),
    )  # fmt: skip
    if price_problem:
        report.notes.append(f"Price unavailable: {price_problem}")
    if request.price is not None:
        report.notes.append(f"The price {request.price:g} was supplied by the caller.")
    return report
