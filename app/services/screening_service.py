import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.market_data.base import CompanyFundamentals, MarketDataProvider
from app.config import settings
from app.core.exceptions import ThemeNotFoundError, UpstreamProviderError
from app.models.company import Company
from app.repositories import company_repo, fundamentals_repo, screen_repo, theme_repo
from app.schemas.screen import ScreenResultOut
from app.services.config_loader import load_scoring_config, load_theme_config
from app.services.config_models import ScoringComponentConfig, ScoringConfig
from app.services.tagging_service import extract_matched_keywords


@dataclass
class ScoreOutcome:
    score: float
    status: str
    reasons: list[str]


@dataclass
class ScreenRunResult:
    theme_name: str
    cutoff: float
    scoring_config_version: str
    outcomes: list[tuple[Company, ScoreOutcome]]


def _normalize(value: float | None, good: float, poor: float) -> float:
    """Linear map to 0-100: `good` -> 100, `poor` -> 0, clipped outside that
    range. Works whichever direction is "better" -- pass good < poor for a
    metric where lower is better (P/E, debt-to-equity), good > poor
    otherwise (revenue growth, margin). None always means "can't credit
    this," never "assume the best": score 0.
    """
    if value is None:
        return 0.0
    span = good - poor
    if span == 0:
        return 100.0
    raw = (value - poor) / span * 100
    return max(0.0, min(100.0, raw))


def _score_pe_ratio(value: Decimal | None, cfg: ScoringComponentConfig) -> float:
    # A P/E of 0 or below isn't meaningful (most providers report "None" for
    # unprofitable companies, but guard the rare literal negative value too)
    # -- treat it the same as missing, not as a great score.
    if value is None or value <= 0:
        return 0.0
    return _normalize(float(value), cfg.good, cfg.poor)


def _score_simple(value: Decimal | None, cfg: ScoringComponentConfig) -> float:
    if value is None:
        return 0.0
    return _normalize(float(value), cfg.good, cfg.poor)


def _score_debt(value: Decimal | None, cfg: ScoringComponentConfig) -> float:
    # Lower debt-to-equity is better, so a NEGATIVE ratio would score as the best of all. It means
    # negative equity (liabilities exceed assets), the opposite of a healthy balance sheet.
    if value is not None and value < 0:
        return 0.0
    return _score_simple(value, cfg)


def _score_cash_runway(
    cash: Decimal | None, cash_burn_quarterly: Decimal | None, cfg: ScoringComponentConfig
) -> float:
    if cash_burn_quarterly is None or cash_burn_quarterly <= 0:
        return 100.0  # cash-flow positive: no runway risk to score
    if cash is None:
        return 0.0
    runway_quarters = float(cash) / float(cash_burn_quarterly)
    return _normalize(runway_quarters, cfg.good, cfg.poor)


def _reason_pe(value: Decimal | None, score: float) -> str:
    if value is None or value <= 0:
        return "P/E: not meaningful (unprofitable) -- 0/100"
    return f"P/E {float(value):.1f} -- {score:.0f}/100"


def _reason_growth(value: Decimal | None, score: float) -> str:
    if value is None:
        return "revenue growth YoY: unknown -- 0/100"
    return f"revenue growth {float(value) * 100:.0f}% YoY -- {score:.0f}/100"


def _reason_margin(value: Decimal | None, score: float) -> str:
    if value is None:
        return "gross margin: unknown -- 0/100"
    return f"gross margin {float(value) * 100:.0f}% -- {score:.0f}/100"


def _reason_debt(value: Decimal | None, score: float) -> str:
    if value is None:
        return "debt-to-equity: unknown -- 0/100"
    if value < 0:
        return f"debt-to-equity {float(value):.2f}: negative equity (debts exceed assets) -- 0/100"
    return f"debt-to-equity {float(value):.2f} -- {score:.0f}/100"


def _reason_runway(cash: Decimal | None, burn: Decimal | None, score: float) -> str:
    if burn is None or burn <= 0:
        return "cash flow positive -- no burn, 100/100"
    if cash is None:
        return "cash runway: unknown (no cash figure) -- 0/100"
    quarters = float(cash) / float(burn)
    return f"cash runway ~{quarters:.1f} quarters at current burn -- {score:.0f}/100"


def score_company(fundamentals: CompanyFundamentals, config: ScoringConfig) -> ScoreOutcome:
    """The configurable scoring model: five normalized components, combined
    by their configured weights. Pure function -- no DB, no network -- so
    it's directly unit-testable (see tests/unit/test_screening_service.py).
    """
    c = config.components
    pe_score = _score_pe_ratio(fundamentals.pe_ratio, c["pe_ratio"])
    growth_score = _score_simple(fundamentals.revenue_growth_yoy, c["revenue_growth_yoy"])
    margin_score = _score_simple(fundamentals.gross_margin, c["gross_margin"])
    debt_score = _score_debt(fundamentals.debt_to_equity, c["debt_to_equity"])
    runway_score = _score_cash_runway(
        fundamentals.cash, fundamentals.cash_burn_quarterly, c["cash_runway_quarters"]
    )

    weighted = (
        pe_score * c["pe_ratio"].weight
        + growth_score * c["revenue_growth_yoy"].weight
        + margin_score * c["gross_margin"].weight
        + debt_score * c["debt_to_equity"].weight
        + runway_score * c["cash_runway_quarters"].weight
    )

    reasons = [
        _reason_pe(fundamentals.pe_ratio, pe_score),
        _reason_growth(fundamentals.revenue_growth_yoy, growth_score),
        _reason_margin(fundamentals.gross_margin, margin_score),
        _reason_debt(fundamentals.debt_to_equity, debt_score),
        _reason_runway(fundamentals.cash, fundamentals.cash_burn_quarterly, runway_score),
    ]

    score = round(weighted, 1)
    status = "active" if score >= config.cutoff else "rejected"
    return ScoreOutcome(score=score, status=status, reasons=reasons)


