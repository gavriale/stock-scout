from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.clients.embeddings import EmbeddingProvider, get_embedding_provider
from app.clients.llm import LlmClient, get_llm_client
from app.clients.market_data.prices import PriceProvider, get_price_provider
from app.clients.sec import SecFilingClient, get_sec_client
from app.core.exceptions import ValuationNotStoredError
from app.core.security import require_api_key
from app.db.session import get_db
from app.repositories import valuation_repo
from app.schemas.brief import BriefItemOut, BriefResponse, BriefSectionOut, CitationOut
from app.schemas.history import HistoryResponse
from app.schemas.valuation import ReportOut, StoredValuationOut, ValuationRequest
from app.services import (
    brief_service,
    history_service,
    valuation_service,
)
from app.services.report_markdown import render_markdown, shorten

router = APIRouter(prefix="/companies", tags=["companies"], dependencies=[Depends(require_api_key)])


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
