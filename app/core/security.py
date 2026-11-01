from fastapi import Security
from fastapi.security import APIKeyHeader

from app.config import settings
from app.core.exceptions import UnauthorizedError

# Declares an "API key in a header" security scheme. Two effects: FastAPI reads
# the header for us, and Swagger UI (/docs) shows one Authorize button where you
# type the key once, instead of an X-API-Key box on every endpoint.
# `auto_error=False` keeps the check below in charge of the failure response.
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(x_api_key: str | None = Security(api_key_header)) -> None:
    """Depends()-based guard for the `X-API-Key` header.

    `auto_error=False` on the scheme (and so a `None` default here), not the
    built-in error: a missing header would otherwise get FastAPI's own generic
    response before this function runs. Checking for None ourselves means
    "missing" and "wrong" both go through UnauthorizedError, so callers always
    get our one structured 401 shape.

    Attached per-router via `APIRouter(dependencies=[Depends(require_api_key)])`
    rather than per-route, so every route on that router is protected by
    construction -- you'd have to opt out explicitly, not forget to opt in.
    Comparable to a Spring Security filter chain rule or an ASP.NET
    `[Authorize]` applied at the controller level.
    """
    if x_api_key != settings.api_key:
        raise UnauthorizedError("Invalid or missing X-API-Key header")
