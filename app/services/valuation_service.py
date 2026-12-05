"""The valuation report for one company: read SEC and the price, run the model, build it."""

import logging
from collections.abc import Callable
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.embeddings import EmbeddingProvider, get_embedding_provider
from app.clients.llm.agent_factory import get_agent_model
from app.clients.market_data.prices import PriceData, PriceProvider
from app.clients.sec import SecFilingClient
from app.core.exceptions import (
    AppError,
    CompanyNotFoundError,
    DataIncompleteError,
    FilingNotFoundError,
    FilingParseError,
    LlmNotConfiguredError,
    UpstreamProviderError,
)
from app.models.brief import Brief
from app.models.company import Company
from app.models.filing import Filing
from app.repositories import company_repo, filing_repo, valuation_repo
from app.schemas.valuation import ReportOut, ValuationRequest
from app.services import filing_service, financials_service
from app.services.ai_cost import CostTracker
from app.services.config_loader import (
    load_valuation_ai_config,
    load_valuation_history_config,
    load_valuation_model_config,
)
from app.services.config_models import ValuationHistoryConfig, ValuationModelConfig
from app.services.cover_shares import COVER_TAG, cover_share_count
from app.services.history_facts import Point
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
from app.services.valuation_assumptions import CASH_FLOW, Override
from app.services.valuation_jobs import JobProgress
from app.services.valuation_moat import assess_moat
from app.services.valuation_model import Valuation, compute_valuation

logger = logging.getLogger(__name__)


async def build_valuation_report(
    db: Session,
    sec_client: SecFilingClient,
    prices: PriceProvider,
    ticker: str,
    request: ValuationRequest,
    use_ai: bool = False,
    cost_report: Callable[[str], None] | None = None,
    progress: JobProgress | None = None,
) -> Report:
    """Build the report and keep it: the newest stored valuation of a ticker is what the agent's
    `get_valuation` tool and `GET /companies/{ticker}/valuation/latest` read."""
    report = await _build_valuation_report(
        db, sec_client, prices, ticker, request, use_ai, cost_report, progress
    )
    await run_in_threadpool(_store, db, report, request)
    return report


def is_customized(request: ValuationRequest) -> bool:
    """The caller fixed a price or an assumption, so the report is not the default one."""
    return bool(
        request.price is not None
        or request.overrides
        or request.scenario_overrides
        or request.probabilities
        or request.risks
        or request.moat
    )


def _store(db: Session, report: Report, request: ValuationRequest) -> None:
    """Save the report. A failure here is logged and swallowed: the person asked for a report, and
    losing one that may have cost money because the save failed would be worse than not saving."""
    try:
        valuation_repo.add(
            db,
            ticker=report.ticker,
            as_of=date.fromisoformat(str(report.as_of)),
            ai="claude" in report.stages_built,
            customized=is_customized(request),
            report=ReportOut.model_validate(asdict(report)).model_dump(mode="json"),
        )
        db.commit()
    except Exception:
        logger.exception("Could not store the %s valuation", report.ticker)
        db.rollback()


