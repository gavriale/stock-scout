# Stock Scout

A valuation report for US-listed stocks, in the spirit of Benjamin Graham's *The Intelligent
Investor* and Berkshire Hathaway's way of investing. Give it a ticker: it reads SEC's structured
financial data and the price, and builds a worked solution in eleven steps (history, assumptions,
DCF, margin of safety, reverse DCF, a bear/base/bull inversion, moat, management, Graham's
defensive-investor test, summary). **Every number is arithmetic in code, never a model's.** An
optional Claude step researches the company (it searches the 10-K and the web), proposes
assumptions that code range-checks, and writes the explanation; code then checks every number in
the words.

Underneath sit the research tools the project grew from: 10-K ingestion into pgvector, a cited
brief, and a tool-calling agent. Theme screening is still in the API but is no longer the focus.

> **Not investment advice.** This tool produces research leads from public filings and market
> data. It does not recommend buying or selling anything, and its output can be wrong or
> incomplete. Verify every figure against the filing.

It is also a teaching project, built in vertical slices for a backend engineer learning Python and
agentic AI. The brief is in `kickoff_prompt.md`; the guide to the code is in `docs/LEARNING.md`;
every judgment call made while building is logged in `docs/DECISIONS.md`.

**Status:** the valuation report (both models, the Claude step, background jobs, stored reports) and
the web page are built, and the Claude step has run live on four real companies. By default
everything runs offline on synthetic data. What is not proven, and the open defects, are listed in
[Known limitations](#known-limitations).

## Contents

[Architecture](#architecture) · [Quickstart](#quickstart) · [The web page](#the-web-page) ·
[The valuation report](#the-valuation-report) · [Using it](#using-it) ·
[Configuration](#configuration) · [Key decisions](#key-decisions) ·
[Error handling](#error-handling) · [Safety](#safety) ·
[Known limitations](#known-limitations) · [Testing](#testing) · [Docs](#docs)

## Architecture

Routers take HTTP in, services hold the logic, repositories talk to Postgres, and every outside
call (SEC, prices, embeddings, the language model) goes through a small client class so it can be
swapped for a fake in tests.

```mermaid
flowchart LR
  browser(["Web page (React)<br/>served at /ui"]) -->|"HTTP + X-API-Key"| routers
  user(["You (curl, /docs)"]) -->|"HTTP + X-API-Key"| routers
  agent["Q&A agent CLI<br/>LangGraph + Claude"] -->|"HTTP + X-API-Key<br/>6 tools"| routers

  subgraph service["FastAPI service"]
    routers["Routers<br/>valuation, valuation jobs, valuations,<br/>companies, themes, agent, health"] --> services["Services<br/>valuation model, report builder,<br/>research agent, jobs, retrieval,<br/>filing parser, brief"]
    services --> repos["Repositories"]
    services --> clients["Clients<br/>(swappable, fakes for tests)"]
  end

  repos --> pg[("Postgres + pgvector")]
  clients --> sec["SEC EDGAR<br/>XBRL facts + 10-K"]
  clients --> prices["Prices<br/>fixture / Yahoo Finance"]
  clients --> emb["Embeddings<br/>fake / bge-small (local)"]
  clients -.->|"AI analysis, briefs"| llm["Anthropic API"]
  agent -.->|"model calls"| llm2["Anthropic API<br/>agent model"]
```

**From a ticker to a report.** The arithmetic needs no model; the Claude step is optional:

```mermaid
flowchart LR
  A["SEC facts + price<br/>11 years + TTM"] --> B["History and anomalies<br/>Steps 1-2"]
  B --> C{"Positive cash flow<br/>to project?"}
  C -->|yes| D["Cash-flow DCF<br/>A1 = owner earnings"]
  C -->|no| E["Revenue-margin DCF<br/>A1 = revenue, margin moves to A6"]
  D --> F["Margin of safety, reverse DCF,<br/>bear / base / bull, moat,<br/>management, Graham"]
  E --> F
  F --> G["Report<br/>Step 0 screen + 11 steps"]
  H["Claude step (optional)<br/>research, assumptions, words"] -.-> G
```

**One build, as the web page sees it.** A report with the Claude step takes about a minute, so it
runs as a background job the page polls:

```mermaid
sequenceDiagram
  participant P as Web page
  participant S as API
  participant M as Claude
  P->>S: POST /valuation-jobs
  alt a report built today is stored
    S-->>P: done, reused (no SEC, price or model call)
  else build it
    S-->>P: job id
    S->>S: SEC facts, price, history, arithmetic
    loop up to 12 model calls, 8 searches, 2 dollars
      S->>M: conversation + tools (search_filing, web_search, submit_research)
      M-->>S: a tool request, or the final submission
    end
    S->>M: assumptions, then the words
    S->>S: range checks, DCF again, number check, store the report
  end
  P->>S: GET /valuation-jobs/id, every second
  S-->>P: stage and running cost, then the report
```

**Data model.** Appending a row per run keeps history; deleting a filing deletes its chunks and
figures (`ON DELETE CASCADE`). Stored valuations are keyed by ticker, not by foreign key, so any
SEC-listed company can have one.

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
  valuation_report {
    int id
    string ticker
    date as_of
    boolean ai
    boolean customized
    json report
    datetime created_at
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

Open the web page at <http://localhost:8000/ui/>, or the interactive API docs at
<http://localhost:8000/docs>. With the defaults (`MARKET_DATA_PROVIDER=fixture`,
`SEC_PROVIDER=fixture`, `PRICE_PROVIDER=fixture`, `EMBEDDING_PROVIDER=fake`,
`BRIEF_PROVIDER=extractive`, `VALUATION_AI_PROVIDER=off`) everything runs offline, with no keys and
no cost, on synthetic data.

**For real reports**, set these in `.env` and recreate the container (`docker compose up -d`):

| To get | Set |
|---|---|
| Real SEC data (any SEC-listed ticker) | `SEC_PROVIDER=edgar` and `SEC_CONTACT_EMAIL=you@example.com` (SEC asks you to identify yourself) |
| A real price, splits and dividends | `PRICE_PROVIDER=yfinance` |
| The Claude step (research, assumptions, the words) | `VALUATION_AI_PROVIDER=claude` and `ANTHROPIC_API_KEY=...` (a paid API key), plus `EMBEDDING_PROVIDER=local` so the 10-K search uses real vectors |

The Claude step spends money: about $0.10 to $0.25 per report on the live runs, and the run aborts
by itself past $2.00 (`config/valuation_ai.yaml`). The page shows the cost as it grows.

**Running `pytest` or `alembic` from your own machine** (not inside Docker): `.env` points at host
`db`, which only exists inside the compose network. Compose publishes Postgres on `localhost:5433`
(not 5432: on Windows with WSL, `127.0.0.1:5432` can belong to another Postgres), so override the
URL:

```bash
# bash
DATABASE_URL=postgresql+psycopg://stockscout:changeme@localhost:5433/stockscout pytest

# PowerShell
$env:DATABASE_URL = "postgresql+psycopg://stockscout:changeme@localhost:5433/stockscout"
pytest
```

## The web page

Open **http://localhost:8000/ui/** (after `docker compose up --build`). The layout is a left sidebar
(Valuation, Brief, Ask, Settings) with a ticker search box on top (Ctrl K jumps to it). Put the API
key in Settings once; it is kept in your browser.

- **Valuation.** Type a ticker (the suggestions are the companies that already have a stored
  valuation). **AI analysis** is on by default: the page then runs a background job and shows the
  stages, the running cost against the cap, the searches and the model calls, live. Clear the box
  for the arithmetic-only report (a few seconds, no cost). Asking again for a company built in the
  last 30 days shows the stored report at once ("Showing the report stored on ... at ...", no cost), with a
  **Rebuild with AI** button. A link such as `#/valuation/TSLA` builds without the AI, so following
  a link never spends money. Optional price and assumption overrides go in a collapsed box; the
  report downloads as Markdown.
- **Brief.** A cited summary of a company's latest 10-K, **only for a company that has a stored
  valuation** (build it on the Valuation page first; the ticker list offers those companies). If the
  10-K is not stored the page offers to fetch it.
- **Ask.** The tool-calling agent: it answers from the API, including the stored valuation
  (`get_valuation`) and a cited brief of the stored 10-K, and lists the tools it called. The suggested
  questions relate a valued company's 10-K to its valuation (they appear once a valuation exists). It
  spends model tokens on every question.

The page is in `frontend/` (React + TypeScript + Vite), and `docs/FRONTEND.md` explains how it fits
together. While working on it, `cd frontend && npm install && npm run dev` serves it on port 5173
and forwards API calls to port 8000.

## The valuation report

`docs/SKILL.md` is the specification; the numbers it leaves open are in `config/valuation_model.yaml`
and the reasons in `docs/DECISIONS.md`.

**The opening** is verdict first, in short sentences: the value per share against the price, the
margin of safety compared with Graham's 25-30%, what the price implies, the main risk and its
value, then **Step 0**, a quick screen of the most the business could be worth under generous
assumptions (**Continue** if that is above the price, **Stop** if not; the report still runs).

**The steps.** 1 data, 2 history (11 years plus the last four quarters, with the anomalies found),
3 the assumption ledger, 4 the DCF with two sensitivity grids, 5 margin of safety, 6 reverse DCF
(what the market believes), 7 a bear/base/bull inversion with decision rules, 8 moat, 9 management
and capital allocation, 10 Graham's defensive-investor test, 11 the summary. Each step shows what
it does, why, its formula, the substitution with this company's numbers, and the result.

**Two models.** The default values a company on its cash flow. A company with no positive cash flow
to project (trailing-twelve-month free cash flow at or below zero, or negative in 3 of the last 5
years) is valued on revenue and a margin that moves in a straight line from today's to a year-10
level; the report says which rule switched it. Everything after the projection is the same code.

**The Claude step** (`?ai=true`, or the page's switch) is a workflow with one agent inside it:
1. A **research agent**, a plain loop written for this project (not a framework), with hard limits
   in code: 12 model calls, 8 web searches, abort past $2.00. It reads the numbers code computed,
   **searches the 10-K** with hybrid retrieval (vector ranking fused with keyword ranking, through
   pgvector: a 10-K that is not stored yet is downloaded and stored first), can search the web, and submits a
   structured answer that code validates (known assumption ids, citations only to passages it was
   actually shown).
2. An **assumptions** call: the model may adjust the rule defaults and set the bear and bull
   cases, each with a reason; every value passes the same range check as your own override, and
   your overrides always win.
3. **Code re-runs the DCF** with the accepted values.
4. A **writer** call explains each step and the opening's phrases, and a **validator** checks every
   number in the words against the numbers it was given (one retry, then the text is marked
   `[unverified]`).

Reports are **stored** (`valuation_report`): a report built in the last 30 days
(`reuse_max_age_days` in `config/valuation_ai.yaml`) is reused instead of rebuilt unless something was customized or you press Rebuild.

## Using it

Every endpoint except `/health` needs the header `X-API-Key` (default `dev-local-key`).

| Endpoint | What it does |
|---|---|
| `GET /health` | Confirms the API is up and can reach Postgres. |
| `POST /companies/{ticker}/valuation` | The valuation report for any SEC-listed ticker, as JSON (`?format=markdown` for the text, `?mode=short` to drop the "why" and the pitfalls, `?ai=true` for the Claude step). The body may set a price and assumption overrides by id. The finished report is stored. |
| `GET /companies/{ticker}/valuation/latest` | The newest stored valuation of the ticker, with when it was stored. Nothing is built. |
| `GET /companies/{ticker}/valuation/history` | Steps 1 and 2 only: the 11 years of figures and what the business has proven. No model. |
| `POST /valuation-jobs` | Start a report in the background (or get a stored one at most 30 days old at once, `reused: true`). `rebuild: true` forces a new build. |
| `GET /valuation-jobs/{job_id}` | The job's stage, running cost, searches and model calls; the report when it is done. |
| `GET /valuation-jobs/{job_id}/markdown` | The finished report as Markdown. |
| `GET /valuations` | The companies with a stored valuation, the newest of each. |
| `POST /agent/ask` | Ask the agent a question; it chooses and calls its tools and returns its answer and every step. Costs tokens on each call. |
| `GET /themes` | The seeded themes (paginated). |
| `POST /themes/{slug}/screen` | Score every company in a theme now and store the results. |
| `GET /themes/{slug}/screen/latest` | The latest stored results, without re-running. |
| `GET /companies` | Every seeded company with its themes and whether its brief is already stored. |
| `GET /companies/{ticker}/profile` | Free. Is a valid brief stored? If so, it is returned; if not, the steps a build needs and the expected tokens. |
| `POST /companies/{ticker}/profile` | Returns the brief, running whatever is missing first (screen, 10-K, figures, brief). A stored brief returns with no model call. |
| `GET /companies/{ticker}/score` | One company's latest screen result in each theme. |
| `POST /companies/{ticker}/filings/ingest` | Fetch, parse, chunk, embed and store the latest 10-K. Only for `active` companies. |
| `GET /companies/{ticker}/filings/search?q=` | Semantic search over the stored 10-K. |
| `POST /companies/{ticker}/financials/ingest` | Fetch SEC's structured (XBRL) figures: the annual ones from the stored 10-K, and those of the latest quarterly report filed after it. |
| `GET /companies/{ticker}/financials` | The stored figures, each marked with the report it came from. |
| `POST /companies/{ticker}/brief` | A five-section cited brief. An LLM-written one is stored and reused; `?refresh=true` rewrites it. |

A valuation, three ways:

```bash
H="X-API-Key: dev-local-key"

# the report as Markdown, arithmetic only
curl -X POST -H "$H" -H "Content-Type: application/json" -d '{}' \
  "localhost:8000/companies/TSLA/valuation?format=markdown"

# with your own assumption (a value outside its usual range needs a written reason)
curl -X POST -H "$H" -H "Content-Type: application/json" \
  -d '{"overrides": {"A2": {"value": 0.12, "reason": "Margins have eroded since 2022."}}}' \
  localhost:8000/companies/TSLA/valuation

# the stored one, with its date
curl -H "$H" localhost:8000/companies/TSLA/valuation/latest
```

Set `"model": "revenue_margin"` (or `"cash_flow"`) in the body to force a model instead of letting
the rule choose.

**The brief** has five sections (business summary, revenue drivers, key risks, balance-sheet
health, changes vs. prior year). Every statement carries a citation: a 10-K passage (Item, chunk) or
an XBRL figure (tag, period). A section the filing cannot support says `not_supported` and why;
figures the filing does not report are listed under `gaps`. `BRIEF_PROVIDER` picks how the text is
produced: `extractive` (default, no LLM, passages quoted word for word), `fake` (canned) or
`claude` (the Anthropic API writes sentences from the same sources, and claims without a valid
citation are dropped). What each section contains is in `config/brief.yaml`. LLM-written briefs are
stored and reused (`cached: true`); a stored brief is replaced automatically when the figures, the
config, the prompt or the model change, and `?refresh=true` forces a rewrite. Every brief carries a
`data_notice` saying which reports its numbers come from and how old they are.

**The agent.** The easiest way is Swagger UI at <http://localhost:8000/docs>: click **Authorize**,
enter the API key once, then try `POST /agent/ask`. Or from a terminal (the API running and `.env`
holding `ANTHROPIC_API_KEY`, a paid API key):

```bash
python -m app.agent "What does the stored NVDA valuation say, and how old is it?"
python -m app.agent.eval        # check the real model's behaviour on data/eval/agent_questions.yaml
```

Its six tools (`list_themes`, `screen_theme`, `get_company_score`, `ingest_10k`, `generate_brief`,
`get_valuation`) are thin wrappers over this API. Details, the failure handling and the testing
layers are in `docs/AGENT.md`.

**Building a report from the command line** (it uses the same database and providers as the API):

```bash
python -m app.scripts.build_valuation_report TSLA --ai
```

**Measuring retrieval** (no database or key needed):

```bash
python -m app.scripts.eval_retrieval --provider local --chunk-sizes 400 800 1500 3000
```

Results and what they mean are in `docs/RAG.md`.

## Configuration

Settings come from environment variables or `.env` (`app/config.py`; every variable is in
`.env.example`). Anything that is a tuning choice rather than a secret lives in YAML instead, so
changing it is a data change, not a code change.

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | none (required) | Postgres connection string. |
| `TEST_DATABASE_URL` | derived from `DATABASE_URL` | Only for tests: the database they use. Its name must end in `_test`. |
| `API_KEY` | `dev-local-key` | Shared secret for the `X-API-Key` header. **Change it.** |
| `SEC_PROVIDER` | `fixture` | `fixture` (synthetic 10-K) or `edgar` (needs `SEC_CONTACT_EMAIL`). |
| `PRICE_PROVIDER` | `fixture` | `fixture` (a synthetic price) or `yfinance` (no key; unofficial). Used by the valuation report. |
| `EMBEDDING_PROVIDER` | `fake` | `fake` (word hashes) or `local` (real `bge-small`, ~130MB download). |
| `VALUATION_AI_PROVIDER` | `off` | The Claude step: `off`, `fake` (canned replies, free) or `claude` (needs `ANTHROPIC_API_KEY`; spends money within the caps in `config/valuation_ai.yaml`). |
| `BRIEF_PROVIDER` | `extractive` | `extractive`, `fake` or `claude`. |
| `MARKET_DATA_PROVIDER` | `fixture` | For theme screening only: `fixture`, `alpha_vantage` (needs `ALPHA_VANTAGE_API_KEY`) or `yfinance`. |
| `CHUNK_MAX_CHARS` | `1500` | Target maximum characters per stored chunk. |
| `ANTHROPIC_API_KEY`, `LLM_MODEL` | none, `claude-sonnet-5-5` | For `claude` briefs and the agent. The valuation step's model is in `config/valuation_ai.yaml`. |
| `AGENT_*` | see `.env.example` | API URL, step limit, retry and timeout settings, trace folder. |

| File | Controls |
|---|---|
| `config/valuation_model.yaml` | The valuation's rules: the assumption defaults and ranges, the revenue-margin model, scenarios, sensitivity grids, the Step 0 screen, the opening's wording, Graham's thresholds. |
| `config/valuation_history.yaml` | Which XBRL tags may carry each figure (cash, debt, capex, shares...), the anomaly thresholds, the history blocks. |
| `config/valuation_ai.yaml` | The Claude step: model, prices, the caps (calls, searches, dollars), the research search limits. |
| `config/brief.yaml` | Brief sections, their search queries, and the disclaimer text. |
| `config/financial_metrics.yaml` | Which XBRL tags may carry each brief metric, and how quarterly periods are matched. |
| `config/scoring.yaml` | The theme screen's five score components: weights, thresholds, the cutoff. |
| `data/themes/*.yaml`, `data/universe/*_seed.csv` | Themes: keywords and the seeded companies. |

## Key decisions

- **Numbers in code, words from the model.** Every figure comes from SEC's XBRL data, Yahoo prices and
  arithmetic in Python. The model proposes assumptions (range-checked by code) and writes the
  explanation (every number checked against the data). A model that does arithmetic is a model that
  can be wrong in a way nobody notices.
- **One agent where the path is unknown, a workflow everywhere else.** The report is a fixed
  pipeline; only the research stage is an agent, with its limits (turns, searches, dollars) in code,
  not in the prompt. The research loop is written by hand so those limits are visible; the
  question-answering agent uses LangGraph's `create_agent`.
- **Retrieval for the research agent, not the whole filing.** It asks `search_filing` for the few
  passages that answer a question (vector and keyword rankings fused), instead of paying for a
  trimmed 10-K on every turn.
- **Two valuation models, chosen by a rule the report states.** A company with no cash flow gets a
  revenue-and-margin projection instead of a refusal; both share every step after the projection.
- **Stored reports, reused by day.** A report is saved; asking again the same day costs nothing.
  The key is the day, which is coarse (see the limitations).
- **Background jobs, polled.** A report with the Claude step takes about a minute, so the page
  starts a job and polls it each second. Jobs live in memory in one process: simple, and not
  restart-proof.
- **Sync database layer, async outbound HTTP.** SQLAlchemy sessions are plain sync `Session`s. Calls
  to SEC, the price provider and the LLM are async (`httpx.AsyncClient`). Where an async route needs
  the database, the work runs in a worker thread.
- **`pip` and `requirements.txt`, not `uv`.** The most standard, transparent option for someone new
  to Python tooling. Worth revisiting (see `docs/IDEAS.md`).
- **Postgres + pgvector, not a separate vector database.** One database for relational data and
  embeddings: one connection pool, one backup story, one migration tool. A filing and its chunks are
  written and deleted in one transaction. The cost is fewer built-in retrieval features than a
  dedicated vector database. Chunks use an HNSW index (cosine). The full Russell 2000 would be
  roughly 600,000 chunks, under 1 GB of vectors; we would revisit with tens of millions of vectors,
  strict latency targets under heavy traffic, or a need for managed hybrid search. The longer
  reasoning is in `docs/RAG.md`.
- **Text for narrative, XBRL for numbers.** The 10-K parser flattens tables and skips the financial
  statements on purpose, so figures come from SEC's structured XBRL data, which labels each number
  with its period and filing. SEC's company-facts API leaves out any value that carries a dimension,
  so for a company with several share classes the cover-page share count is read from the filing's
  own inline XBRL instead.
- **Local embeddings behind an interface.** `bge-small-en-v1.5` runs in-process: no key, no per-call
  cost. The trade-offs are a large image (PyTorch), a first-use download, and a vector size (384)
  fixed in the table. Each filing records which model embedded it, and search refuses to compare
  across models.
- **An agent that is a client of the API.** It reaches the service over HTTP with its own key, so
  every tool call can time out or fail like any real client's.
- **SEC fair access.** A descriptive User-Agent with a contact address (`SEC_CONTACT_EMAIL`), at
  most 5 requests/second (SEC's ceiling is 10), a retry when a connection cannot open, and every
  filing cached by accession number so it is never downloaded twice.
- **Theme screening is a scoring model, not a pass/fail gate** (kept in the API). Many names in
  these themes are unprofitable, so a hard P/E rule would reject almost everyone; five weighted
  components (all in config) give a 0-100 score with a reason per component.
- **The fixture providers are synthetic, not cached real data.** Illustrative numbers for
  development and tests.

## Error handling

Failures are returned in one shape and never papered over with guessed data.

```json
{"error": {"type": "FilingNotFoundError", "message": "No 10-K ingested for LEU yet -- POST /companies/LEU/filings/ingest first"}}
```

Errors are `AppError` subclasses (`app/core/exceptions.py`) turned into that JSON by one global
handler (`app/core/error_handlers.py`). Messages say what to do next.

| Status | Error | Meaning |
|---|---|---|
| 401 | `UnauthorizedError` | Missing or wrong `X-API-Key`. |
| 402 | `BudgetExceededError` | The Claude step's running cost passed the cap, and the run was stopped. |
| 404 | `ThemeNotFoundError`, `CompanyNotFoundError`, `FilingNotFoundError`, `JobNotFoundError`, `ValuationNotStoredError` | Unknown theme, ticker or job, no filing ingested yet, or no valuation built for the ticker yet. |
| 409 | `CompanyNotActiveError` | The company did not pass the screen, so no deep dive. |
| 409 | `EmbeddingModelMismatchError` | Stored vectors came from a different embedding model. |
| 422 | `FilingParseError` | A filing was downloaded but no recognisable sections were found. |
| 502 | `UpstreamProviderError` | SEC, the price provider or the LLM failed or returned something unusable. |
| 502 | `ResearchIncompleteError` | The research loop ended without a valid submission. |
| 503 | `LlmNotConfiguredError` | An LLM provider is selected but its key is missing, or the Claude step is off. |

How specific failures are handled:

- **Outside services:** an outage, a rate limit or a bad reply becomes a 502 with the reason. The SEC
  client retries a connection that cannot open (3 tries); the Claude client retries only 429 and
  5xx replies, so a request that already ran is never run twice. The agent's HTTP client retries
  with backoff (below).
- **Missing data stays missing:** a section the parser cannot find is listed in `sections_missing`; an
  XBRL metric with no tag is in `metrics_missing`; a brief section with nothing to say is
  `not_supported`; a valuation whose assumptions cannot be set says "the assumption ledger is
  incomplete" and why, never a guessed number; Step 0 says "not computed" and why.
- **LLM output is untrusted:** a brief claim with no citation, or citing a source that was never
  offered, is dropped and counted in `dropped_claims`. In the valuation step the research's final
  answer is validated and a malformed one is sent back to the model; every assumption passes the
  range check; every number in the written text must match the data (see the limitations for a
  gap in the first of these).
- **A failed job** ends with a message on the job. A failed save of a finished report is logged, not
  raised, so a report that cost money is not lost.
- **The agent:** timeouts, retries with exponential backoff and jitter (only when repeating is
  safe), classified errors, malformed or empty results, oversized results (cut with an explicit
  marker), model failures, and a step limit. A failed tool is reported to the model as a failure.
  Full table in `docs/AGENT.md`.

## Safety

- **Not advice.** The disclaimer is in every brief response, in the report's opening, and in the
  agent's rules, which also forbid recommendations.
- **No invented data.** The agent may only state facts a tool returned and says when it has no tool
  for a question. A report's numbers are computed, and a valuation is a snapshot: its date is always
  shown.
- **A cost cap.** The Claude step aborts past a dollar limit that lives in config, not in the
  prompt; the running cost is shown while it works.
- **Secrets.** Keys come from the environment; `.env` is git-ignored and `.env.example` holds
  placeholders only.
- **Access.** Every endpoint except `/health` requires the shared API key.
- **SEC politeness.** Identifying User-Agent, rate cap and caching, as above.
- **Citations.** Every brief statement points to a real passage or figure. The check proves the
  citation exists, not that the source supports the claim; in `extractive` mode nothing is
  paraphrased, so that gap cannot arise.
- **Untrusted text reaches the model.** Filings and web pages are read by the research agent and the
  Q&A agent. The prompts say to treat them as data, but that is a mitigation, not a guarantee, and
  two agent tools write to the database (`screen_theme`, `ingest_10k`).
- **Disclosure.** For companies that are major partners or competitors of Anthropic (a list in
  config), the report says so, because the model that helps write it is made by Anthropic.

## Known limitations

**The valuation report**
- **An open defect:** the research validator assumes the model's final answer has the types its schema
  describes. When the model sends a nested field as text instead of an object, the check raises an
  error instead of sending a message back, and the job fails with a generic message (seen twice on
  GOOGL, about $0.19 wasted). Diagnosed and written up in `docs/DECISIONS.md`; not fixed.
- **Quality is not reviewed.** The Claude step has run live on four companies; every field was filled
  and every number checked, but no one has judged whether the text is good. There is no uncached
  baseline for prompt caching, and costs are the meter's estimate, not a bill.
- **Stored reports are reused for up to 30 days.** One built by older code, prompts or config is served
  (with the date it was stored, and its price from that day) until someone rebuilds it, and reuse looks only at the newest stored row, so a later
  arithmetic-only build can hide a same-day AI report. Jobs live in memory in one process and are
  lost on a restart; the research cache lives inside the container.
- **The research agent's search has no evaluation** (the brief's retrieval does) and no similarity
  cutoff, so a weak passage can come back. The first search of an unstored filing takes about 25
  seconds (loading the embedding model and embedding about 160 chunks on CPU).
- **Web search is unreliable to diagnose:** the first live run's searches returned nothing and the
  cause was never found; each report's notes now say how the searches went.
- **Data gaps stay visible.** NVIDIA's capex is missing for fiscal years 2016-2021 in SEC's data, so its
  arithmetic-only report has an incomplete ledger (the AI step fills the missing growth rate). A
  reported total debt now wins over adding current and long-term debt, which lowered Tesla's net
  cash by about 6 billion compared with the reference report.
- **Checked against references, not forced:** the revenue-margin model reproduces the reference Planet
  Labs base value and reverse-DCF figures, but not its bear and bull cases (the stated defaults
  give different numbers); the Step 0 check for NVIDIA could only be verified as a formula.
- The report template's "Verification" line (a verification appendix) is not built, and the opening
  carries no inline citations.
- Jobs live in memory, but every job also leaves an audit row (`valuation_job`, `valuation_job_event`: stages,
  cost, error and traceback; query it with SQL, see `app/services/job_audit.py`). Requests refused before a
  job exists are not recorded.
- The MCP server is read-only and has only been run through the Inspector and in-process tests, not
  yet through Claude Desktop (`docs/MCP.md`).

**Data**
- The filing parser fails on some real 10-Ks: it finds no sections in Intel's and only a
  5,000-character fragment of Item 7 in Microsoft's. Foreign filers (20-F) and recent IPOs without a
  10-K yet are not supported.
- The defaults are synthetic. Real runs need `edgar` with a contact email and `yfinance` for prices.
  Tests always use the synthetic providers, whatever `.env` says.
- `yfinance` reads Yahoo Finance through an unofficial library: no key and no daily quota, but it
  can break or be blocked without notice, and Yahoo's terms limit it to personal use.
- Theme screening works on a seeded list of 37 names, not the Russell 2000. Alpha Vantage's free tier
  is 25 requests a day and each company costs 4, so about 6 companies a day; saved snapshots are
  reused for `FUNDAMENTALS_CACHE_TTL_HOURS`.
- 10-K only: amendments (10-K/A) are skipped, only the latest 10-K per company is used for text, and
  a 10-Q's text is not read (the valuation uses its figures and, for a multi-class company, its
  cover page).
- The parser is heuristic and keeps Items 1, 1A, 3, 7 and 7A. Unusual filings may lose a section; it
  is reported, not hidden.

**Retrieval and briefs**
- Chunks do not overlap. On the real LEU filing the default size (1,500) matched the best size
  tested, and overlap and the BGE query instruction gave no consistent gain (see `docs/RAG.md`);
  this is one filing and 17 questions. The brief's search queries were tuned on LEU and read
  against BWXT and SMR.
- Similarity scores cannot tell a question the filing answers from one it does not (measured), so
  there is no score cutoff for "not found".
- A stored brief is not time-limited, so it never expires on its own: use `refresh=true` for a new
  one.
- The Q&A agent and the `claude` brief provider have run live only on the synthetic fixture data
  (seven agent questions pass); the `get_valuation` tool and the Ask page have not run against the
  real model.

**Security and operations**
- One shared API key, compared with a plain string comparison (not constant time), with a default
  value. No per-user accounts, roles or rate limiting.
- No HTTPS or deployment setup: Compose is a development configuration (published database port,
  default passwords, `--reload`).
- `/health` has no error handling, so an unreachable database returns a raw 500 (this is the subject
  of the Slice 0 exercises in `docs/YOUR_TURN.md`).
- Logging is plain text, with no request correlation ids.
- The agent can write (`screen_theme`, `ingest_10k`) with no approval step. Anyone holding the API
  key can call `POST /agent/ask` or start a report with the Claude step, which spend money, and the
  only limits are the step limit and the per-report dollar cap: no per-key rate limit or total
  spend cap.

## Testing

```bash
ruff check .          # lint
mypy app              # types
pytest                # unit tests (no database) and integration tests (real Postgres)

cd frontend
npm run typecheck && npm test && npm run build
```

The tests never touch the app's database. They run against their own, named like the configured one
with `_test` added (`stockscout` becomes `stockscout_test`). It is created and migrated
automatically at the start of a run, so there is nothing to set up, and a new migration is applied
by the next run. Set `TEST_DATABASE_URL` to use another. As a safety check, the run refuses to start
if the database it would use is not named `..._test`. Unit tests still need no database at all.
From your own machine, point `DATABASE_URL` at `localhost:5433` (see the Quickstart).

CI (`.github/workflows/ci.yml`) runs the same against a pgvector service container, plus the
frontend's typecheck, tests and build. Unit tests mock every external call; integration tests run
the real app and database with fixture providers. The valuation arithmetic is checked against a
reference report's numbers. What the tests cannot catch is model behaviour: agent behaviour against
the real model is a separate, paid check (`python -m app.agent.eval`), and the fake model used for
the Claude step always sends well-formed output.

## Docs

| File | What it is |
|---|---|
| `docs/SKILL.md` | The specification of the valuation report: the steps, the formulas, the revenue-margin model, the opening and Step 0. |
| `docs/DECISIONS.md` | Every judgment call and incident while building the report, with the reason, what did not reproduce, and what is still open. |
| `docs/LEARNING.md` | Per-slice guide: what was added, reading order, Python concepts next to Java/C# equivalents. |
| `docs/YOUR_TURN.md` | Small exercises per slice. |
| `docs/RAG.md` | How retrieval works here, the evaluation, and its measured results. |
| `docs/AGENT.md` | The Q&A agent: loop, tools, failure handling, testing, first live run. |
| `docs/IDEAS.md` | Ideas beyond the current scope. |
| `docs/STUDY_PLAN.md` | A five-week plan for understanding the whole system: RAG, the agent (LangChain and LangGraph), and how they fit together. |
| `docs/FRONTEND.md` | The web page: layout, how it talks to the API, how to run and test it. |
| `docs/guide.html` | The interactive learning guide (slices, RAG and agent deep-dives, jargon glossary). Open it in a browser; checks are in `docs/guide_checks/`. |
| `kickoff_prompt.md` | The original project brief (the theme-scout version). |

## Tech stack

Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2.0 · Alembic · Postgres + pgvector ·
sentence-transformers · LangChain / LangGraph · the Anthropic API (httpx) · React · TypeScript ·
Vite · Docker Compose · pytest · Ruff · mypy · GitHub Actions.
