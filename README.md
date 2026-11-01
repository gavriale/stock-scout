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

**Status: Slice 4** — six themes (AI, Quantum Computing, Nuclear Energy,
Silicon Photonics, Robotics, Space), each a YAML config plus a curated seed
list, a configurable scoring model with a screening endpoint per theme, and
10-K ingestion: an `active` company's latest 10-K is fetched from SEC EDGAR,
split into sections, embedded locally and stored in pgvector, with a
semantic search endpoint over it. Slice 4 adds structured XBRL financials
and cited company briefs built from the stored filing.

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
  backup story, one migration tool, and a chunk joins to its filing and
  company in plain SQL) at the cost of some vector-search features a
  dedicated vector DB would have (e.g. built-in hybrid search, managed
  scaling). Chunks are indexed with HNSW (cosine), so search stays fast as
  the table grows. Revisit if/when embedding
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

- **Local embeddings, behind an interface.** `bge-small-en-v1.5` via
  sentence-transformers runs in-process: no API key, no per-call cost. The
  trade-offs: PyTorch makes the image and install large (the CPU-only build
  is used on Linux), the first use downloads ~130MB, and the vector size
  (384) is baked into the table, so a different-sized model needs a
  migration. Each filing records which model embedded it, and search
  refuses to compare vectors from different models. The default
  `EMBEDDING_PROVIDER=fake` is a deterministic word-hash stand-in for tests
  and quick local runs; set `local` for real semantic search.
- **SEC access follows EDGAR's fair-access policy.** A descriptive
  User-Agent with a contact address (`SEC_CONTACT_EMAIL`), at most 5
  requests/second (SEC's ceiling is 10), and every ingested filing cached by
  accession number so it is never downloaded twice. The real client is only
  used with `SEC_PROVIDER=edgar`; the default is an offline synthetic 10-K.
- **Section parsing is heuristic and reports what it can't find.** The
  parser keeps Items 1, 1A, 3, 7 and 7A (not the financial statements,
  which fundamentals already cover). Sections it can't find real content for
  are listed in the response as missing, never invented.

## Ingesting a 10-K

```bash
# 1. screen a theme first -- only companies that came out "active" can be ingested
curl -X POST -H "X-API-Key: dev-local-key" localhost:8000/themes/nuclear-energy/screen
# 2. ingest an active company's latest 10-K
curl -X POST -H "X-API-Key: dev-local-key" localhost:8000/companies/LEU/filings/ingest
# 3. search it
curl -H "X-API-Key: dev-local-key" \
  "localhost:8000/companies/LEU/filings/search?q=customer+concentration&limit=3"
```

With the default fixture settings this runs offline against a synthetic
filing. For real filings set `SEC_PROVIDER=edgar` and `SEC_CONTACT_EMAIL`
to an address you control; for real semantic search set
`EMBEDDING_PROVIDER=local`.

## Financial numbers (XBRL)

Numbers for the brief's balance-sheet section come from SEC's structured
XBRL data, not from the 10-K text (the parser flattens tables and skips the
financial statements on purpose):

```bash
# after the filing is ingested
curl -X POST -H "X-API-Key: dev-local-key" localhost:8000/companies/PL/financials/ingest
curl -H "X-API-Key: dev-local-key" localhost:8000/companies/PL/financials
```

Which metrics to take, and which XBRL tags may carry them, is config
(`config/financial_metrics.yaml`). A metric SEC has no matching tag for is
listed under `metrics_missing`, never estimated.

## Company briefs

```bash
# after the filing and its financials are ingested
curl -X POST -H "X-API-Key: dev-local-key" localhost:8000/companies/PL/brief
```

Returns five sections (business summary, revenue drivers, key risks,
balance-sheet health, changes vs. prior year). Every statement carries a
citation: a 10-K passage (Item, chunk) or an XBRL figure (tag, period). A
section the filing cannot support says `not_supported` and why; figures the
filing does not report are listed under `gaps`. The response includes the
research-lead disclaimer.

`BRIEF_PROVIDER` picks how the text is produced:

- `extractive` (default): **no LLM, no key.** Matching passages are quoted
  verbatim, numbers come from XBRL, year-on-year changes are computed in code.
- `fake`: canned LLM output for offline development.
- `claude`: the Anthropic API writes the sentences from the same sources (needs
  `ANTHROPIC_API_KEY`, a paid API key). Claims without a valid citation are
  dropped. Not yet run against the live API.

What goes in each section lives in `config/brief.yaml`.

### Measuring retrieval

```bash
python -m app.scripts.eval_retrieval --provider local --chunk-sizes 400 800 1500 3000
```

Scores how often the right passage ranks first on a synthetic 10-K (no database
needed). Results and what they mean are in `docs/RAG.md`.

## The agent

```bash
# the API is running and .env holds ANTHROPIC_API_KEY (a paid API key)
python -m app.agent "Which Nuclear Energy names pass the screen, and brief me on the best one?"
python -m app.agent.eval          # run the real model on data/eval/agent_questions.yaml
```

A LangChain/LangGraph agent that uses this service's endpoints as five tools
(list themes, screen a theme, get a company's score, ingest a 10-K, generate a
brief). It handles timeouts, retries with backoff, an unreachable or failing
service, garbled or empty results and runaway loops, and says so when a step
fails instead of inventing data. Every run is traced to `logs/agent/`. Details,
the testing layers and the first-live-run checklist are in `docs/AGENT.md`. It
has not yet run against the live model.

## Tech stack

Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2.0 · Alembic · Postgres +
pgvector · Docker Compose · pytest · Ruff · mypy · GitHub Actions.
