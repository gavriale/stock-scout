from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.clients.embeddings import EmbeddingProvider, get_embedding_provider
from app.clients.llm import LlmClient, get_llm_client
from app.clients.market_data import MarketDataProvider, get_market_data_provider
from app.clients.market_data.prices import PriceProvider, get_price_provider
from app.clients.sec import SecFilingClient, get_sec_client
from app.core.exceptions import CompanyNotFoundError, ValuationNotStoredError
from app.core.security import require_api_key
from app.db.session import get_db
from app.repositories import company_repo, screen_repo, valuation_repo
from app.schemas.brief import BriefItemOut, BriefResponse, BriefSectionOut, CitationOut
from app.schemas.filing import (
    ChunkOut,
    FinancialFactOut,
    FinancialsResponse,
    IngestResponse,
    LatestQuarterOut,
    SearchResponse,
)
from app.schemas.history import HistoryResponse
from app.schemas.profile import CompanyListItem, ProfileBuilt, ProfileStatus
from app.schemas.screen import CompanyScoreResponse, CompanyThemeScoreOut
from app.schemas.valuation import ReportOut, StoredValuationOut, ValuationRequest
from app.services import (
    brief_service,
    filing_service,
    financials_service,
    history_service,
    profile_service,
    valuation_service,
)
from app.services.config_loader import load_financial_metrics_config
from app.services.financials_service import FinancialsResult
from app.services.report_markdown import render_markdown, shorten

router = APIRouter(prefix="/companies", tags=["companies"], dependencies=[Depends(require_api_key)])


@router.get("")
def list_companies(
    db: Session = Depends(get_db),
    embedder: EmbeddingProvider = Depends(get_embedding_provider),
    llm: LlmClient | None = Depends(get_llm_client),
) -> list[CompanyListItem]:
    """Every company the app knows, with its themes and whether its brief is already stored
    (showing a stored brief is free). Feeds the ticker suggestions in the web page."""
    return profile_service.list_companies(db, embedder, llm)


@router.get("/{ticker}/score")
def get_company_score(ticker: str, db: Session = Depends(get_db)) -> CompanyScoreResponse:
    """The company's latest screen result in each theme it was screened for:
    score, active/rejected status, and the reasons. Does not run a screen.
    """
    company = company_repo.get_by_ticker(db, ticker)
    if company is None:
        raise CompanyNotFoundError(f"Unknown ticker '{ticker.upper()}' -- is it in the seed lists?")
    rows = screen_repo.get_latest_for_company(db, company.id)
    return CompanyScoreResponse(
        ticker=company.ticker,
        name=company.name,
        themes=[
            CompanyThemeScoreOut(
                theme_slug=theme.slug,
                theme=theme.name,
                score=result.score,
                status=result.status,
                reasons=result.reasons,
                computed_at=result.computed_at,
            )
            for result, theme in rows
        ],
    )


@router.post("/{ticker}/filings/ingest")
async def ingest_filing(
    ticker: str,
    db: Session = Depends(get_db),
    sec_client: SecFilingClient = Depends(get_sec_client),
    embedder: EmbeddingProvider = Depends(get_embedding_provider),
) -> IngestResponse:
    """Fetch the company's latest 10-K from SEC, split it into sections,
    embed the chunks, and store them. Only for companies that are 'active'
    after a screen. Safe to call again: an already-stored filing is not
    downloaded or embedded twice.

    `async def` because it awaits the SEC download.
    """
    result = await filing_service.ingest_latest_10k(db, sec_client, embedder, ticker)
    return IngestResponse(
        ticker=result.company.ticker,
        accession_number=result.filing.accession_number,
        form_type=result.filing.form_type,
        filing_date=result.filing.filing_date,
        already_ingested=result.already_ingested,
        chunk_count=result.chunk_count,
        sections_found=result.sections_found,
        sections_missing=result.sections_missing,
        embedding_model=result.filing.embedding_model,
    )


