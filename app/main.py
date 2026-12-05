from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.core.error_handlers import app_error_handler
from app.core.exceptions import AppError
from app.core.logging import configure_logging
from app.routers import agent, companies, health, themes, valuation_jobs, valuations
from app.services.job_audit import audit_lifespan

configure_logging(settings.log_level)

# Where `npm run build` in frontend/ puts the web page. Absent when it has not been built.
UI_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"


def create_app(ui_dir: Path = UI_DIR) -> FastAPI:
    """App factory: build and wire a fresh FastAPI instance.

    Explicit here rather than implicit the way Spring Boot
    auto-configures a WebApplicationContext from @ComponentScan -- in
    FastAPI, every router you want live has to be included by hand below.
    A factory function (vs. a bare module-level `app = FastAPI()` with
    routers attached top-to-bottom) also makes it possible to build
    separate app instances in tests with different config/overrides.
    """
    fastapi_app = FastAPI(title=settings.app_name, lifespan=audit_lifespan)
    fastapi_app.include_router(health.router)
    fastapi_app.include_router(themes.router)
    fastapi_app.include_router(companies.router)
    fastapi_app.include_router(agent.router)
    fastapi_app.include_router(valuation_jobs.router)
    fastapi_app.include_router(valuations.router)
    fastapi_app.add_exception_handler(AppError, app_error_handler)
    if ui_dir.is_dir():
        # The page is plain static files (index.html plus scripts), so it needs no API key to
        # load; every call it makes to the API still sends the key. `html=True` serves
        # index.html for /ui/.
        fastapi_app.mount("/ui", StaticFiles(directory=ui_dir, html=True), name="ui")
    return fastapi_app


# The object uvicorn actually serves; "app.main:app" in the run command
# below points at this module-level name.
app = create_app()
