# Stock Scout

## Disclaimer

This is an **educational and portfolio project**, not a financial product.

- **Not investment advice.** Nothing it produces is a recommendation to buy, sell or hold any security. Its
  reports are research leads built from public filings and market data.
- **The numbers may be wrong or stale.** Figures come from SEC filings and a price feed that can be incomplete,
  mis-tagged or out of date; a stored report keeps the price from the day it was built and can be reused for up
  to 30 days; the optional Claude step writes text that code checks against the numbers but that nobody has
  reviewed for quality. Verify every figure against the filing.
- **Use at your own risk.** The software and its output are provided "as is", without warranty of any kind, and
  the author accepts no liability for decisions made with them. The code is published for viewing only, with
  all rights reserved (see `LICENSE`).

A valuation report for US-listed stocks, in the spirit of Benjamin Graham's *The Intelligent
Investor* and Berkshire Hathaway's way of investing. Give it a ticker: it reads SEC's structured
financial data and the price, and builds a worked solution in eleven steps (history, assumptions,
DCF, margin of safety, reverse DCF, a bear/base/bull inversion, moat, management, Graham's
defensive-investor test, summary). **Every number is arithmetic in code, never a model's.** An
optional Claude step researches the company (it searches the 10-K and the web), proposes
assumptions that code range-checks, and writes the explanation; code then checks every number in
the words.

The product is three features, each built on the one before it:

| Feature | What it does | Needs |
|---|---|---|
| **Valuation** | Builds the report. With the Claude step it also stores the company's 10-K (as searchable passages) and SEC's figures. | Nothing. |
| **Brief** | A cited summary of the stored 10-K: business, revenue drivers, risks, balance sheet, changes on the prior year. It only reads; it never downloads. | A stored valuation built with the Claude step. |
| **Ask** | An agent that answers questions from the stored valuation and the brief, and combines them ("does the 10-K support the growth rate the valuation assumes?"). | A stored valuation (and, for 10-K questions, a stored 10-K). |

A read-only **MCP server** (`app/mcp_server/`) lets Claude Desktop read the stored reports; see `docs/MCP.md`.

It is also a teaching project for a backend engineer learning Python and agentic AI. The guide to
the code is `docs/LEARNING.md`; every judgment call made while building is logged in
`docs/DECISIONS.md`.

