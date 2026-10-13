# Small-Cap Theme Scout

An agent-driven tool that screens small/mid-cap US stocks (Russell 2000
universe) across a handful of themes (AI, Quantum Computing, Nuclear
Energy, Silicon Photonics, Robotics, Space), deep-dives survivors via their
10-K filings, and reports a hot/cold reading per theme.

> **Not investment advice.** This tool produces research leads from public
> filings and market data. It does not recommend buying or selling
> anything, and its output can be wrong or incomplete.

Built as a teaching project, in vertical slices — see `kickoff_prompt.md`
for the full brief and `docs/LEARNING.md` for a per-slice reading guide.

**Status: Slice 0** — skeleton, Docker Compose, a DB-backed health
endpoint, the first Alembic migration, CI.

## Quickstart

```bash
cp .env.example .env
docker compose up --build
docker compose exec api alembic upgrade head
curl http://localhost:8000/health
```

## Running outside Docker

`.env` ships with `DATABASE_URL` pointing at host `db` — the Docker
Compose *service name*, resolvable only from inside the compose network.
Running `pytest` or `alembic` from your own machine instead of inside a
container, the API container's hostname isn't visible to your host's
network, but the port is (compose publishes the db's 5432 to
`localhost:5432`). Point at that instead:

```bash
# bash
DATABASE_URL=postgresql+psycopg://stockscout:changeme@localhost:5432/stockscout pytest

# PowerShell
$env:DATABASE_URL = "postgresql+psycopg://stockscout:changeme@localhost:5432/stockscout"
pytest
```

## Key decisions

- **Sync DB layer, async HTTP clients.** SQLAlchemy sessions are plain
  sync `Session`s throughout. Outbound calls to SEC EDGAR, the market data
  provider, and the LLM are async (`httpx.AsyncClient`), since those are
  the calls actually worth not blocking on.
- **pip + `requirements.txt`, not `uv`.** Plain `pip install -r
  requirements.txt` is the most standard, transparent option for someone
  new to Python tooling — one well-known tool instead of two. Worth
  revisiting once the basics are comfortable (see `docs/IDEAS.md`).
- **Free-tier data scope.** Most free-tier fundamentals APIs rate-limit
  hard and often require several calls per company to assemble D/E,
  revenue growth, and cash burn. Fetching that live for the full ~2,000
  name Russell 2000 universe isn't viable on a free tier. Slice 1 scopes
  the *live-fetched* universe down to the Nuclear Energy theme's seed list
  (a couple dozen names) with cached fundamentals snapshots; the full
  universe stays as seeded/static data until a paid tier or a batch
  refresh job is added.
- **Postgres + pgvector, not a separate vector DB.** One database for both
  relational data and embeddings keeps ops simple (one connection pool, one
  backup story, one migration tool) at the cost of some vector-search
  features a dedicated vector DB would have. Revisit if/when embedding
  volume or query patterns outgrow pgvector — not expected at this
  project's scale.

## Tech stack

Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2.0 · Alembic · Postgres +
pgvector · Docker Compose · pytest · Ruff · mypy · GitHub Actions.
