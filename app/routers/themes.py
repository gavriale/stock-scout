from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.market_data import MarketDataProvider, get_market_data_provider
from app.core.exceptions import ThemeNotFoundError
from app.core.pagination import Page, PaginationParams, pagination_params
from app.core.security import require_api_key
from app.db.session import get_db
from app.repositories import screen_repo, theme_repo
from app.schemas.screen import LatestScreenResponse, LatestScreenResultOut, ScreenResponse
from app.schemas.theme import ThemeOut
from app.services.screening_service import run_screen, to_screen_result_out

# Every route on this router requires the API key -- applied once here
# rather than repeated as Depends(require_api_key) on each route.
router = APIRouter(prefix="/themes", tags=["themes"], dependencies=[Depends(require_api_key)])


@router.get("")
def list_themes(
    pagination: PaginationParams = Depends(pagination_params),
    db: Session = Depends(get_db),
) -> Page[ThemeOut]:
    themes, total = theme_repo.list_themes(db, limit=pagination.limit, offset=pagination.offset)
    return Page[ThemeOut](
        items=[ThemeOut.model_validate(t) for t in themes],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post("/{theme_slug}/screen")
async def screen_theme(
    theme_slug: str,
    db: Session = Depends(get_db),
    provider: MarketDataProvider = Depends(get_market_data_provider),
) -> ScreenResponse:
    """Run the theme's screen now: fetch (or reuse cached) fundamentals for
    every seeded company, score each one, persist the results, return them.
    """
    result = await run_screen(db, provider, theme_slug)
    return ScreenResponse(
        theme=result.theme_name,
        cutoff=result.cutoff,
        scoring_config_version=result.scoring_config_version,
        results=to_screen_result_out(result.outcomes),
    )


@router.get("/{theme_slug}/screen/latest")
async def get_latest_screen(theme_slug: str, db: Session = Depends(get_db)) -> LatestScreenResponse:
    """Most recently persisted screen results, without re-running one."""
    theme = await run_in_threadpool(theme_repo.get_by_slug, db, theme_slug)
    if theme is None:
        raise ThemeNotFoundError(f"Theme '{theme_slug}' is not seeded yet")

    rows = await run_in_threadpool(screen_repo.get_latest_results, db, theme.id)
    return LatestScreenResponse(
        theme=theme.name,
        results=[
            LatestScreenResultOut(
                ticker=company.ticker,
                name=company.name,
                score=result.score,
                status=result.status,
                reasons=result.reasons,
                computed_at=result.computed_at,
            )
            for result, company in rows
        ],
    )
