# Small-Cap Theme Scout

A service and an agent for researching small/mid-cap US stocks by investment
theme (AI, Quantum Computing, Nuclear Energy, Silicon Photonics, Robotics,
Space). It scores a seeded list of companies per theme, downloads the latest
10-K of the ones that pass, and produces a cited research brief from the
filing's text and SEC's structured financial data. A LangChain/LangGraph agent
can drive all of it from a plain-English question.

> **Not investment advice.** This tool produces research leads from public
> filings and market data. It does not recommend buying or selling anything, and
> its output can be wrong or incomplete. Verify every figure against the filing.

It is also a teaching project, built in vertical slices for a backend engineer
learning Python and agentic AI. The brief is in `kickoff_prompt.md`; the guide to
the code is in `docs/LEARNING.md`.

**Status:** Slices 0-4 and 6 are built, plus a retrieval evaluation. The heat
index (Slice 5) was dropped on purpose. By default everything runs offline on
synthetic data. The agent and the Claude brief writer have had one live run
against the real model, on that synthetic data only (see
[Known limitations](#known-limitations) and `docs/AGENT.md`).

## Contents

[Architecture](#architecture) · [Quickstart](#quickstart) · [Using it](#using-it) ·
[Configuration](#configuration) · [Key decisions](#key-decisions) ·
[Error handling](#error-handling) · [Safety](#safety) ·
[Known limitations](#known-limitations) · [Testing](#testing) · [Docs](#docs)

## Architecture

Routers take HTTP in, services hold the logic, repositories talk to Postgres, and
every outside call (market data, SEC, embeddings, LLM) goes through a small client
class so it can be swapped for a fake in tests.

```mermaid
flowchart LR
  user(["You (curl, /docs)"]) -->|"HTTP + X-API-Key"| routers
  agent["Agent CLI<br/>LangGraph + Claude"] -->|"HTTP + X-API-Key<br/>6 tools"| routers

  subgraph service["FastAPI service"]
    routers["Routers<br/>themes, companies, health"] --> services["Services<br/>screening, tagging, filing parser,<br/>chunker, XBRL facts, brief"]
    services --> repos["Repositories"]
    services --> clients["Clients<br/>(swappable, fakes for tests)"]
  end

  repos --> pg[("Postgres + pgvector")]
  clients --> market["Market data<br/>fixture / Alpha Vantage"]
  clients --> sec["SEC EDGAR<br/>10-K + XBRL facts"]
  clients --> emb["Embeddings<br/>fake / bge-small (local)"]
  clients -.->|"optional"| llm["Anthropic API<br/>brief writing"]
  agent -.->|"model calls"| llm2["Anthropic API<br/>agent model"]
```

**From a company to a brief.** Each step is its own endpoint, and the agent chains
them:

```mermaid
flowchart LR
  A["Screen a theme<br/>score 0-100, active or rejected"] --> B["Ingest the 10-K<br/>parse sections, chunk, embed, store"]
  B --> C["Ingest XBRL figures<br/>cash, debt, revenue, ..."]
  C --> D["Generate a brief<br/>search the filing + read the figures"]
  D --> E["Cited sections<br/>10-K passages and XBRL numbers"]
```

**The agent loop.** The model never runs anything; it asks, our code runs the tool
and answers (details in `docs/AGENT.md`).

```mermaid
sequenceDiagram
  participant U as You
  participant A as Agent (CLI)
  participant M as Claude
  participant S as Stock Scout API
  U->>A: question
  loop until it answers, or the step limit
    A->>M: conversation + tool definitions
    M-->>A: an answer, or a tool request
    A->>S: HTTP call for the requested tool
    S-->>A: JSON result, or an error to report
  end
  A-->>U: answer (+ a trace file of the run)
```

**Data model.** Appending a row per run keeps history; deleting a filing deletes
its chunks and figures (`ON DELETE CASCADE`).

```mermaid
erDiagram
  company ||--o{ company_theme_tag : "tagged to"
  theme ||--o{ company_theme_tag : "has"
  company ||--o{ fundamentals_snapshot : "cached"
  company ||--o{ screen_result : "scored"
  theme ||--o{ screen_result : "in"
  company ||--o{ filing : "files"
  filing ||--o{ filing_chunk : "split into"
  filing ||--o{ financial_fact : "reports"
  filing ||--o{ brief : "written from"

  company {
    int id
    string cik
    string ticker
    string name
  }
  theme {
    int id
    string slug
    string name
  }
  company_theme_tag {
    int company_id
    int theme_id
    string source
    float confidence
  }
  fundamentals_snapshot {
    int company_id
    datetime fetched_at
  }
  screen_result {
    int company_id
    int theme_id
    float score
    string status
    json reasons
  }
  filing {
    int id
    string accession_number
    string form_type
    date filing_date
    string embedding_model
  }
  filing_chunk {
    int filing_id
    string section_item
    int chunk_index
    string text
    vector embedding
  }
  financial_fact {
    int filing_id
    string metric
    string xbrl_tag
    date period_end
    decimal value
  }
  brief {
    int filing_id
    string generator
    string config_hash
    json sections
    int input_tokens
    int output_tokens
  }
```

## Quickstart

```bash
cp .env.example .env
docker compose up --build
docker compose exec api alembic upgrade head
docker compose exec api python -m app.scripts.seed_universe

curl http://localhost:8000/health
```

Interactive API docs are at <http://localhost:8000/docs>. With the defaults
(`MARKET_DATA_PROVIDER=fixture`, `SEC_PROVIDER=fixture`, `EMBEDDING_PROVIDER=fake`,
`BRIEF_PROVIDER=extractive`) everything runs offline, with no keys and no cost.

**Running `pytest` or `alembic` from your own machine** (not inside Docker): `.env`
points at host `db`, which only exists inside the compose network. Compose also
publishes Postgres on `localhost:5433`, so override the URL:

```bash
# bash
DATABASE_URL=postgresql+psycopg://stockscout:changeme@localhost:5433/stockscout pytest

# PowerShell
$env:DATABASE_URL = "postgresql+psycopg://stockscout:changeme@localhost:5433/stockscout"
pytest
```

## The web page

Open **http://localhost:8000/ui/** (after `docker compose up --build`). The layout is a left
sidebar (Dashboard, Briefs, Ask the agent, Settings) with a search box on top (Ctrl K jumps to a
company's brief). Put the API key in Settings once; it is kept in your browser.

- **Dashboard.** Companies tracked, how many pass the screen, how many briefs are stored, the
  highest scores, and a card per theme whose tickers open that company's brief.
- **Get a brief** (Briefs). Type or pick a ticker. A brief that is already stored opens at once and costs
  nothing. If none is stored, the page lists what building one involves (screen, download the
  10-K, fetch the figures, write the brief) and the model tokens it will use, and waits for you to
  click Build. Nothing is spent before that click. This path does not use the agent.
- **Ask the agent.** For open questions that need several steps. It spends model tokens on every
  request, even when the data is stored. The page is in
`frontend/` (React + TypeScript), and `docs/FRONTEND.md` explains how it fits together. While
working on it, `cd frontend && npm install && npm run dev` serves it on port 5173 and forwards
API calls to port 8000.

## Using it

Every endpoint except `/health` needs the header `X-API-Key` (default
`dev-local-key`).

| Endpoint | What it does |
|---|---|
| `GET /health` | Confirms the API is up and can reach Postgres. |
| `GET /themes` | The seeded themes (paginated). |
| `POST /themes/{slug}/screen` | Score every company in a theme now and store the results. |
| `GET /themes/{slug}/screen/latest` | The latest stored results, without re-running. |
| `GET /companies` | Every company with its themes and whether its brief is already stored. |
| `GET /companies/{ticker}/profile` | Free. Is a valid brief stored? If so, it is returned; if not, the steps a build needs and the expected tokens. |
| `POST /companies/{ticker}/profile` | Returns the brief, running whatever is missing first (screen, 10-K, figures, brief). A stored brief returns with no step run and no model call. |
| `GET /companies/{ticker}/score` | One company's latest result in each theme. |
| `POST /companies/{ticker}/filings/ingest` | Fetch, parse, chunk, embed and store the latest 10-K. Only for `active` companies. |
| `GET /companies/{ticker}/filings/search?q=` | Semantic search over the stored 10-K. |
| `POST /companies/{ticker}/financials/ingest` | Fetch SEC's structured (XBRL) figures: the annual ones from the stored 10-K, and those of the latest quarterly report (10-Q) filed after it. Fetches again on every call, so a newly filed quarter is picked up. |
| `GET /companies/{ticker}/financials` | The stored figures, each marked with the report it came from. |
| `POST /companies/{ticker}/brief` | A five-section cited brief. An LLM-written one is stored and reused; `?refresh=true` rewrites it. |
| `POST /agent/ask` | Ask the agent a question; it chooses and calls the tools above and returns its answer and every step. Costs tokens on each call. |

The whole flow for one company:

```bash
H="X-API-Key: dev-local-key"
curl -X POST -H "$H" localhost:8000/themes/nuclear-energy/screen
curl -X POST -H "$H" localhost:8000/companies/LEU/filings/ingest
curl -X POST -H "$H" localhost:8000/companies/LEU/financials/ingest
curl -X POST -H "$H" localhost:8000/companies/LEU/brief
```

**The brief** has five sections (business summary, revenue drivers, key risks,
balance-sheet health, changes vs. prior year). Every statement carries a citation:
a 10-K passage (Item, chunk) or an XBRL figure (tag, period). A section the filing
cannot support says `not_supported` and why; figures the filing does not report are
listed under `gaps`. `BRIEF_PROVIDER` picks how the text is produced: `extractive`
(default, no LLM, passages quoted word for word), `fake` (canned, for development)
or `claude` (the Anthropic API writes sentences from the same sources, and claims
without a valid citation are dropped). What each section contains is in
`config/brief.yaml`.

**Briefs written by an LLM cost money, so they are stored.** Asking again for the same
company returns the stored brief with `cached: true` and no model call. The response also
shows `input_tokens` and `output_tokens`, which is what writing it cost (a stored brief
keeps showing its original cost). A stored brief is replaced automatically when anything
it depends on changes: the stored financial figures, `config/brief.yaml`, the prompt, or
the model. `?refresh=true` forces a rewrite. The extractive mode is free and is never
stored.

Every brief also carries a `data_notice`: one sentence saying which reports its numbers
come from and how old they are, for example: *Annual figures: fiscal year ended
2025-12-31 (10-K filed 2026-02-11). Latest quarterly figures: Q2 10-Q for the period ended
2026-06-30, filed 2026-08-06.* The agent passes it on to the user.

**Current figures, not just last year's.** A 10-K is up to a year old by the time the next
one appears, so the figures also come from the latest quarterly report (10-Q). The brief
adds, all computed in code and each citing its sources: the balance sheet at the quarter
end against the last fiscal year end; the year to date against the same period a year
earlier; and trailing twelve months (last fiscal year + this year to date - the same
period last year). The newest lines come first. Only the quarterly *figures* are read,
not the 10-Q's text. To pick up a newly filed quarter, run the financials ingest again;
a stored LLM-written brief is then replaced automatically.

**The agent.** The easiest way is Swagger UI at <http://localhost:8000/docs>: click
**Authorize**, enter the API key once, then try `POST /agent/ask`. Or from a terminal
(the API running and `.env` holding `ANTHROPIC_API_KEY`, a paid API key):

```bash
python -m app.agent "Which Nuclear Energy names pass the screen, and brief me on the best one?"
python -m app.agent.eval        # check the real model's behaviour on data/eval/agent_questions.yaml
```

Details, the failure handling and the testing layers are in `docs/AGENT.md`.

**Measuring retrieval** (no database or key needed):

```bash
python -m app.scripts.eval_retrieval --provider local --chunk-sizes 400 800 1500 3000
```

Results and what they mean are in `docs/RAG.md`.

## Configuration

Settings come from environment variables or `.env` (`app/config.py`; every
variable is in `.env.example`). Anything that is a tuning choice rather than a
secret lives in YAML instead, so changing it is a data change, not a code change.

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | none (required) | Postgres connection string. |
| `TEST_DATABASE_URL` | derived from `DATABASE_URL` | Only for tests: the database they use. Its name must end in `_test`. |
| `API_KEY` | `dev-local-key` | Shared secret for the `X-API-Key` header. **Change it.** |
| `MARKET_DATA_PROVIDER` | `fixture` | `fixture` (synthetic), `alpha_vantage` (needs `ALPHA_VANTAGE_API_KEY`) or `yfinance` (no key; unofficial). |
| `SEC_PROVIDER` | `fixture` | `fixture` (synthetic 10-K) or `edgar` (needs `SEC_CONTACT_EMAIL`). |
| `EMBEDDING_PROVIDER` | `fake` | `fake` (word hashes) or `local` (real `bge-small`, ~130MB download). |
| `CHUNK_MAX_CHARS` | `1500` | Target maximum characters per stored chunk. |
| `BRIEF_PROVIDER` | `extractive` | `extractive`, `fake` or `claude`. |
| `ANTHROPIC_API_KEY`, `LLM_MODEL` | none, `claude-sonnet-5-5` | For `claude` briefs and the agent. |
| `AGENT_*` | see `.env.example` | API URL, step limit, retry and timeout settings, trace folder. |

| File | Controls |
|---|---|
| `data/themes/*.yaml`, `data/universe/*_seed.csv` | Themes: keywords and the seeded companies. Adding a theme adds two files. |
| `config/scoring.yaml` | The five score components: weights, good/poor thresholds, the cutoff. |
| `config/financial_metrics.yaml` | Which XBRL tags may carry each metric, and how quarterly periods are matched. |
| `config/brief.yaml` | Brief sections, their search queries, and the disclaimer text. |

## Key decisions

- **Sync database layer, async outbound HTTP.** SQLAlchemy sessions are plain sync
  `Session`s. Calls to SEC, the market data provider and the LLM are async
  (`httpx.AsyncClient`), since those are the calls worth not blocking on. Where an
  async route needs the database, the work runs in a worker thread.
- **`pip` and `requirements.txt`, not `uv`.** The most standard, transparent option
  for someone new to Python tooling. Worth revisiting (see `docs/IDEAS.md`).
- **Postgres + pgvector, not a separate vector database.** One database for
  relational data and embeddings means one connection pool, one backup story and
  one migration tool. A filing and its chunks are written and deleted in one
  transaction, and a chunk joins to its filing and company in plain SQL. The cost is
  fewer built-in retrieval features than a dedicated vector database (hybrid search,
  managed scaling). Chunks use an HNSW index (cosine). The full Russell 2000 would
  be roughly 600,000 chunks, under 1 GB of vectors; we would revisit with tens of
  millions of vectors, strict latency targets under heavy traffic, or a need for
  managed hybrid search. The longer reasoning is in `docs/RAG.md`.
- **Free-tier data scope.** Free fundamentals APIs rate-limit hard and need several
  calls per company. Alpha Vantage's free tier allows 25 requests/day and each
  company costs 3, so about 8 companies/day. The live universe is therefore the
  seeded lists (37 names across six themes), with fundamentals cached for
  `FUNDAMENTALS_CACHE_TTL_HOURS`. The full Russell 2000 is not fetched live.
- **Scoring model, not a pass/fail gate.** Many names in these themes are
  unprofitable, so a hard P/E rule would reject almost everyone. Five weighted
  components (all in config) give a 0-100 score with a reason per component.
  A missing input scores 0 for its component and says so; that is simple and
  transparent, though arguably harsh (`docs/YOUR_TURN.md` revisits it).
- **Text for narrative, XBRL for numbers.** The 10-K parser flattens tables and
  skips the financial statements on purpose, so figures come from SEC's structured
  XBRL data, which labels each number with its period and filing. That covers the
  latest 10-Q too, so the numbers are not stuck at the last fiscal year end.
- **Local embeddings behind an interface.** `bge-small-en-v1.5` runs in-process:
  no key, no per-call cost. The trade-offs are a large image (PyTorch), a first-use
  download, and a vector size (384) fixed in the table. Each filing records which
  model embedded it, and search refuses to compare across models.
- **An agent that is a client of the API.** It reaches the service over HTTP with
  its own key, so every tool call can time out or fail like any real client's.
- **SEC fair access.** A descriptive User-Agent with a contact address
  (`SEC_CONTACT_EMAIL`), at most 5 requests/second (SEC's ceiling is 10), and every
  filing cached by accession number so it is never downloaded twice.
- **The fixture providers are synthetic, not cached real data.** Illustrative
  numbers for development and tests. The real caching layer is
  `fundamentals_snapshot` plus the TTL setting.

## Error handling

Failures are returned in one shape and never papered over with guessed data.

```json
{"error": {"type": "FilingNotFoundError", "message": "No 10-K ingested for LEU yet -- POST /companies/LEU/filings/ingest first"}}
```

Errors are `AppError` subclasses (`app/core/exceptions.py`) turned into that JSON by
one global handler (`app/core/error_handlers.py`). Messages say what to do next.

| Status | Error | Meaning |
|---|---|---|
| 401 | `UnauthorizedError` | Missing or wrong `X-API-Key`. |
| 404 | `ThemeNotFoundError`, `CompanyNotFoundError`, `FilingNotFoundError` | Unknown theme or ticker, or no filing ingested yet. |
| 409 | `CompanyNotActiveError` | The company did not pass the screen, so no deep dive. |
| 409 | `EmbeddingModelMismatchError` | Stored vectors came from a different embedding model. |
| 422 | `FilingParseError` | A filing was downloaded but no recognisable sections were found. |
| 502 | `UpstreamProviderError` | SEC, the market data provider or the LLM failed or returned something unusable. |
| 503 | `LlmNotConfiguredError` | An LLM provider is selected but its key is missing. |

How specific failures are handled:

- **Outside services:** an outage, a rate limit or a bad reply from SEC, Alpha
  Vantage or Anthropic becomes a 502 with the reason. The service does not retry.
  The agent's HTTP client does (below).
- **Missing data stays missing:** a section the parser cannot find is listed in
  `sections_missing`; an XBRL metric with no tag is in `metrics_missing`; a brief
  section with nothing to say is `not_supported`; unreported figures are `gaps`.
- **LLM output is untrusted:** a brief claim with no citation, or citing a source
  that was never offered, is dropped and counted in `dropped_claims`. Output that is
  not the agreed JSON is a 502.
- **The agent:** timeouts, retries with exponential backoff and jitter (only when
  repeating is safe), classified errors, malformed or empty results, oversized
  results (cut with an explicit marker), model failures, and a step limit. A failed
  tool is reported to the model as a failure, and the run's status never claims
  success it did not have. Full table in `docs/AGENT.md`.

## Safety

- **Not advice.** The disclaimer is above, in every brief response (from
  `config/brief.yaml`), and in the agent's rules, which also forbid recommendations.
- **No invented data.** Beyond the handling above, the agent may only state facts a
  tool returned, and says plainly when it has no tool for a question.
- **Secrets.** Keys come from the environment; `.env` is git-ignored and
  `.env.example` holds placeholders only.
- **Access.** Every endpoint except `/health` requires the shared API key.
- **SEC politeness.** Identifying User-Agent, rate cap and caching, as above.
- **Citations.** Every brief statement points to a real passage or figure. The
  check proves the citation exists, not that the source supports the claim; in
  `extractive` mode nothing is paraphrased, so that gap cannot arise.
- **Untrusted text reaches the model.** Brief text quotes filings, which the agent
  reads as tool results. The system prompt says to treat it as data, but that is a
  mitigation, not a guarantee, and two tools write to the database
  (`screen_theme`, `ingest_10k`). See the limitations below.

## Known limitations

**Data**
- The filing parser fails on some real 10-Ks: it finds no sections in Intel's and only a
  5,000-character fragment of Item 7 in Microsoft's. Foreign filers (20-F: Nebius, Nokia, POET)
  and recent IPOs without a 10-K yet are not supported.
- The defaults are synthetic. Real runs need `alpha_vantage` or `yfinance`, and `edgar` with a
  contact email. Tests always use the synthetic providers, whatever `.env` says.
- The web page waits for a build or an agent answer (up to a minute) and shows progress as a
  clock, not step by step. It sends the shared API key from the browser. A stored brief is
  "valid" while the filing, figures, brief config, prompt and model are unchanged; any change
  makes the next request build a new one (and ask first).
- `yfinance` reads Yahoo Finance through an unofficial library: no key and no daily quota, but
  it can break or be blocked without notice, and Yahoo's terms limit it to personal use. Fine
  for a tool only its author uses. Both real providers compute P/E, EPS, growth and margin
  from the quarterly statements with the same code (`statements.py`); the company
  description is empty for both, so theme keyword matching finds nothing.
- The universe is 37 seeded names, not the Russell 2000. Alpha Vantage's free tier is
  25 requests a day and each company costs 4 (income statement, balance sheet, cash
  flow, quote), so about 6 companies a day; saved snapshots are reused for
  `FUNDAMENTALS_CACHE_TTL_HOURS`. Requests are spaced 1.2 s apart across all callers. If
  the quota runs out mid-theme, the companies already fetched are saved and the screen
  returns a 502 naming the rest; run it again later to fetch only those. The `OVERVIEW`
  endpoint is premium, so P/E, EPS, growth and margin are computed from the statements
  (simple EPS, not diluted).
- 10-K only: foreign filers (20-F/40-F) and amendments (10-K/A) are skipped. Only
  the latest 10-K per company is used for text, so year-on-year change comes from XBRL
  figures, not from comparing two filings' text. A 10-Q's text is not read, only its
  figures, and a newly filed quarter is only noticed when the financials ingest is
  run again.
- The parser is heuristic and keeps Items 1, 1A, 3, 7 and 7A. Unusual filings may
  lose a section; it is reported, not hidden.

**Retrieval and briefs**
- Chunks do not overlap. On the real LEU filing the default size (1,500) matched the best
  size tested, and overlap and the BGE query instruction gave no consistent gain (see
  `docs/RAG.md`); this is one filing and 17 questions. The brief's search queries were
  tuned on LEU and read against BWXT and SMR; the "changes vs. prior year" wording works on all
  three but covers fewer kinds of answer on SMR, whose Item 7 is very short.
- Similarity scores cannot tell a question the filing answers from one it does not
  (measured), so there is no score cutoff for "not found".
- LLM-written briefs are stored and reused (see above); extractive briefs are
  recomputed each time. A stored brief is not time-limited, so it never expires on
  its own: use `refresh=true` if you want a new one. In `extractive` mode the same
  passage can appear under several sections.
- The `claude` brief provider and the agent have run live only once, on the
  synthetic fixture filing and fixture market data (the seven agent questions
  pass). Quality on a real 10-K is untested, and prompt tuning has barely begun.

**Security and operations**
- One shared API key, compared with a plain string comparison (not constant time),
  with a default value. No per-user accounts, roles or rate limiting.
- No HTTPS or deployment setup: Compose is a development configuration (published
  database port, default passwords, `--reload`).
- `/health` has no error handling, so an unreachable database returns a raw 500
  (this is the subject of the Slice 0 exercises in `docs/YOUR_TURN.md`).
- Logging is plain text, with no request correlation ids.
- The agent can write (`screen_theme`, `ingest_10k`) with no approval step. Anyone
  holding the API key can call `POST /agent/ask`, which spends tokens, and the only
  limit is the step limit per call: no per-key rate limit or spend cap.
- No theme heat index: it was dropped as outside the core flow, so "is this sector
  hot?" is deliberately unanswerable.

## Testing

```bash
ruff check .          # lint
mypy app              # types
pytest                # unit tests (no database) and integration tests (real Postgres)
```

The tests never touch the app's database. They run against their own, named like the
configured one with `_test` added (`stockscout` becomes `stockscout_test`). It is created
and migrated automatically at the start of a run, so there is nothing to set up, and a new
migration is applied by the next run. Set `TEST_DATABASE_URL` to use another. As a safety
check, the run refuses to start if the database it would use is not named `..._test`.
Unit tests still need no database at all.

CI (`.github/workflows/ci.yml`) runs the same against a pgvector service container.
Unit tests mock every external call; integration tests run the real app and
database with fixture providers. Agent behaviour against the real model is a
separate, paid check (`python -m app.agent.eval`).

## Docs

| File | What it is |
|---|---|
| `docs/LEARNING.md` | Per-slice guide: what was added, reading order, Python concepts next to Java/C# equivalents. |
| `docs/YOUR_TURN.md` | Small exercises per slice. |
| `docs/RAG.md` | How retrieval works here, the evaluation, and its measured results. |
| `docs/AGENT.md` | The agent: loop, tools, failure handling, testing, first live run. |
| `docs/IDEAS.md` | Ideas beyond the current scope. |
| `docs/STUDY_PLAN.md` | A five-week plan for understanding the whole system: RAG, the agent (LangChain and LangGraph), and how they fit together. |
| `docs/FRONTEND.md` | The web page: layout, how it talks to the API, how to run and test it. |
| `docs/guide.html` | The interactive learning guide (slices, RAG and agent deep-dives, jargon glossary). Open it in a browser; checks are in `docs/guide_checks/`. |
| `kickoff_prompt.md` | The original project brief. |

## Tech stack

Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2.0 · Alembic · Postgres +
pgvector · sentence-transformers · LangChain / LangGraph · Docker Compose · pytest ·
Ruff · mypy · GitHub Actions.
