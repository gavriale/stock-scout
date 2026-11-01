from fastapi import FastAPI

from app.config import settings
from app.core.error_handlers import app_error_handler
from app.core.exceptions import AppError
from app.core.logging import configure_logging
from app.routers import agent, companies, health, themes

configure_logging(settings.log_level)


def create_app() -> FastAPI:
    """App factory: build and wire a fresh FastAPI instance.

    Explicit here rather than implicit the way Spring Boot
    auto-configures a WebApplicationContext from @ComponentScan -- in
    FastAPI, every router you want live has to be included by hand below.
    A factory function (vs. a bare module-level `app = FastAPI()` with
    routers attached top-to-bottom) also makes it possible to build
    separate app instances in tests with different config/overrides.
    """
    fastapi_app = FastAPI(title=settings.app_name)
    fastapi_app.include_router(health.router)
    fastapi_app.include_router(themes.router)
    fastapi_app.include_router(companies.router)
    fastapi_app.include_router(agent.router)
    fastapi_app.add_exception_handler(AppError, app_error_handler)
    return fastapi_app


# The object uvicorn actually serves; "app.main:app" in the run command
# below points at this module-level name.
app = create_app()
