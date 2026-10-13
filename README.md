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

**Status: Slice 1** — Nuclear Energy theme: a curated 8-company seed
universe, a configurable scoring model (fundamentals -> 0-100 score +
human-readable reasons), and a screening endpoint.

## Quickstart

```bash
cp .env.example .env
docker compose up --build
docker compose exec api alembic upgrade head
docker compose exec api python -m app.scripts.seed_universe

curl http://localhost:8000/health

curl -X POST -H "X-API-Key: dev-local-key" \
  http://localhost:8000/themes/nuclear-energy/screen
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
  (8 names, `data/universe/nuclear_energy_seed.csv`) with cached
  fundamentals snapshots; the full universe stays as seeded/static data
  until a paid tier or a batch refresh job is added. This isn't
  theoretical: building this slice, the shared Alpha Vantage connector hit
  its free-tier rate limit on the first batch of calls.
- **Postgres + pgvector, not a separate vector DB.** One database for both
  relational data and embeddings keeps ops simple (one connection pool, one
  backup story, one migration tool) at the cost of some vector-search
  features a dedicated vector DB would have. Revisit if/when embedding
  volume or query patterns outgrow pgvector — not expected at this
  project's scale.
- **Keyword-tagging signal uses the market data provider's company
  description, not the 10-K Business section.** The brief's Stage 1 (seed
  list + keyword scoring) runs before Stage 2 (10-K ingestion, Slice 3), so
  the 10-K text doesn't exist yet when tagging happens. Alpha Vantage's
  `OVERVIEW` endpoint (and the fixture provider, for local dev) already
  returns a company description, which is enough to demonstrate the
  two-signal design now; nothing about the approach changes once Slice 3
  adds real filing text as an additional/better source.
- **`FixtureMarketDataProvider` is synthetic test data, not a real-data
  cache.** The brief calls it a "fake/fixture provider," and that's what it
  is — illustrative numbers (profitable vs. not, fast vs. slow growth),
  not real reported financials frozen in time. The *actual* caching layer
  for real data is `fundamentals_snapshot` + `Settings.fundamentals_
  cache_ttl_hours`, which only matters once `MARKET_DATA_PROVIDER=
  alpha_vantage` is live.

## Tech stack

Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2.0 · Alembic · Postgres +
pgvector · Docker Compose · pytest · Ruff · mypy · GitHub Actions.