async def _load_fundamentals(
    db: Session, provider: MarketDataProvider, companies: list[Company]
) -> list[CompanyFundamentals]:
    """Fundamentals for every company, cache misses fetched concurrently.

    `asyncio.gather` is only used around the pure-network provider calls,
    never around anything touching `db` -- a SQLAlchemy Session isn't
    safe for concurrent use from multiple tasks/threads at once (an
    earlier version of this function learned that the hard way: gathering
    _get_fundamentals_cached() directly, DB writes and all, intermittently
    raised "Session is already flushing"). The cache read below is one
    batched query for every company (not a per-company loop -- that was
    an N+1 an earlier version had); snapshot writes for cache misses are
    still a sequential loop, for the same shared-Session reason.
    """
    not_before = datetime.now(UTC) - timedelta(hours=settings.fundamentals_cache_ttl_hours)

    company_ids = [c.id for c in companies]
    fresh_by_company_id = await run_in_threadpool(
        fundamentals_repo.get_fresh_snapshots, db, company_ids, not_before, provider.name
    )
    cached_rows = [fresh_by_company_id.get(c.id) for c in companies]

    misses = [
        (i, company)
        for i, (company, row) in enumerate(zip(companies, cached_rows, strict=True))
        if row is None
    ]
    # return_exceptions=True: one company's failure does not throw away the others' results
    # (a free key has a daily quota that can run out half-way through a theme).
    outcomes = await asyncio.gather(
        *(provider.get_fundamentals(c.ticker) for _, c in misses), return_exceptions=True
    )
    fetched_by_index: dict[int, CompanyFundamentals] = {}
    failed: list[tuple[str, UpstreamProviderError]] = []
    for (i, company), outcome in zip(misses, outcomes, strict=True):
        if isinstance(outcome, UpstreamProviderError):
            failed.append((company.ticker, outcome))
        elif isinstance(outcome, BaseException):
            raise outcome  # a bug, not a provider problem: do not hide it
        else:
            await run_in_threadpool(
                fundamentals_repo.create_snapshot, db, company.id, outcome, provider.name
            )
            fetched_by_index[i] = outcome
    if failed:
        # Keep what was fetched, so the next run asks the provider only for the missing ones.
        await run_in_threadpool(db.commit)
        names = ", ".join(ticker for ticker, _ in failed)
        raise UpstreamProviderError(
            f"Could not fetch fundamentals for {names}; the {len(fetched_by_index)} fetched are "
            f"saved and will be reused. Run the screen again later to retry the rest. "
            f"First error: {failed[0][1]}"
        )

    results: list[CompanyFundamentals] = []
    for i, (company, row) in enumerate(zip(companies, cached_rows, strict=True)):
        if row is not None:
            fundamentals = fundamentals_repo.snapshot_to_fundamentals(row)
            fundamentals.symbol = company.ticker
        else:
            fundamentals = fetched_by_index[i]
        results.append(fundamentals)
    return results


async def run_screen(db: Session, provider: MarketDataProvider, theme_slug: str) -> ScreenRunResult:
    """Orchestrates one theme's screen: load config, fetch (or reuse
    cached) fundamentals for every seeded company, score each one, update
    its keyword-match evidence, and persist everything.

    See `_load_fundamentals` for the concurrency story: cache-miss
    companies are fetched from the provider concurrently via
    `asyncio.gather`, which is where an async HTTP client (the real
    AlphaVantageMarketDataProvider) actually pays off over a blocking one.
    """
    theme_config = load_theme_config(theme_slug)
    scoring_config = load_scoring_config()

    theme = await run_in_threadpool(theme_repo.get_by_slug, db, theme_slug)
    if theme is None:
        raise ThemeNotFoundError(
            f"Theme '{theme_slug}' has no seeded companies yet -- run the seed script first"
        )

    companies = await run_in_threadpool(company_repo.get_companies_by_theme, db, theme.id)
    fundamentals_list = await _load_fundamentals(db, provider, companies)

    outcomes: list[tuple[Company, ScoreOutcome]] = []
    for company, fundamentals in zip(companies, fundamentals_list, strict=True):
        matched_keywords = extract_matched_keywords(fundamentals.description, theme_config.keywords)
        await run_in_threadpool(
            company_repo.update_tag_keywords,
            db,
            company_id=company.id,
            theme_id=theme.id,
            matched_keywords=matched_keywords,
        )

        outcome = score_company(fundamentals, scoring_config)
        outcomes.append((company, outcome))

        await run_in_threadpool(
            screen_repo.record_result,
            db,
            company_id=company.id,
            theme_id=theme.id,
            score=outcome.score,
            status=outcome.status,
            reasons=outcome.reasons,
            scoring_config_version=scoring_config.version,
        )

    await run_in_threadpool(db.commit)

    return ScreenRunResult(
        theme_name=theme_config.name,
        cutoff=scoring_config.cutoff,
        scoring_config_version=scoring_config.version,
        outcomes=outcomes,
    )


def to_screen_result_out(outcomes: list[tuple[Company, ScoreOutcome]]) -> list[ScreenResultOut]:
    return [
        ScreenResultOut(
            ticker=company.ticker,
            name=company.name,
            score=o.score,
            status=o.status,
            reasons=o.reasons,
        )
        for company, o in outcomes
    ]