# Plain `def` (not `async def`) on purpose: this route only does a sync DB
# query and a CPU-bound embedding. FastAPI runs `def` routes in a worker
# threadpool, so it doesn't block the event loop -- compare ingest above,
# which must be `async` because it awaits network I/O. In Spring terms: a
# blocking controller method vs. a reactive one.
@router.get("/{ticker}/filings/search")
def search_filing(
    ticker: str,
    q: str = Query(min_length=2, description="Natural-language search query"),
    limit: int = Query(5, ge=1, le=20),
    section: str | None = Query(None, description='Restrict to one Item, e.g. "1A"'),
    db: Session = Depends(get_db),
    embedder: EmbeddingProvider = Depends(get_embedding_provider),
) -> SearchResponse:
    """Top matching passages from the company's latest ingested 10-K, each
    labelled with the section it came from.
    """
    result = filing_service.search_filing(db, embedder, ticker, q, limit, section)
    return SearchResponse(
        ticker=result.company.ticker,
        query=q,
        accession_number=result.filing.accession_number,
        filing_date=result.filing.filing_date,
        embedding_model=result.filing.embedding_model,
        results=[
            ChunkOut(
                section_item=m.chunk.section_item,
                section_name=m.chunk.section_name,
                chunk_index=m.chunk.chunk_index,
                text=m.chunk.text,
                similarity=round(m.similarity, 4),
            )
            for m in result.matches
        ],
    )


def _financials_response(result: FinancialsResult, ingested: bool | None) -> FinancialsResponse:
    labels = {m.name: m.label for m in load_financial_metrics_config().metrics}
    return FinancialsResponse(
        ticker=result.company.ticker,
        accession_number=result.filing.accession_number,
        filing_date=result.filing.filing_date,
        fiscal_year_end=max(
            (f.period_end for f in result.facts if f.source_form == "10-K"), default=None
        ),
        already_ingested=ingested,
        latest_quarter=(
            LatestQuarterOut(
                form=result.latest_quarter.form,
                fiscal_period=result.latest_quarter.fiscal_period,
                period_end=result.latest_quarter.period_end,
                accession_number=result.latest_quarter.accession,
                filed=result.latest_quarter.filed,
            )
            if result.latest_quarter
            else None
        ),
        facts=[
            FinancialFactOut(
                metric=f.metric,
                label=labels.get(f.metric, f.metric),
                value=f.value,
                unit=f.unit,
                period_start=f.period_start,
                period_end=f.period_end,
                xbrl_tag=f.xbrl_tag,
                source_form=f.source_form,
                source_accession=f.source_accession,
                source_filed=f.source_filed,
                fiscal_period=f.fiscal_period,
            )
            for f in result.facts
        ],
        metrics_missing=result.metrics_missing,
    )


@router.post("/{ticker}/financials/ingest")
async def ingest_financials(
    ticker: str,
    db: Session = Depends(get_db),
    sec_client: SecFilingClient = Depends(get_sec_client),
) -> FinancialsResponse:
    """Pull the structured (XBRL) numbers for the company's latest ingested
    10-K from SEC: cash, debt, equity, revenue, net income, operating cash
    flow, and the same for the latest quarterly report (10-Q) filed after it. Run
    the filing ingest first. Safe to repeat: it fetches again and replaces the stored
    figures, which is how a newly filed quarter is picked up. Metrics SEC has no
    matching tag for are listed as missing.
    """
    result = await financials_service.ingest_financials(db, sec_client, ticker)
    return _financials_response(result, result.already_ingested)


@router.get("/{ticker}/valuation/history")
async def get_valuation_history(
    ticker: str,
    db: Session = Depends(get_db),
    sec_client: SecFilingClient = Depends(get_sec_client),
) -> HistoryResponse:
    """Steps 1 and 2 of the valuation report: several years of annual figures plus the last four
    quarters from SEC's XBRL data, the data anomalies found in them, and what the business has
    proven (free cash flow, growth, return on capital, dilution, net cash).

    GET with no model call: it only reads SEC (one request) and does arithmetic. Nothing is
    stored. A figure SEC has no tag for comes back missing, never estimated.
    """
    report = await history_service.build_history(db, sec_client, ticker)
    return HistoryResponse.model_validate(asdict(report))


