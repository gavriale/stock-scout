from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.exceptions import AppError


async def app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Registered once in app/main.py via `add_exception_handler`. Every
    AppError (ThemeNotFoundError, UnauthorizedError, UpstreamProviderError,
    ...) gets turned into the same structured shape, instead of each route
    building its own error response ad hoc.

    Parameter typed as the base `Exception` -- that's the signature
    Starlette's `add_exception_handler` requires -- even though we only
    ever register this for `AppError`. The assert documents (and lets
    mypy verify) that narrowing.
    """
    assert isinstance(exc, AppError)
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"type": type(exc).__name__, "message": exc.message}},
    )