async def _build_valuation_report(
    db: Session,
    sec_client: SecFilingClient,
    prices: PriceProvider,
    ticker: str,
    request: ValuationRequest,
    use_ai: bool = False,
    cost_report: Callable[[str], None] | None = None,
    progress: JobProgress | None = None,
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
            use_ai=use_ai, cost_report=cost_report, progress=progress,
        )  # fmt: skip
    return await build_report_for(
        db, sec_client, prices, company.ticker, company.name, company.cik, request, company.id,
        use_ai=use_ai, cost_report=cost_report, progress=progress,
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
    progress: JobProgress | None = None,
) -> Report:
    """The report for a company given by CIK. `company_id` (a company in the database) only adds
    the stored brief's business summary to the opening. `use_ai` adds the Claude step (research,
    assumptions, written text), which spends money within the caps in config/valuation_ai.yaml;
    `cost_report` receives a line after each model call."""
    if progress is not None:
        progress.stage("data")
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
    cover, cover_problem = (
        await _cover_from_filing(sec_client, cik)
        if not _has_cover_shares(payload)
        else (None, None)
    )
    context = prepare_history(payload, history_config, splits, dividends, cover)
    if cover_problem:
        context.notes.append(cover_problem)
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
            db, company_id, progress,
        )  # fmt: skip
    moat = assess_moat(context.analysis, request.moat, model, history_config)
    valuation = compute_valuation(
        context.analysis, price, price_as_of, overrides, moat.rating, model, request.model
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
    db: Session | None,
    company_id: int | None,
    progress: JobProgress | None,
) -> Report:
    ai_config = load_valuation_ai_config()
    llm = get_agent_model(ai_config)
    if llm is None:
        raise LlmNotConfiguredError(
            "The Claude step is off: set VALUATION_AI_PROVIDER to claude (needs ANTHROPIC_API_KEY) "
            "or fake."
        )
    # Before anything is spent or downloaded: the facts the model cannot supply must be there.
    missing = _missing_facts(
        compute_valuation(
            context.analysis,
            price,
            price_as_of,
            overrides,
            assess_moat(context.analysis, request.moat, model, history_config).rating,
            model,
            request.model,
        ),
        price,
    )
    if missing:
        raise DataIncompleteError(
            f"The Claude step was not started, so nothing was spent: {ticker} cannot be valued "
            f"because {'; '.join(missing)}. Build it without the AI analysis to see the report "
            "with what is missing, or try again if the price provider failed."
        )
    cost = CostTracker(
        ai_config.pricing,
        ai_config.budget_abort_usd,
        cost_report,
        watch=progress.watch_cost if progress is not None else None,
    )
    if progress is not None:
        progress.start_ai(ai_config.budget_abort_usd)
    embedder = get_embedding_provider()
    stored = None
    if db is not None:
        if company_id is not None:
            stored = await run_in_threadpool(_stored_filing, db, company_id, embedder)
        if stored is None:
            # The research reads the 10-K, so a 10-K that is not stored is downloaded and STORED
            # (with its chunks), not just held in memory for this one run: the next report, the
            # brief and Ask then read the saved copy instead of downloading it again.
            stored = await _download_and_store(
                db, sec_client, embedder, ticker, name, cik, company_id
            )
        if stored is not None:
            await _store_figures(db, sec_client, ticker)
    user = UserInputs(
        overrides=overrides,
        scenario_overrides={
            scenario: {id: Override(o.value, o.reason) for id, o in mine.items()}
            for scenario, mine in request.scenario_overrides.items()
        },
        probabilities=request.probabilities,
        risks=request.risks,
        moat=request.moat,
        model=request.model,
    )
    report = await build_report_ai(
        ticker, name, context, history, price_data, price, price_as_of, user,
        history_config, model, AiContext(
            llm, cost, ai_config, sec_client, cik, embedder, stored=stored,
            on_stage=progress.stage if progress is not None else None,
        ),
    )  # fmt: skip
    if price_problem:
        report.notes.append(f"Price unavailable: {price_problem}")
    if request.price is not None:
        report.notes.append(f"The price {request.price:g} was supplied by the caller.")
    return report


# What the model may never set: facts, not judgments. The cash-flow model's ledger holds the share
# count (A6) and net cash (A7); the revenue-margin model's holds revenue (A1), net cash (A7) and
# the share count (A8) (see report_ai_assumptions.py). The growth rates, discount rate, multiple and
# year-10 margin are judgments the model can fill, so a gap there does not stop the build.
_FACT_IDS = {CASH_FLOW: ("A6", "A7")}
_MARGIN_FACT_IDS = ("A1", "A7", "A8")