@router.get("/{ticker}/valuation/latest")
def get_stored_valuation(ticker: str, db: Session = Depends(get_db)) -> StoredValuationOut:
    """The newest valuation built for this ticker (by the page, the API or the command line), read
    from the database: no SEC call, no price call, no model call. It is a snapshot, so check
    `as_of` and `stored_at`. 404 if none has been built yet."""
    record = valuation_repo.latest(db, ticker)
    if record is None:
        raise ValuationNotStoredError(
            f"No valuation has been built for {ticker.upper()} yet: "
            f"POST /companies/{ticker.upper()}/valuation first."
        )
    return StoredValuationOut(
        ticker=record.ticker,
        stored_at=record.created_at,
        as_of=record.as_of,
        ai=record.ai,
        customized=record.customized,
        report=ReportOut.model_validate(record.report),
    )


@router.post("/{ticker}/valuation", response_model=ReportOut)
async def build_valuation(
    ticker: str,
    request: ValuationRequest | None = None,
    format: Literal["json", "markdown"] = Query(
        "json", description="json for the document structure, markdown for the report text"
    ),
    mode: Literal["full", "short"] = Query(
        "full", description="short drops each step's why and pitfall and keeps the derivations"
    ),
    ai: bool = Query(
        False,
        description="Add the Claude step: research, assumption adjustments and the written text. "
        "Needs VALUATION_AI_PROVIDER=claude (spends money, within the caps in "
        "config/valuation_ai.yaml) or fake.",
    ),
    db: Session = Depends(get_db),
    sec_client: SecFilingClient = Depends(get_sec_client),
    prices: PriceProvider = Depends(get_price_provider),
) -> Any:
    """The valuation report, a worked solution in the format docs/SKILL.md prescribes, as a
    document: opening, steps (data, history, assumptions, DCF, margin of safety, reverse DCF, ...),
    glossary. The body can override any assumption by ID (A1-A7); a value outside its usual range
    needs a written reason or it is rejected (422). Without `ai=true` no model call is made: every
    figure is arithmetic on SEC's numbers and the price. With it, Claude researches the company,
    adjusts the assumptions (the same range checks apply) and writes the text; every number in
    its text is checked against the computed ones.

    POST because the body carries the assumptions. The finished report is stored as the ticker's
    newest valuation (read it back with GET .../valuation/latest).
    """
    report = await valuation_service.build_valuation_report(
        db, sec_client, prices, ticker, request or ValuationRequest(), use_ai=ai
    )
    if format == "markdown":
        return PlainTextResponse(render_markdown(report, mode), media_type="text/markdown")
    return ReportOut.model_validate(asdict(shorten(report) if mode == "short" else report))


@router.post("/{ticker}/brief")
async def generate_brief(
    ticker: str,
    db: Session = Depends(get_db),
    refresh: bool = Query(
        False, description="Write a new brief with the model instead of using the stored one."
    ),
    embedder: EmbeddingProvider = Depends(get_embedding_provider),
    llm: LlmClient | None = Depends(get_llm_client),
) -> BriefResponse:
    """A cited brief on the company's latest ingested 10-K: business summary,
    revenue drivers, key risks, balance-sheet health, and changes vs. the
    prior year. Every statement carries a citation to a 10-K passage or an
    XBRL figure; a section the filing can't support says so.

    POST (not GET) because with an LLM provider this costs a model call.
    `async def` because that call is outbound HTTP. With the default
    BRIEF_PROVIDER=extractive no LLM is involved at all.

    An LLM-written brief is stored, so asking again for the same company returns
    it for free (`cached: true`). It is rewritten automatically when the stored
    figures, the brief config or the prompt change, or on `refresh=true`. The
    token counts show what writing it cost.
    """
    result = await brief_service.generate_brief(db, embedder, llm, ticker, refresh)
    return to_brief_response(result)


