from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """Base class for all ORM models (added from Slice 1 onward).

    Every model will be `class Company(Base): ...`. SQLAlchemy collects
    their table definitions under Base.metadata, which Alembic reads to
    autogenerate migrations -- similar to how EF Core's DbContext or
    Hibernate's entity scan discovers your mapped classes.
    """


# pool_pre_ping: checks a pooled connection is still alive before handing it
# out, re-connecting if the DB dropped it. Comparable to HikariCP's
# connection-test-query / JDBC's testOnBorrow.
engine = create_engine(settings.database_url, pool_pre_ping=True)

# A factory for Session objects, not a session itself -- call SessionLocal()
# to get one. We use sync SQLAlchemy for the whole DB layer (decision: keep
# async only for outbound HTTP calls), so this is a plain blocking Session.
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
