from fastapi import Header

from app.config import settings
from app.core.exceptions import UnauthorizedError


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Depends()-based guard for the `X-API-Key` header.

    `Header(default=None)`, not `Header(...)`: a required Header makes
    FastAPI reject a missing one with its own generic 422 validation error
    before this function ever runs. Making it optional here and checking
    for None ourselves means "missing" and "wrong" both go through
    UnauthorizedError, so callers always get our one structured 401 shape.

    Attached per-router via `APIRouter(dependencies=[Depends(require_api_key)])`
    rather than per-route, so every route on that router is protected by
    construction -- you'd have to opt out explicitly, not forget to opt in.
    Comparable to a Spring Security filter chain rule or an ASP.NET
    `[Authorize]` applied at the controller level.
    """
    if x_api_key != settings.api_key:
        raise UnauthorizedError("Invalid or missing X-API-Key header")