def _missing_facts(valuation: Valuation, price: float | None) -> list[str]:
    """What is missing among the facts, each with the ledger's own reason (empty if nothing is)."""
    ledger = valuation.ledger
    ids = _FACT_IDS.get(ledger.model, _MARGIN_FACT_IDS)
    problems = [
        f"{ledger.items[id].label} is missing ({ledger.items[id].reason.rstrip('.')})"
        for id in ids
        if ledger.items[id].value is None
    ]
    if ledger.model != CASH_FLOW and ledger.margin_start is None:
        problems.append("today's (FCF − SBC) margin cannot be computed from SEC's figures")
    if price is None:
        problems.append("there is no price (the price provider returned nothing)")
    return problems


def _has_cover_shares(payload: dict[str, Any]) -> bool:
    """Does SEC's company-facts data carry the cover-page share count? It does not for a company
    with several share classes (each class's count carries a dimension, which the API omits)."""
    tag = payload.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {})
    return any(tag.get("units", {}).values())


async def _cover_from_filing(
    sec_client: SecFilingClient, cik: str
) -> tuple[Point | None, str | None]:
    """The cover-page share count read from the company's newest 10-K or 10-Q (inline XBRL, all
    share classes added up), as a Point, or (None, why not). A failure here never stops the
    report: the share count then stays missing and the report says so, as before."""
    try:
        refs = await sec_client.get_recent_filing_refs(cik, ("10-Q", "10-K"))
        for ref in refs:
            found = cover_share_count(await sec_client.download_document(ref))
            if found is None:
                continue
            classes = ", ".join(f"{name} {n:,}" for name, n in found.classes.items())
            tag = f"{COVER_TAG}, from the {ref.form_type} filed {ref.filing_date}" + (
                f"; sum of the classes: {classes}" if classes else ""
            )
            point = Point(
                Decimal(found.value), tag, found.as_of, ref.accession_number, ref.filing_date
            )
            return point, None
    except (FilingNotFoundError, UpstreamProviderError) as exc:
        return None, f"The share count could not be read from the filing ({exc.message})."
    return None, None


async def _download_and_store(
    db: Session,
    sec_client: SecFilingClient,
    embedder: EmbeddingProvider,
    ticker: str,
    name: str,
    cik: str,
    company_id: int | None,
) -> tuple[Session, Filing] | None:
    """Download the latest 10-K, store it with its chunks (the same ingest the brief uses), and
    return it ready to search. A company that is not in the database yet is added first. None if
    the 10-K could not be fetched or read: the research then reads it from memory, or uses the web
    only, as before. Storing it must never stop the report."""
    try:
        if company_id is None:
            company = await run_in_threadpool(_add_company, db, cik, ticker, name)
            company_id = company.id
        await filing_service.ingest_latest_10k(db, sec_client, embedder, ticker)
    except (FilingNotFoundError, FilingParseError, UpstreamProviderError) as exc:
        logger.warning("Could not store the %s 10-K (%s); reading it from memory", ticker, exc)
        await run_in_threadpool(db.rollback)
        return None
    return await run_in_threadpool(_stored_filing, db, company_id, embedder)


async def _store_figures(db: Session, sec_client: SecFilingClient, ticker: str) -> None:
    """Store SEC's structured figures (revenue, cash, debt and so on, annual and the latest
    quarter) for the stored 10-K: the brief reads them next to the 10-K's text. Refreshed on
    every AI valuation, so a new quarter is picked up. Never stops the report."""
    try:
        await financials_service.ingest_financials(db, sec_client, ticker)
    except AppError as exc:
        logger.warning("Could not store the %s figures (%s)", ticker, exc.message)
        await run_in_threadpool(db.rollback)


def _add_company(db: Session, cik: str, ticker: str, name: str) -> Company:
    return filing_service.add_company(db, cik, ticker, name)


def _stored_filing(
    db: Session, company_id: int, embedder: EmbeddingProvider
) -> tuple[Session, Filing] | None:
    """The company's latest stored 10-K if its vectors came from the configured embedding model
    (vectors from another model cannot be compared); else None and the 10-K is downloaded."""
    filing = filing_repo.get_latest_for_company(db, company_id)
    if filing is None or filing.embedding_model != embedder.name:
        return None
    return db, filing
