from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(db: Session = Depends(get_db)) -> dict[str, str]:
    """Liveness/readiness check: confirms the API is up and can reach Postgres.

    `Depends(get_db)` is FastAPI's dependency injection -- the framework
    calls get_db(), hands this function the yielded Session, and closes it
    afterwards. Same idea as @Autowired/constructor injection in Spring or
    a constructor-injected DbContext in ASP.NET, but resolved per-parameter
    at the route function rather than per-class.

    No try/except here yet on purpose: if the DB is unreachable, this
    raises and FastAPI returns a 500. A global exception handler with a
    structured error response comes in Slice 1, once there's more than one
    endpoint to justify it.
    """
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