def to_brief_response(result: brief_service.BriefResult) -> BriefResponse:
    return BriefResponse(
        ticker=result.company.ticker,
        accession_number=result.filing.accession_number,
        filing_date=result.filing.filing_date,
        generator=result.generator,
        disclaimer=result.disclaimer,
        data_notice=result.data_notice,
        cached=result.cached,
        generated_at=result.generated_at,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        sections=[
            BriefSectionOut(
                id=s.id,
                title=s.title,
                status=s.status,
                items=[
                    BriefItemOut(
                        text=i.text,
                        # Citation is a dataclass, CitationOut a Pydantic model:
                        # same field names, so model_validate(..., from_attributes=True)
                        # copies one into the other.
                        citations=[
                            CitationOut.model_validate(c, from_attributes=True) for c in i.citations
                        ],
                    )
                    for i in s.items
                ],
                reason=s.reason,
                gaps=s.gaps,
                dropped_claims=s.dropped_claims,
            )
            for s in result.sections
        ],
    )


@router.get("/{ticker}/profile")
def get_profile(
    ticker: str,
    db: Session = Depends(get_db),
    embedder: EmbeddingProvider = Depends(get_embedding_provider),
    llm: LlmClient | None = Depends(get_llm_client),
) -> ProfileStatus:
    """Is this company's brief already stored, and if not, what would building it involve?

    Free: it never calls the model and never writes. A stored brief that is still valid (same
    filing, figures, config, prompt and model) comes back in `brief`. Otherwise `steps_needed`
    lists what a build would do and `estimated_*_tokens` what the model would cost, so a person
    can decide before spending anything.
    """
    inspection = profile_service.inspect_for_status(db, ticker)
    company = inspection.company
    stored = profile_service.find_stored(db, embedder, llm, ticker)
    if stored is not None:
        return ProfileStatus(
            ticker=company.ticker,
            name=company.name,
            state="stored",
            brief=to_brief_response(stored),
            steps_needed=[],
            generator=stored.generator,
            estimated_input_tokens=0,
            estimated_output_tokens=0,
        )
    tokens_in, tokens_out = profile_service.estimate_brief_tokens(db) if llm else (0, 0)
    return ProfileStatus(
        ticker=company.ticker,
        name=company.name,
        state="missing",
        brief=None,
        steps_needed=profile_service.steps_needed(inspection),
        generator="extractive" if llm is None else llm.name,
        estimated_input_tokens=tokens_in,
        estimated_output_tokens=tokens_out,
    )


@router.post("/{ticker}/profile")
async def build_profile(
    ticker: str,
    db: Session = Depends(get_db),
    market: MarketDataProvider = Depends(get_market_data_provider),
    sec_client: SecFilingClient = Depends(get_sec_client),
    embedder: EmbeddingProvider = Depends(get_embedding_provider),
    llm: LlmClient | None = Depends(get_llm_client),
) -> ProfileBuilt:
    """Return the company's brief, doing whatever is missing first: screen it, download the 10-K,
    fetch the figures, write the brief. A valid stored brief comes back immediately (`steps_run`
    empty, no model call). The only step that costs model tokens is writing the brief.

    The same work as asking the agent to "brief me on X", without the agent's own model calls.
    """
    result, steps_run = await profile_service.build_profile(
        db, market, sec_client, embedder, llm, ticker
    )
    return ProfileBuilt(steps_run=steps_run, brief=to_brief_response(result))


@router.get("/{ticker}/financials")
def get_financials(ticker: str, db: Session = Depends(get_db)) -> FinancialsResponse:
    """The stored XBRL numbers for the company's latest ingested 10-K."""
    return _financials_response(financials_service.get_financials(db, ticker), None)