**Status:** the three features and the web page are built, and the Claude step has run live on
several real companies. By default everything runs offline on synthetic data. What is not proven,
and the open defects, are listed in [Known limitations](#known-limitations).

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
  mcp["MCP server (stdio)<br/>read-only, 2 tools"] -->|"GET only"| routers
  desktop(["Claude Desktop"]) --> mcp
  agent["Ask agent<br/>LangGraph + Claude"] -->|"HTTP + X-API-Key<br/>2 tools"| routers

  subgraph service["FastAPI service"]
    routers["Routers<br/>valuation jobs, valuations,<br/>companies (valuation, brief),<br/>agent, health"] --> services["Services<br/>valuation model, report builder,<br/>research agent, jobs + audit,<br/>filing parser, brief"]
    services --> repos["Repositories"]
    services --> clients["Clients<br/>(swappable, fakes for tests)"]
  end

  repos --> pg[("Postgres + pgvector")]
  clients --> sec["SEC EDGAR<br/>XBRL facts + 10-K"]
  clients --> prices["Prices<br/>fixture / Yahoo Finance"]
  clients --> emb["Embeddings<br/>fake / bge-small (local)"]
  clients -.->|"Claude step, briefs"| llm["Anthropic API"]
  agent -.->|"model calls"| llm2["Anthropic API<br/>agent model"]
```

**One writer, two readers.** Only the valuation stores the 10-K. The brief and Ask read what it stored,
so they cost no download and need no gate beyond "a valuation exists":

```mermaid
flowchart LR
  V["Valuation<br/>(with the Claude step)"] -->|"stores"| S[("10-K passages + vectors<br/>SEC figures<br/>valuation report")]
  S -->|"reads"| B["Brief<br/>needs a stored valuation"]
  S -->|"reads"| A["Ask<br/>get_valuation, generate_brief"]
  B -->|"cited brief"| A
  N["Valuation without the Claude step"] -->|"stores the report only"| S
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
  B -.-> P{"Preflight: share count, net cash,<br/>revenue, price all present?"}
  P -->|"no: stop, nothing spent"| X["DataIncompleteError"]
  P -->|yes| H["Claude step (optional)<br/>research, assumptions, words"]
  H -.-> G
```

**One build, as the web page sees it.** A report with the Claude step takes about a minute, so it
runs as a background job the page polls. Every job also leaves an audit row in the database:

```mermaid
sequenceDiagram
  participant P as Web page
  participant S as API
  participant M as Claude
  participant D as Postgres
  P->>S: POST /valuation-jobs
  alt a report built in the last 30 days is stored
    S-->>P: done, reused (no SEC, price or model call)
  else build it
    S-->>P: job id
    S->>S: SEC facts, price, history, arithmetic
    S->>S: preflight: refuse now if a fact is missing
    S->>D: store the 10-K, its passages and SEC's figures
    loop up to 12 model calls, 8 searches, 2 dollars
      S->>M: conversation + tools (search_filing, web_search, submit_research)
      M-->>S: a tool request, or the final submission
    end
    S->>M: assumptions, then the words
    S->>S: range checks, DCF again, number check
    S->>D: store the report
  end
  S->>D: audit rows (job, stages, cost, error)
  P->>S: GET /valuation-jobs/id, every second
  S-->>P: stage and running cost, then the report
```

**Data model.** A new report is a new row, never an overwrite, so history is kept. Deleting a filing deletes
its chunks, figures and briefs (`ON DELETE CASCADE`). Stored valuations are keyed by ticker, not by foreign
key, so any SEC-listed company can have one.

```mermaid
erDiagram
  company ||--o{ filing : "files"
  filing ||--o{ filing_chunk : "split into"
  filing ||--o{ financial_fact : "reports"
  filing ||--o{ brief : "written from"
  valuation_report ||--o{ valuation_job : "produced by"
  valuation_job ||--o{ valuation_job_event : "has"

  company {
    int id
    string cik
    string ticker
    string name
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
  valuation_job {
    string id
    string ticker
    string status
    float cost_usd
    string error_message
    int report_id
  }
  valuation_job_event {
    string job_id
    string kind
    string stage
    float cost_usd
  }
```

## Quickstart

```bash
cp .env.example .env
docker compose up --build
docker compose exec api alembic upgrade head

curl http://localhost:8000/health
```

Open the web page at <http://localhost:8000/ui/>, or the interactive API docs at
<http://localhost:8000/docs>. With the defaults (`SEC_PROVIDER=fixture`, `PRICE_PROVIDER=fixture`,
`EMBEDDING_PROVIDER=fake`, `BRIEF_PROVIDER=extractive`, `VALUATION_AI_PROVIDER=off`) everything runs
offline, with no keys and no cost, on synthetic data.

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
  **Rebuild with AI** button. The **Rebuild** switch next to AI analysis does the same on the first
  click, ignoring the stored report. A link such as `#/valuation/TSLA` builds without the AI, so
  following a link never spends money. Optional price and assumption overrides go in a collapsed box;
  the report downloads as Markdown.
- **Brief.** A cited summary of a company's stored 10-K, **only for a company that has a stored
  valuation** (build it on the Valuation page first; the ticker list offers those companies). The
  brief never downloads anything: the 10-K is stored when the valuation is built with AI analysis,
  and a company valued without it has none to read yet.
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
1. A **preflight** refuses to start if a fact the model cannot supply (share count, net cash,
   revenue, the price) is missing, so a report that could not have a value per share costs nothing.
2. A **research agent**, a plain loop written for this project (not a framework), with hard limits
   in code: 12 model calls, 8 web searches, abort past $2.00. It reads the numbers code computed,
   **searches the 10-K** with hybrid retrieval (vector ranking fused with keyword ranking, through
   pgvector: a 10-K that is not stored yet is downloaded and stored first, together with SEC's
   figures), can search the web, and submits a structured answer that code validates (known
   assumption ids, citations only to passages it was actually shown).
3. An **assumptions** call: the model may adjust the rule defaults and set the bear and bull
   cases, each with a reason; every value passes the same range check as your own override, and
   your overrides always win. It may adjust judgments (growth, discount rate, multiple), never facts.
4. **Code re-runs the DCF** with the accepted values.
5. A **writer** call explains each step and the opening's phrases, and a **validator** checks every
   number in the words against the numbers it was given (one retry, then the text is marked
   `[unverified]`).

Reports are **stored** (`valuation_report`): a report built in the last 30 days
(`reuse_max_age_days` in `config/valuation_ai.yaml`) is reused instead of rebuilt unless something was
customized or you press Rebuild.

## Using it

Every endpoint except `/health` needs the header `X-API-Key` (default `dev-local-key`).

| Endpoint | What it does |
|---|---|
| `GET /health` | Confirms the API is up and can reach Postgres. |
| `POST /valuation-jobs` | Start a report in the background (or get a stored one at most 30 days old at once, `reused: true`). `rebuild: true` forces a new build. |
| `GET /valuation-jobs/{job_id}` | The job's stage, running cost, searches and model calls; the report when it is done. |
| `GET /valuation-jobs/{job_id}/markdown` | The finished report as Markdown. |
| `POST /companies/{ticker}/valuation` | The valuation report for any SEC-listed ticker, as JSON (`?format=markdown` for the text, `?mode=short` to drop the "why" and the pitfalls, `?ai=true` for the Claude step). The body may set a price and assumption overrides by id. The finished report is stored. |
| `GET /companies/{ticker}/valuation/latest` | The newest stored valuation of the ticker, with when it was stored. Nothing is built. |
| `GET /companies/{ticker}/valuation/history` | Steps 1 and 2 only: the 11 years of figures and what the business has proven. No model. |
| `GET /valuations` | The companies with a stored valuation, the newest of each. |
| `POST /companies/{ticker}/brief` | A five-section cited brief of the stored 10-K, only for a company with a stored valuation (else 409). An LLM-written one is stored and reused; `?refresh=true` rewrites it. |
| `POST /agent/ask` | Ask the agent a question; it chooses and calls its tools and returns its answer and every step. Costs tokens on each call. |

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

**Ask.** The easiest way is Swagger UI at <http://localhost:8000/docs>: click **Authorize**,
enter the API key once, then try `POST /agent/ask`. Or from a terminal (the API running and `.env`
holding `ANTHROPIC_API_KEY`, a paid API key):

```bash
python -m app.agent "What are NVDA's main risks in its 10-K, and does its valuation account for them?"
python -m app.agent.eval        # check the real model's behaviour on data/eval/agent_questions.yaml
```

Its two tools (`get_valuation`, `generate_brief`) are thin wrappers over this API. Details, the
failure handling and the testing layers are in `docs/AGENT.md`.

**Building a report from the command line** (it uses the same database and providers as the API):

```bash
python -m app.scripts.build_valuation_report TSLA --ai
```

**Reading the audit trail.** Every valuation job leaves a row in `valuation_job` (stages, cost, error and
traceback) and its stage changes in `valuation_job_event`, so a failure can be found with SQL; see
`app/services/job_audit.py`.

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
| `CHUNK_MAX_CHARS` | `1500` | Target maximum characters per stored chunk. |
| `ANTHROPIC_API_KEY`, `LLM_MODEL` | none, `claude-sonnet-5-5` | For `claude` briefs and the agent. The valuation step's model is in `config/valuation_ai.yaml`. |
| `AGENT_*` | see `.env.example` | API URL, step limit, retry and timeout settings, trace folder. |

| File | Controls |
|---|---|
| `config/valuation_model.yaml` | The valuation's rules: the assumption defaults and ranges, the revenue-margin model, scenarios, sensitivity grids, the Step 0 screen, the opening's wording, Graham's thresholds. |
| `config/valuation_history.yaml` | Which XBRL tags may carry each figure (cash, debt, capex, shares...), the anomaly thresholds, the history blocks. |
| `config/valuation_ai.yaml` | The Claude step: model, prices, the caps (calls, searches, dollars), the research search limits, how long a stored report is reused. |
| `config/brief.yaml` | Brief sections, their search queries, and the disclaimer text. |
| `config/financial_metrics.yaml` | Which XBRL tags may carry each brief metric, and how quarterly periods are matched. |

## Key decisions

- **Numbers in code, words from the model.** Every figure comes from SEC's XBRL data, Yahoo prices and
  arithmetic in Python. The model proposes assumptions (range-checked by code) and writes the
  explanation (every number checked against the data). A model that does arithmetic is a model that
  can be wrong in a way nobody notices.
- **Fail fast before spending.** A fact the model cannot supply (share count, net cash, revenue, price) is
  checked before the Claude step starts. A company whose data has a gap is refused with a message naming it,
  and nothing is spent, instead of paying for a report with no value per share.
- **Only the valuation stores the 10-K.** The brief and Ask read what building a valuation with AI
  analysis stored; they never download. One place writes, two places read.
- **One agent where the path is unknown, a workflow everywhere else.** The report is a fixed
  pipeline; only the research stage is an agent, with its limits (turns, searches, dollars) in code,
  not in the prompt. The research loop is written by hand so those limits are visible; the
  question-answering agent uses LangGraph's `create_agent`.
- **Retrieval for the research agent, not the whole filing.** It asks `search_filing` for the few
  passages that answer a question (vector and keyword rankings fused), instead of paying for a
  trimmed 10-K on every turn.
- **Two valuation models, chosen by a rule the report states.** A company with no cash flow gets a
  revenue-and-margin projection instead of a refusal; both share every step after the projection.
- **Stored reports, reused for 30 days.** A report is saved; asking again within 30 days costs nothing
  unless something was customized or you rebuild. The price in it is from the day it was built, and the
  page shows that day.
- **Background jobs, polled, with an audit trail.** A report with the Claude step takes about a minute, so
  the page starts a job and polls it each second. Jobs live in memory in one process (simple, and not
  restart-proof); a listener writes each job's stages, cost and error to the database so a failure can be read
  afterwards. The audit is a record, not a recovery.
- **Sync database layer, async outbound HTTP.** SQLAlchemy sessions are plain sync `Session`s. Calls
  to SEC, the price provider and the LLM are async (`httpx.AsyncClient`). Where an async route needs
  the database, the work runs in a worker thread.
- **`pip` and `requirements.txt`, not `uv`.** The most standard, transparent option for someone new
  to Python tooling. Worth revisiting (see `docs/IDEAS.md`).
- **Postgres + pgvector, not a separate vector database.** One database for relational data and
  embeddings: one connection pool, one backup story, one migration tool. A filing and its chunks are
  written and deleted in one transaction. The cost is fewer built-in retrieval features than a
  dedicated vector database. Chunks use an HNSW index (cosine). We would revisit with tens of
  millions of vectors, strict latency targets under heavy traffic, or a need for managed hybrid search.
  The longer reasoning is in `docs/RAG.md`.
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
  every tool call can time out or fail like any real client's. The MCP server works the same way and
  can only send GET requests.
- **SEC fair access.** A descriptive User-Agent with a contact address (`SEC_CONTACT_EMAIL`), at
  most 5 requests/second (SEC's ceiling is 10), a retry when a connection cannot open, and every
  filing cached by accession number so it is never downloaded twice.
- **The fixture providers are synthetic, not cached real data.** Illustrative numbers for
  development and tests.

## Error handling

Failures are returned in one shape and never papered over with guessed data.

```json
{"error": {"type": "ValuationRequiredError", "message": "No valuation has been built for LEU yet: a brief is only available for a company that has one. Build its valuation first."}}
```

Errors are `AppError` subclasses (`app/core/exceptions.py`) turned into that JSON by one global
handler (`app/core/error_handlers.py`). Messages say what to do next.

| Status | Error | Meaning |
|---|---|---|
| 401 | `UnauthorizedError` | Missing or wrong `X-API-Key`. |
| 402 | `BudgetExceededError` | The Claude step's running cost passed the cap, and the run was stopped. |
| 404 | `CompanyNotFoundError`, `FilingNotFoundError`, `JobNotFoundError`, `ValuationNotStoredError` | Unknown ticker or job, no 10-K stored yet (build the valuation with AI analysis), or no valuation built for the ticker yet. |
| 409 | `ValuationRequiredError` | A brief was asked for a company with no stored valuation. |
| 409 | `EmbeddingModelMismatchError` | Stored vectors came from a different embedding model. |
| 422 | `DataIncompleteError` | A fact the model cannot supply (share count, net cash, revenue, price) is missing, so the AI step was not started and nothing was spent. The free build still returns the incomplete report. |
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
  range check; every number in the written text must match the data.
- **A failed job** ends with a message on the job and a row in the audit tables. A failed save of a
  finished report is logged, not raised, so a report that cost money is not lost.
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
- **A cost cap, and a check before it.** The Claude step aborts past a dollar limit that lives in
  config, not in the prompt, and does not start at all when a fact it cannot supply is missing.
  The running cost is shown while it works.
- **Secrets.** Keys come from the environment; `.env` is git-ignored and `.env.example` holds
  placeholders only.
- **Access.** Every endpoint except `/health` requires the shared API key. The MCP server holds that key
  in its client's config file in plain text (`docs/MCP.md`), so treat that file like the key.
- **SEC politeness.** Identifying User-Agent, rate cap and caching, as above.
- **Citations.** Every brief statement points to a real passage or figure. The check proves the
  citation exists, not that the source supports the claim; in `extractive` mode nothing is
  paraphrased, so that gap cannot arise.
- **Untrusted text reaches the model.** Filings and web pages are read by the research agent and the
  Ask agent. The prompts say to treat them as data, but that is a mitigation, not a guarantee, and
  one agent tool writes to the database (`get_valuation` stores the free valuation when none exists).
- **Disclosure.** For companies that are major partners or competitors of Anthropic (a list in
  config), the report says so, because the model that helps write it is made by Anthropic.

## Known limitations

**The valuation report**
- **Quality is not reviewed.** The Claude step has run live on a handful of companies; every field was
  filled and every number checked, but no one has judged whether the text is good. There is no uncached
  baseline for prompt caching, and costs are the meter's estimate, not a bill.
- **Data gaps come from a hand-kept tag list.** Companies tag their balance sheets differently, so a company
  whose debt or cash sits under a tag in no list gets an incomplete ledger. The preflight now refuses the paid
  step in that case (a clear error, nothing spent) and the free build shows what is missing, but the list still
  grows company by company (Tesla, Planet Labs, NVIDIA, Oracle). No offline check of many companies' tags
  exists yet.
- **Stored reports are reused for up to 30 days.** One built by older code, prompts or config is served
  (with the date it was stored, and its price from that day) until someone rebuilds it (the Rebuild switch).
  Reuse looks only at the newest stored row, so a later arithmetic-only build can hide a recent AI report.
  Jobs live in memory in one process and are lost on a restart (the audit rows say what happened, they do not
  bring a job back); the research cache lives inside the container.
- **The research agent's search has no evaluation** and no similarity cutoff, so a weak passage can come
  back. The first search of an unstored filing takes about 25 seconds (loading the embedding model and
  embedding about 160 chunks on CPU).
- **Web search is unreliable to diagnose:** some live runs' searches returned nothing or invalid input; each
  report's notes say how the searches went.
- **Checked against references, not forced:** the revenue-margin model reproduces the reference Planet
  Labs base value and reverse-DCF figures, but not its bear and bull cases (the stated defaults
  give different numbers); the Step 0 check for NVIDIA could only be verified as a formula.
- The report template's "Verification" line (a verification appendix) is not built, and the opening
  carries no inline citations.
- A valuation without the AI analysis downloads no 10-K, so a brief and Ask's 10-K questions are
  unavailable for it until it is rebuilt with AI analysis.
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
- 10-K only: amendments (10-K/A) are skipped, only the latest 10-K per company is used for text, and
  a 10-Q's text is not read (the valuation uses its figures and, for a multi-class company, its
  cover page).
- The parser is heuristic and keeps Items 1, 1A, 3, 7 and 7A. Unusual filings may lose a section; it
  is reported, not hidden.

**Retrieval and briefs**
- Chunks do not overlap. On the one real filing measured (LEU) the default size matched the best size
  tested, and overlap gave no consistent gain; the evaluation scripts were removed, so this cannot be
  re-run (`docs/RAG.md`). The brief's search queries were tuned on LEU and read against BWXT and SMR.
- Similarity scores cannot tell a question the filing answers from one it does not (measured), so
  there is no score cutoff for "not found".
- A stored brief is not time-limited, so it never expires on its own: use `refresh=true` for a new
  one.
- Ask can only reach the brief's five sections and the valuation; it has no tool to search the 10-K
  freely.
- The Ask agent and the `claude` brief provider have run live only on the synthetic fixture data, and
  not since the theme tools were removed; the updated questions in `data/eval/agent_questions.yaml` and
  the `get_valuation` tool have not run against the real model.

**Security and operations**
- One shared API key, compared with a plain string comparison (not constant time), with a default
  value. No per-user accounts, roles or rate limiting.
- No HTTPS or deployment setup: Compose is a development configuration (published database port,
  default passwords, `--reload`).
- `/health` has no error handling, so an unreachable database returns a raw 500.
- Logging is plain text, with no request correlation ids.
- The agent's `get_valuation` can store a valuation with no approval step. Anyone holding the API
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
| `docs/DECISIONS.md` | Every judgment call and incident while building, with the reason, what did not reproduce, and what is still open. It is a history: older entries describe code that was later removed. |
| `docs/LEARNING.md` | Per-slice guide: what was added, reading order, Python concepts next to Java/C# equivalents. Early slices describe removed code (a note at its top says which). |
| `docs/YOUR_TURN.md` | Small exercises per slice. |
| `docs/RAG.md` | How retrieval works here and what was measured. |
| `docs/AGENT.md` | The Ask agent: loop, tools, failure handling, testing. |
| `docs/MCP.md` | The read-only MCP server: what it offers, how to run and connect it. |
| `docs/IDEAS.md` | Ideas beyond the current scope. |
| `docs/STUDY_PLAN.md` | A five-week plan for understanding the whole system: RAG, the agent (LangChain and LangGraph), and how they fit together. |
| `docs/FRONTEND.md` | The web page: layout, how it talks to the API, how to run and test it. |
| `docs/guide.html` | The interactive learning guide (slices, RAG and agent deep-dives, jargon glossary). Open it in a browser; checks are in `docs/guide_checks/`. Its early slices describe removed code. |

## Tech stack

Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2.0 · Alembic · Postgres + pgvector ·
sentence-transformers · LangChain / LangGraph · the Anthropic API (httpx) · MCP · React · TypeScript ·
Vite · Docker Compose · pytest · Ruff · mypy · GitHub Actions.
