"""Show a company's brief, building it only if it is not already stored.

This is the same work the agent does when asked to "brief me on X" (screen, download the 10-K,
fetch the figures, write the brief), but as plain code. The agent spends model tokens to decide
each step; here the steps are fixed, so the only model cost is the brief itself, and a stored brief
costs nothing at all.
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.embeddings import EmbeddingProvider
from app.clients.llm import LlmClient
from app.clients.market_data import MarketDataProvider
from app.clients.sec import SecFilingClient
from app.config import settings
from app.core.exceptions import AppError, CompanyNotActiveError, CompanyNotFoundError
from app.models.company import Company
from app.repositories import (
    brief_repo,
    company_repo,
    fact_repo,
    filing_repo,
    screen_repo,
    theme_repo,
)
from app.schemas.profile import CompanyListItem, ProfileStep
from app.services import brief_service, filing_service, financials_service, screening_service
from app.services.brief_service import BriefResult
from app.services.config_loader import load_scoring_config

_STEP_TEXT = {
    "screen": "Score the company against its theme to confirm it passes the screen.",
    "filing": "Download the latest 10-K from the SEC and store its text.",
    "financials": "Fetch the structured figures (revenue, cash, debt and so on) from the SEC.",
    "brief": "Have the model write the cited brief.",
}


def _step(code: str) -> ProfileStep:
    return ProfileStep(code=code, text=_STEP_TEXT[code])


@dataclass
class _Inspection:
    company: Company
    active: bool
    has_filing: bool
    has_facts: bool


def _inspect(db: Session, ticker: str) -> _Inspection:
    company = company_repo.get_by_ticker(db, ticker)
    if company is None:
        raise CompanyNotFoundError(f"Unknown ticker '{ticker.upper()}' -- is it in the seed lists?")
    filing = filing_repo.get_latest_for_company(db, company.id)
    return _Inspection(
        company=company,
        active=screen_repo.is_company_active(db, company.id),
        has_filing=filing is not None,
        has_facts=filing is not None and bool(fact_repo.get_for_filing(db, filing.id)),
    )


def find_stored(
    db: Session, embedder: EmbeddingProvider, llm: LlmClient | None, ticker: str
) -> BriefResult | None:
    """A still-valid stored brief, or None for any reason there is not one (no filing yet, the
    inputs changed since it was written, the extractive mode that stores nothing)."""
    try:
        return brief_service.find_stored_brief(db, embedder, llm, ticker)
    except AppError:
        return None


def steps_needed(inspection: _Inspection) -> list[ProfileStep]:
    """What is missing, in the order it has to happen. The brief step is always last."""
    steps = []
    if not inspection.active:
        steps.append(_step("screen"))
    if not inspection.has_filing:
        steps.append(_step("filing"))
    if not inspection.has_facts:
        steps.append(_step("financials"))
    steps.append(_step("brief"))
    return steps


def estimate_brief_tokens(db: Session) -> tuple[int, int]:
    """(input, output) tokens a brief costs: the average of the ones already written, else the
    configured default (measured on Planet Labs' first Claude brief)."""
    average = brief_repo.average_tokens(db)
    if average is not None:
        return average
    return settings.brief_estimate_input_tokens, settings.brief_estimate_output_tokens


def inspect_for_status(db: Session, ticker: str) -> _Inspection:
    return _inspect(db, ticker)


async def build_profile(
    db: Session,
    market: MarketDataProvider,
    sec: SecFilingClient,
    embedder: EmbeddingProvider,
    llm: LlmClient | None,
    ticker: str,
) -> tuple[BriefResult, list[ProfileStep]]:
    """Run whatever is missing, then return the brief. A valid stored brief makes this return
    immediately with no steps run and no model call."""
    steps_run: list[ProfileStep] = []
    inspection = await run_in_threadpool(_inspect, db, ticker)

    if not inspection.active:
        await _screen_until_active(db, market, inspection.company)
        steps_run.append(_step("screen"))
    if not inspection.has_filing:
        await filing_service.ingest_latest_10k(db, sec, embedder, ticker)
        steps_run.append(_step("filing"))
    if not inspection.has_facts:
        await financials_service.ingest_financials(db, sec, ticker)
        steps_run.append(_step("financials"))

    result = await brief_service.generate_brief(db, embedder, llm, ticker)
    if not result.cached:
        steps_run.append(_step("brief"))
    return result, steps_run


async def _screen_until_active(db: Session, market: MarketDataProvider, company: Company) -> None:
    """Screen the company's themes, one after another, until one passes it."""
    themes = await run_in_threadpool(theme_repo.get_themes_for_company, db, company.id)
    for theme in themes:
        await screening_service.run_screen(db, market, theme.slug)
        if await run_in_threadpool(screen_repo.is_company_active, db, company.id):
            return
    best = await run_in_threadpool(_best_score, db, company.id)
    cutoff = load_scoring_config().cutoff
    detail = f"best score {best:.1f}, cutoff {cutoff:g}" if best is not None else "never scored"
    raise CompanyNotActiveError(
        f"{company.ticker} did not pass the screen ({detail}), so no brief is built for it."
    )


def _best_score(db: Session, company_id: int) -> float | None:
    rows = screen_repo.get_latest_for_company(db, company_id)
    return max((result.score for result, _ in rows), default=None)


def list_companies(
    db: Session, embedder: EmbeddingProvider, llm: LlmClient | None
) -> list[CompanyListItem]:
    """Every company the app knows, with whether showing its brief is free."""
    return [
        CompanyListItem(
            ticker=company.ticker,
            name=company.name,
            themes=themes,
            brief_stored=find_stored(db, embedder, llm, company.ticker) is not None,
        )
        for company, themes in company_repo.list_with_themes(db)
    ]
