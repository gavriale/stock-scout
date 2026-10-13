from collections.abc import Generator

from sqlalchemy.orm import Session

from app.db.base import SessionLocal


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a request-scoped DB session.

    This is a generator, not a plain function: FastAPI runs everything
    before `yield` as setup and everything after it as teardown, once the
    request is done -- a `try/finally` you write once instead of a
    `using (var session = ...)` block you'd write at every call site in
    C#, or a try/finally wrapping every Spring @Transactional method body.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
