# Learning log

One section per slice: what was added, a reading order, the Python/FastAPI
concepts it introduces, and where it differs from Java/C#.

## Slice 0 — skeleton, Docker Compose, health endpoint, DB + first migration, CI

### What was added

- `app/` package: config, DB engine/session wiring, structured-ish logging
  setup, a `/health` endpoint that round-trips the database.
- `alembic/` wiring plus one migration that enables the `pgvector` Postgres
  extension (no ORM models yet — those start in Slice 1).
- `docker-compose.yml` (api + Postgres/pgvector) and a `Dockerfile`.
- `tests/test_health.py`, run against a real Postgres both locally and in
  CI (`.github/workflows/ci.yml`: ruff → mypy → alembic upgrade → pytest).

### Reading order

1. `app/config.py` — how settings get loaded and validated
2. `app/db/base.py` and `app/db/session.py` — engine, session factory, the
   `get_db` dependency
3. `app/routers/health.py` — the one endpoint, using that dependency
4. `app/main.py` — how the endpoint gets wired into the app
5. `alembic/env.py` and `alembic/versions/0001_enable_pgvector.py` — how a
   migration runs and what this first one does
6. `tests/test_health.py` — what "it works" means here
7. `docker-compose.yml` → `Dockerfile` → `.github/workflows/ci.yml` — same
   app, three ways of running it

### Concepts introduced

- **`pydantic-settings` for config** (`app/config.py`): a typed class
  validates environment variables at startup instead of `os.environ.get`
  calls scattered through the code — closest analogue is
  `@ConfigurationProperties` (Spring) or `IOptions<T>` (ASP.NET).
- **`Depends` for dependency injection** (`app/routers/health.py`): FastAPI
  resolves a function parameter by calling another function and injecting
  its result, resolved per-parameter rather than per-class. No DI
  container or `@Autowired` — it's just function composition.
- **Generator-as-context-manager** (`app/db/session.py`): `get_db` is a
  generator function; the code after `yield` runs as teardown. This is
  Python's idiomatic stand-in for a `using` block or try/finally you'd
  otherwise write at every call site.
- **The app factory pattern** (`app/main.py`): `create_app()` builds a
  fresh `FastAPI` instance explicitly. Spring Boot does this implicitly via
  component scanning; here every router has to be `include_router`-ed by
  hand, which is more verbose but also means there's never a "wait, where
  did this get registered" moment.
- **Docker service-name vs. host networking**: inside `docker-compose.yml`,
  the api container reaches Postgres at hostname `db`; from your own
  machine (running `pytest`/`alembic` outside Docker) that name doesn't
  resolve, so you talk to `localhost:5432` instead, the port Compose
  published. See the README's "Running outside Docker" section. The
  nearest analogue is switching between a `docker-compose` network alias
  and `application-local.yml`/profile-specific config in Spring.

### Shortcuts taken (intentionally, for now)

- `/health` has no try/except around the DB call — a down DB currently
  surfaces as a raw FastAPI 500. A global exception handler with a
  structured error response lands in Slice 1, once there's a second
  endpoint to justify the pattern.
- Logging is `logging.basicConfig` with a plain text format, not
  structured JSON. Revisit once there's a real request flow (Slice 1)
  worth adding correlation ids to.
