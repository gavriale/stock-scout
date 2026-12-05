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
  resolve, so you talk to `localhost:5433` instead, the port Compose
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

## Slice 1 — Nuclear Energy: seeded universe, fundamentals, scored screening

### What was added

- 5 ORM models (`app/models/`): `Company`, `Theme`, `CompanyThemeTag`,
  `FundamentalsSnapshot`, `ScreenResult`, plus migration `0002` —
  generated with `alembic revision --autogenerate`, the normal path once
  models exist (`0001` was hand-written because it had no models to diff).
- `MarketDataProvider` interface (`app/clients/market_data/base.py`) with
  two implementations: `FixtureMarketDataProvider` (synthetic data, the
  default) and `AlphaVantageMarketDataProvider` (real, async httpx, needs
  `ALPHA_VANTAGE_API_KEY`).
- The scoring model (`app/services/screening_service.py`): five
  configurable components (`config/scoring.yaml`) combined into a 0-100
  score plus a human-readable reason per component.
- Tagging (`app/services/tagging_service.py`): seed-list membership
  (`source="seed_list"`) plus keyword-substring corroboration against the
  provider's company description.
- Three endpoints on `/themes` (API-key protected, paginated list):
  `GET /themes`, `POST /themes/{slug}/screen`,
  `GET /themes/{slug}/screen/latest`.
- `app/scripts/seed_universe.py` — idempotent seeding from
  `data/themes/*.yaml` + `data/universe/*_seed.csv`.
- Custom exceptions + a global handler (`app/core/exceptions.py`,
  `error_handlers.py`), API-key auth (`app/core/security.py`), pagination
  (`app/core/pagination.py`).
- 16 tests: pure unit tests on the scoring/tagging logic (no DB, no
  network) and integration tests on the real endpoint against a real
  Postgres.

### Reading order

1. `data/themes/nuclear_energy.yaml`, `data/universe/nuclear_energy_seed.csv`
   — the theme's actual content
2. `app/models/*.py` — the tables, then `alembic/versions/0002_*.py` —
   what autogenerate produced from them
3. `app/clients/market_data/base.py` — the provider interface — then
   `fixture.py` (read fully) and skim `alpha_vantage.py`
4. `app/services/config_loader.py` + `config_models.py` — how YAML becomes
   validated config
5. `app/services/screening_service.py` — start with `score_company` (pure,
   easy to trace by hand), then `_load_fundamentals`, then `run_screen`
6. `app/services/tagging_service.py` — small and pure, read in one pass
7. `app/repositories/*.py` — plain sync functions, no surprises
8. `app/routers/themes.py` — how it all gets wired to HTTP
9. `tests/unit/test_screening_service.py` — read alongside `score_company`;
   each test is a specific scoring scenario
10. `tests/integration/test_screen_endpoint.py` — the same flow, end to end

### Concepts introduced

- **ABCs as interfaces** (`MarketDataProvider`): `@abstractmethod` is
  Python's version of a Java/C# `interface` method — a subclass that
  doesn't implement it fails at instantiation, not silently at the call
  site. `FixtureMarketDataProvider` and `AlphaVantageMarketDataProvider`
  are interchangeable because routers/services only ever type-hint the
  interface.
- **Bridging sync DB code from an async route** (`screening_service.py`):
  `Depends()`-injected sync dependencies get threadpooled automatically by
  FastAPI, but a plain function call to sync code from inside an `async
  def` does not — you wrap it yourself with
  `starlette.concurrency.run_in_threadpool`. We learned this the hard way:
  an earlier version called `asyncio.gather` around DB writes directly and
  hit `"Session is already flushing"`, because one `Session` was being
  touched from multiple worker threads at once. The fix scopes
  `asyncio.gather` tightly around the pure-network provider calls only
  (`_load_fundamentals`), keeping every DB read/write a plain sequential
  loop.
- **SQLAlchemy 2.0's `Mapped`/`mapped_column`**: the column's Python type
  and DB type are declared together in one annotation, which is also what
  mypy reads — compare to 1.x's untyped `Column(String)`.
- **`functools.lru_cache` as a config-loading pattern**
  (`config_loader.py`): YAML is parsed once per process, not once per
  request — the same tradeoff as config read once at Spring Boot startup.
- **Repositories don't commit** (`app/repositories/*.py`): every repo
  function `flush()`es (so the row gets an id within the transaction) and
  leaves `commit()`/rollback to the caller — the same reasoning as not
  calling `SaveChanges()` inside an EF Core repository method.

### A second bug worth knowing about: N+1 queries

`_load_fundamentals`'s original cache-read step looked up one company's
fresh snapshot at a time, inside a `for c in companies` loop — one query
to list the theme's companies, then one more query *per company* to check
the cache. Classic N+1, the same shape as lazy-loading a collection inside
a `foreach` over its parent list in Hibernate/EF Core. Harmless at 8 seeded
companies, but it's the code path Slice 2 runs for every theme's universe,
so it was batched into one query instead:
`fundamentals_repo.get_fresh_snapshots(db, company_ids, not_before)` --
same "latest row per group" shape (`GROUP BY` + join back) already used in
`screen_repo.get_latest_results`, just filtered to `company_id IN (...)`
across every company in the theme at once.

### A deliberate design choice worth re-reading

Every missing fundamentals field scores **0** for its component, including
debt-to-equity (where "unknown" isn't obviously as bad as "high debt").
That's simple and transparent, but arguably too harsh for that one
component — see `docs/YOUR_TURN.md` for an exercise that revisits it.

## Slice 2 — all six themes via config

### What was added

- Five new themes — AI, Quantum Computing, Silicon Photonics, Robotics,
  Space — each just a `data/themes/<theme>.yaml` plus a
  `data/universe/<theme>_seed.csv`. **No application code changed** to
  support them: `seed_universe.py` globs every `*.yaml` in the themes dir,
  and `load_theme_config(slug)` resolves any slug to its file. That's the
  payoff of Slice 1's "themes are config" rule, and this slice is the
  proof it held.
- Synthetic fixture fundamentals for the 29 new tickers
  (`app/clients/market_data/fixture.py`), so every theme screens
  meaningfully under the default `fixture` provider. A new theme's tickers
  need an entry there too — otherwise they screen as all-unknown.
- `tests/unit/test_theme_configs.py` — validates every theme's YAML and
  seed CSV (well-formed CIKs, no duplicate tickers) with no DB needed; and
  parametrized integration tests that screen all six themes.

### Where the seed data came from

Tickers are my curated picks; every CIK was checked against SEC's own
`company_tickers.json` (the 8 existing Nuclear CIKs matched it exactly,
which validates the method). Foreign private issuers (e.g. ARQQ, LAES,
POET) were deliberately left out: they file 20-F/40-F rather than 10-K, and
Slice 3's 10-K ingestion couldn't use them. Review these lists — they are a
judgement call, and `data/universe/README.md` says how to extend them.

### Reading order

1. `data/themes/ai.yaml` + `data/universe/ai_seed.csv` — compare with
   `nuclear_energy.yaml`; the shape is identical, only the content differs
2. `app/scripts/seed_universe.py` — see how one loop seeds all six
3. `tests/unit/test_theme_configs.py` — config validation as plain tests
4. `tests/integration/test_screen_endpoint.py` — the parametrized
   all-themes test

### Concepts introduced

- **`@pytest.mark.parametrize`**: runs one test body once per input row,
  reported separately — JUnit 5's `@ParameterizedTest` / xUnit's
  `[Theory]`. Used here so six themes cost one test function, not six.
- **Data-driven extensibility**: adding a theme is a data change, as the
  brief required. Notice what is *not* here: no `if theme == "space"`
  anywhere, no registry class, no enum of themes.
- **Testing config as code**: a bad CIK or a typo'd column in a CSV would
  otherwise only surface at seed time. Validating the files in a unit test
  moves that failure to CI.

### Free-tier limit worth knowing about

Alpha Vantage's free tier is 25 requests/day, and `get_fundamentals` costs
3 requests per company (overview, balance sheet, cash flow). With the
`alpha_vantage` provider that means roughly **8 companies per day** — one
theme of 6-8 names can be screened fresh per day, not all six (≈ 35
companies ≈ 105 requests). The 24h fundamentals cache means repeat screens
of the same theme are free, but a first pass across all themes would take
several days. The default `fixture` provider has no such limit. Also,
`_load_fundamentals` fires a theme's cache misses concurrently, which can
exceed the ~1 request/second pace; throttling is not implemented yet.

## Slice 3 — 10-K ingestion into pgvector + retrieval

### What was added

- An **SEC EDGAR client** (`app/clients/sec/`) behind a `SecFilingClient`
  interface, with an offline fixture. It finds a company's latest 10-K,
  downloads it, and follows SEC's fair-access rules (contact User-Agent from
  env, request throttling).
- A **parsing pipeline**: `html_to_text` -> `split_sections` (Items 1, 1A, 3,
  7, 7A) -> `chunk_text`. All pure functions, no DB or network.
- An **embedding interface** (`app/clients/embeddings/`) with a real local
  model (`bge-small`) and a deterministic fake for tests.
- Two tables, `filing` and `filing_chunk` (migration `0003`), with a
  `vector(384)` column and an HNSW index.
- Two endpoints: `POST /companies/{ticker}/filings/ingest` and
  `GET /companies/{ticker}/filings/search`. This is the retrieval half of
  RAG; Slice 4 adds the generation half.

### Reading order

1. `app/clients/sec/base.py` then `fixture.py` — the interface, and a
   synthetic 10-K whose structure (table of contents, hidden XBRL block)
   explains why parsing is non-trivial. Skim `edgar.py` after.
2. `app/services/filing_parser.py` — the interesting file. Read
   `split_sections`'s docstring first (the table-of-contents trick).
3. `app/services/chunker.py` — small and pure.
4. `app/clients/embeddings/base.py`, `fake.py`, then `sentence_transformer.py`.
5. `app/models/filing.py` and `alembic/versions/0003_*.py` — note the
   `Vector(384)` column and the HNSW index.
6. `app/repositories/filing_repo.py` — `search_chunks` is the pgvector query.
7. `app/services/filing_service.py` — `ingest_latest_10k` ties it together.
8. `app/routers/companies.py` — note one route is `async def`, one is `def`.
9. Tests: `test_filing_parser.py`, `test_chunker.py`, `test_edgar_client.py`
   (mocked HTTP), then `tests/integration/test_filings_endpoint.py`.

### Concepts introduced

- **`async def` vs `def` routes** (`routers/companies.py`): ingest awaits
  SEC over the network, so it is `async`. Search only does a DB query and
  CPU-bound embedding, so it is a plain `def`, which FastAPI runs in a
  threadpool for you. Compare a blocking vs reactive controller in Spring.
- **Mocking HTTP with `httpx.MockTransport`** (`test_edgar_client.py`): the
  client accepts a `transport` argument, so a test substitutes a function
  for the network. Same idea as a fake `HttpMessageHandler` in .NET.
- **`app.dependency_overrides`** (`test_filings_endpoint.py`): swap any
  `Depends(...)` target in a test — here the SEC client and the embedder —
  like replacing a bean in a Spring test context.
- **Vectors in SQL** (`filing_repo.search_chunks`): `cosine_distance`
  compiles to pgvector's `<=>`; `ORDER BY distance LIMIT n` is nearest-
  neighbour search, served by the HNSW index.
- **Lazy imports** (`sentence_transformer.py`): the heavy
  `sentence_transformers` import happens inside `embed()`, so merely
  importing the app stays fast. Python imports run module code (PyTorch
  takes seconds to import); Java/C# class loading is cheap and lazy by
  default, so there is no direct equivalent worry.
- **Event-driven HTML parsing** (`_TextExtractor`): stdlib `HTMLParser`
  calls your `handle_starttag` / `handle_data` as it walks the document, like
  a SAX parser.

### Things worth knowing

- **Real 10-Ks are messy.** Every Item heading appears twice (table of
  contents, then the real section). The parser finds all headings and keeps,
  per Item, the span with the most text. Inline-XBRL filings also carry a
  hidden `ix:header` block that must be stripped or it pollutes the text.
  The parser is tested on synthetic filings; see the next point.
- **The EDGAR client has now run against live SEC** (one real ingestion of
  Planet Labs' 10-K, filed 2026-03-23: 282 chunks; Items 1, 1A, 7 and 7A
  found). Item 3 correctly shows as missing: the real filing only says "See
  discussion under Legal Proceedings in Note 10" (~170 characters, under
  `MIN_SECTION_CHARS`), and the real text lives in the financial statement
  notes. Small companies that write "not required for smaller reporting
  companies" under Item 1A will likewise show it missing.
- **Chunk size is a real trade-off.** In a check with the real `bge-small`
  model, the query "what could go wrong if our biggest buyers walk away"
  ranked the Market Risk chunk (0.625) just above the Risk Factors chunk
  about customer concentration (0.610). The Risk Factors chunk mixed
  customer concentration with regulation and net losses, which diluted its
  match. Smaller chunks would sharpen it; larger ones carry more context.
  `chunk_max_chars` in config controls it (see `docs/YOUR_TURN.md`).
- **"Active" is derived, not stored.** `Company.is_active` exists in the
  schema but nothing sets it; ingestion decides activeness from the latest
  `screen_result` per theme (`screen_repo.is_company_active`), so there is no
  second flag to drift out of sync.
- **No overlap between chunks.** Deliberate simplicity; adding it is an
  exercise.

## Slice 4, step 1 — structured financials from SEC's XBRL API

(The first piece of Slice 4: the numbers the brief's "balance-sheet health"
section will cite. Brief generation itself is still to come.)

### Why this exists

The 10-K text pipeline is the wrong tool for numbers. Item 8 (the financial
statements) is deliberately not ingested, and `html_to_text` flattens tables
into one line per row, so a column header ("2026") ends up separated from its
numbers. Embedding that would give an LLM figures it can't reliably place in
a year. SEC publishes the same numbers in structured form (XBRL), already
labelled with the period and the filing they came from. So: **text for
narrative, XBRL for numbers.**

### What was added

- `SecFilingClient.get_company_facts(cik)` on the existing client (same
  User-Agent, throttle and error handling):
  `GET data.sec.gov/api/xbrl/companyfacts/CIK##########.json`. The fixture
  client serves a synthetic payload in the same shape.
- `config/financial_metrics.yaml`: our metric names (cash, total assets and
  liabilities, equity, debt, revenue, net income, operating cash flow) and an
  ordered list of XBRL tags that may carry each one.
- `app/services/xbrl_facts.py`: a pure function that picks one filing's
  figures out of the payload.
- `financial_fact` table (migration `0004`), tied to `filing` (cascade delete).
- `POST /companies/{ticker}/financials/ingest` and
  `GET /companies/{ticker}/financials`.

### Reading order

1. `config/financial_metrics.yaml`, then `app/services/xbrl_facts.py`.
2. `fixture_company_facts` in `app/clients/sec/fixture.py` (the awkward cases
   it includes are what the unit tests exercise).
3. `tests/unit/test_xbrl_facts.py`.
4. `app/models/financial_fact.py`, `repositories/fact_repo.py`,
   `services/financials_service.py`, and the two new routes.

### Concepts introduced

- **The payload is every value the company ever tagged**, across all
  filings. A given 10-K's own figures are the entries whose `accn`
  (accession number) matches. That also means each figure carries its source
  filing, which is what makes it citable.
- **A 10-K shows two years side by side**, so its figures include the prior
  year. The extractor keeps current and prior year per metric (useful for
  "what changed vs. last year").
- **Instant vs. duration.** Balance-sheet items are a value at a date; income
  and cash-flow items cover a period. For flows, only periods of roughly a
  year are kept (350-380 days, from config); quarters repeated inside a 10-K
  are ignored.
- **Tag aliases.** Companies disagree on tag names, so each metric has an
  ordered list; the first tag with a value for the current fiscal year wins.
  A metric with no matching tag stays missing.
- **`Decimal` / `Numeric`, not float.** Values are parsed via `Decimal(str(v))`
  and stored as `Numeric(24, 2)`: exact decimals like C# `decimal` / Java
  `BigDecimal`.

### Things worth knowing

- **Tested live on Planet Labs, and it found a real gap.** The first config
  reported debt as missing even though liabilities had jumped from $193M to
  $957M. The company reports its convertible notes under
  `us-gaap:ConvertibleNotesPayable`, which wasn't in the alias list. Adding
  it fixed this (regression test: `test_convertible_notes_tag_counts_as_debt`).
  Expect this to recur: **a metric showing "missing" may mean "tagged
  differently", not "doesn't exist"**. Check the company's actual tags before
  concluding either.
- **That tag can include a current portion**, unlike "non-current" debt, so
  the label says "Debt (long-term debt or convertible notes)". Don't compute
  debt ratios from it without checking the filing.
- **The figures are as reported**, in USD, with no ratios computed. Planet
  Labs' fiscal year ends in January (FYE 2026-01-31), so "FY2026" there is
  mostly calendar 2025.
- **Facts can lag a new filing** by hours or days; if they aren't there yet,
  every metric comes back missing rather than erroring.
- Originally the facts were stored once per filing and the POST never called SEC again.
  That changed with the quarterly figures: the POST now fetches each time and replaces
  the stored figures, because a new 10-Q appears every quarter. Editing the tag list
  therefore takes effect on the next POST, with no deleting by hand.

## Slice 4, step 2 — cited company briefs

(Completes Slice 4. The retrieval from Slice 3 and the numbers from step 1
now come together into a brief.)

### What was added

- `POST /companies/{ticker}/brief`: five sections (business summary, revenue
  drivers, key risks, balance-sheet health, changes vs. prior year). What each
  section asks for is config: `config/brief.yaml`.
- **Sources.** For each section the service gathers numbered, citable sources:
  10-K passages found by vector search inside one Item, plus XBRL figures
  (`app/services/brief_sources.py`). Year-on-year changes are computed in
  code there, never by a model.
- **Two ways to write the text**, chosen by `BRIEF_PROVIDER`:
  - `extractive` (default, no LLM, no key): each source is returned as-is,
    passages quoted verbatim, with its citation.
  - `fake` / `claude`: an `LlmClient` (`app/clients/llm/`) writes sentences
    from the sources. `app/services/brief_llm.py` builds the prompt and checks
    the reply: a claim with no citation, or one citing a source id we never
    offered, is dropped and counted.
- A section with nothing to say it from returns `not_supported` plus a reason
  (and the LLM is not called). Wanted figures the filing doesn't report are
  listed under `gaps`.
- `filing_service.get_searchable_filing`: the "latest filing, and its vectors
  match the configured model" check, pulled out of `search_filing` so search
  and brief share it.
- 53 new tests: pure helpers, the Claude client against a mocked transport,
  section writing, and the endpoint against a real Postgres.

### Reading order

1. `config/brief.yaml` — the whole shape of a brief, as data.
2. `app/services/brief_sources.py` — `Citation`, `Source`, and the three
   pure builders. `tests/unit/test_brief_sources.py` shows each rule.
3. `app/services/brief_llm.py` — the prompt contract and `parse_claims`.
   Read `tests/unit/test_brief_llm.py` next to it.
4. `app/clients/llm/` — `base.py`, `fake.py`, then `claude.py`.
5. `app/services/brief_service.py` — `_gather` (all DB work), then
   `generate_brief` and `_write_section`.
6. `app/schemas/brief.py` and the route in `app/routers/companies.py`.
7. `tests/unit/test_brief_service.py`, then
   `tests/integration/test_brief_endpoint.py`.

### Concepts introduced

- **A dependency that may be `None`** (`get_llm_client`): the same `Depends`
  factory pattern as the other clients, except "no LLM" is a valid answer and
  the service branches on it. In Spring you would more likely register a
  no-op bean; here an explicit `None` keeps the extractive path visibly
  separate.
- **Treating model output as untrusted input** (`parse_claims`): the reply is
  parsed and validated like any request body from outside. Garbage means
  `UpstreamProviderError` (502); individual bad claims are dropped. Compare
  validating a deserialized DTO before using it.
- **Frozen dataclasses** (`Citation`): `@dataclass(frozen=True)` makes
  instances immutable and hashable, so `dict.fromkeys(citations)` removes
  duplicates while keeping order. Close to a C# `record` or a Java record.
- **`from_attributes=True`** (router): `CitationOut.model_validate(c,
  from_attributes=True)` builds a Pydantic model from any object with matching
  attribute names, here a dataclass. Same job as AutoMapper / ModelMapper.
- **Sync work gathered in one threadpool call** (`_gather`): all DB reads and
  embedding happen in one sync function run with a single `run_in_threadpool`;
  only the LLM call is awaited. Keeps one `Session` on one thread, the lesson
  from Slice 1.

### Things worth knowing

- **A valid citation is not a faithful one.** The check guarantees every
  surviving claim points at a real source we offered. It does not check that
  the source says what the claim says. In extractive mode this can't happen
  (nothing is paraphrased); with an LLM it can, so spot-check using the
  `excerpt` on each citation. A numeric check is one of the exercises.
- **The Claude client has only run against a mocked transport.** There is no
  API key here, so the prompt and parsing are tested but never seen a real
  model. Expect to tune the prompt on first real use.
- **One LLM call per section** (five per brief), no retries yet. Retry and
  backoff arrive with the agent slice, for every external call at once.
- **Extractive briefs repeat passages.** Item 7 feeds three sections, so the
  same MD&A paragraph can appear under several of them. Passages are ranked by
  the embedder, and with the default `fake` embedder that ranking is crude;
  use `EMBEDDING_PROVIDER=local` for meaningful order.
- **Briefs are not stored.** Each POST recomputes. Storing them is in
  `docs/IDEAS.md`.
- **"What changed vs. prior year" is only what the XBRL figures show** (plus
  quoted MD&A text). The 10-K's prior-year *text* is not compared.

## RAG deep-dive (not tied to one slice)

Retrieval-augmented generation touches Slices 3 and 4. `docs/RAG.md` explains
it in one place, and the guide page has a seven-chapter version.

What was added to make it measurable:

- `data/eval/`: a synthetic 10-K with deliberate traps, and 15 questions
  (12 answerable, 3 not).
- `app/services/retrieval_eval.py`: parse, chunk, embed, rank and score with
  hit@k, MRR and a random-guess baseline. Pure Python, no database.
- `app/scripts/eval_retrieval.py`: runs it from the command line.
- `tests/unit/test_retrieval_eval.py`: checks the eval data matches the
  document, and checks the scoring maths with hand-made vectors.

Reading order: `docs/RAG.md`, then `app/services/retrieval_eval.py`, then its
test, then run the script yourself with `--verbose`.

Findings worth remembering: smaller chunks ranked the right passage higher on
this document; searching inside the right Item helped; the real model beat the
keyword-only fake by a wide margin; and similarity scores cannot tell an
answerable question from an unanswerable one, so there is no score cutoff for
"not found".

## Slice 6 — the agent (LangChain / LangGraph)

### What was added

- `python -m app.agent "question"`: a command-line agent. It is a client of the
  API (its own HTTP calls, timeouts and key), not code inside the service.
- Five tools (`app/agent/tools.py`): `list_themes`, `screen_theme`,
  `get_company_score`, `ingest_10k`, `generate_brief`. `get_company_score` needed
  a new endpoint, `GET /companies/{ticker}/score`. `list_themes` was added
  because the agent must not guess theme slugs. There is no heat-index tool.
- `app/agent/api_client.py`: the HTTP client, with the retry and backoff rules.
- `app/agent/runner.py`: runs LangGraph's `create_agent`, enforces the step
  limit, turns model failures into results, and traces every step.
- `app/agent/trace.py`: in-memory trace, log lines, and a JSON-lines file per run.
- `app/agent/prompt.py`: the system prompt, which holds the honesty rules.
- `app/agent/eval.py` + `data/eval/agent_questions.yaml`: runs the real model on
  seven questions and checks which tools it used and whether it admits limits.
- 50 new tests across five layers (see `docs/AGENT.md`).

### Reading order

1. `docs/AGENT.md`, then `app/agent/prompt.py` (the rules the model is given).
2. `app/agent/tools.py`: start with `build_tools`'s `wrap` decorator, then one
   tool, then the `StructuredTool.from_function` list at the bottom.
3. `app/agent/api_client.py`: `_request` is the retry loop.
4. `app/agent/runner.py`: `run_agent`, then `_record_step`.
5. `tests/unit/agent_fakes.py`, then `test_agent_runner.py`.
6. `test_agent_anthropic_wiring.py` (the real model class against a fake server).
7. `tests/integration/test_agent_end_to_end.py`.

### Concepts introduced

- **Tool calling**: the model never runs anything. It returns a structured
  request ("call `screen_theme` with these arguments") that follows the schema we
  gave it, our code runs the tool, and the result goes back as a message.
- **An agent is a loop with a stop condition**: `create_agent` builds a small
  LangGraph state graph with a "model" node and a "tools" node. State is the
  list of messages. `recursion_limit` counts node visits, so a limit of `2n + 1`
  allows `n` tool rounds and the final answer.
- **Dependency inversion for the model**: the runner takes any `BaseChatModel`.
  Tests pass `ScriptedChatModel`; the CLI passes `ChatAnthropic`. Same idea as the
  other client interfaces in this repo.
- **Failures as data**: tools never raise to the model; they return
  `{"ok": false, "error": {...}}` so the model must report them.
- **Idempotency decides retries**: a request that may have done its work (a
  timeout on a write) is not repeated; one that never arrived (connection
  refused) is.
- **Streaming graph updates** (`stream_mode="updates"`): yields each node's
  output as it happens, which is how the trace is written live.

### Things worth knowing

- **First live run done (2026-11-01), on synthetic data.** The seven eval
  questions pass: tool choice was right and the agent declined what it has no
  tool for. Two fixes came out of it (an over-broad phrase check, and a cap on
  brief items that hid content). See `docs/AGENT.md`. Real filings and repeated
  runs are still untested.
- **A test double bug taught something real**: the scripted model reused one
  message, so LangGraph saw the same tool-call id twice and believed it was
  already handled. Real models issue new ids every time; the fake now does too.
- **The step limit stops a fourth request before it runs.** With `max_steps=3`
  three rounds execute; the model's fourth tool request is never executed. The
  "what was done" message only lists tools that really ran.
- **Tool descriptions are prompts.** The model chooses tools from the name,
  description and schema. `screen_theme`'s description steers it to
  `get_company_score` when one company is enough.
- **Cost grows with rounds**: every round resends the whole conversation, so
  large tool results are paid for again on every later step. That is why
  `compact_brief` exists.
- **Injection surface**: briefs quote filing text. See `docs/AGENT.md`.

## Slice 7 — README, architecture diagrams, error handling, limitations

### What was added

- A rewritten `README.md`. It had grown one section per slice and had started to
  contradict itself (it still promised "a hot/cold reading per theme"), so it was
  reorganised instead of appended to: architecture, quickstart, an endpoint table,
  configuration, key decisions, error handling, safety, known limitations,
  testing, and a map of the docs.
- Four Mermaid diagrams: the components, the company-to-brief flow, the agent
  loop, and the data model. GitHub draws them from the text.
- An error-handling section (the one JSON shape, a status table, how each kind of
  failure is handled), a safety section, and a known-limitations section.
- `tests/unit/test_readme.py`: fails if the README names a file, an error class or
  an endpoint that does not exist, or loses its diagrams.

### Reading order

1. `README.md`, top to bottom, with `/docs` open in the browser (the running API).
2. The error table next to `app/core/exceptions.py` and `app/core/error_handlers.py`.
3. The configuration tables next to `app/config.py` and `.env.example`.
4. `tests/unit/test_readme.py`.

### Concepts introduced

- **Diagrams as code** (Mermaid): the diagram is text in the repository, reviewed
  and versioned like code, instead of an image that goes stale. Four kinds were
  used: `flowchart`, `sequenceDiagram`, `erDiagram`, and `subgraph` to group boxes.
- **Documentation as a tested artifact**: the README's concrete claims are checked
  by tests, so a rename or a removed endpoint fails CI instead of leaving a lie.
- **Inspecting routes at runtime** (`app.routes`): FastAPI exposes every registered
  route with its path and methods, so a test can compare the code with the docs.
  Similar to reading Spring's request mappings or ASP.NET's endpoint data source.
- **One error shape, one handler**: every `AppError` subclass maps to a status in
  one place. The table in the README is the contract callers rely on.
- **Writing limitations down**: a limitation you have listed is a decision; one
  you have not is a surprise for the next reader (or for you in production).

### Things worth knowing

- **The diagrams were checked with Mermaid's own parser** (version 11, run locally
  in Node), and the check was confirmed to reject a broken diagram. It is not part
  of CI, so a future edit could break rendering; opening the README on GitHub is
  the real test.
- **The guard test checks names, not truth.** It proves the README does not name
  things that are gone. It cannot prove a sentence such as "the service does not
  retry" is still correct. Limitations and behaviour still need a human read.
- **`/health` still returns a raw 500 when the database is down.** The code comment
  says this would be fixed in Slice 1; it never was. It is listed as a limitation
  and is the subject of your Slice 0 exercises, so it was left alone.
- **"37 seeded names"** comes from counting the seed files (8 + 6 + 5 + 6 + 6 + 6).
  If you add a theme, update the README; no test checks that number.

## Brief cache (added after Slice 7)

An LLM-written brief costs five model calls. Rewriting an identical one on every request was wasted money, and nothing showed what a brief cost. This adds storage and cost reporting.

### What was added

- A `brief` table (migration `0005`): the sections as JSON, the model that wrote them, a hash of everything they depend on, and the tokens it cost. Deleted with its filing (`ON DELETE CASCADE`).
- `POST /companies/{ticker}/brief` now returns a stored brief when there is one (`cached: true`, no model call). `?refresh=true` rewrites it. Extractive briefs are free and are never stored.
- `input_tokens` and `output_tokens` on every brief response; a stored brief keeps showing what writing it originally cost.
- `LlmClient.complete` now returns an `LlmResult` (text plus token counts), and the Claude client reads the `usage` block.
- `app/services/brief_cache.py`: the cache key. `app/repositories/brief_repo.py`: storage.

### Reading order

1. `app/services/brief_cache.py`: what a brief depends on, and why each part is in the key.
2. `app/services/brief_service.py`: `generate_brief` (lookup, generate, store) and `_store`.
3. `app/models/brief.py` and `alembic/versions/0005_create_brief_table.py`.
4. `tests/unit/test_brief_cache.py`, then the "storing LLM-written briefs" tests at the end of `tests/integration/test_brief_endpoint.py`.

### Concepts introduced

- **Cache keys are about correctness, not speed.** The hard part is not storing a result; it is knowing when it is stale. The key is built from everything the output depends on: the filing, the model, the stored figures, the brief config and the prompt. Change any of them and the old row simply stops matching. No expiry timer is needed, and none is used.
- **Hashing canonical JSON** (`json.dumps(..., sort_keys=True)` then `sha256`): the same content always gives the same key, whatever order a dict or list arrived in.
- **A manual version in the key** (`BRIEF_LOGIC_VERSION`): some changes, like how sources are built in code, cannot be hashed. A constant you bump covers them. Forgetting means stale briefs, so it is documented where it lives.
- **`pydantic.TypeAdapter` on plain dataclasses**: converts our dataclasses to JSON and back, nested ones and dates included, with no hand-written `to_dict`. The closest Java/C# equivalent is a JSON serializer configured for your record types.
- **`JSONB` columns**: Postgres stores the sections as queryable JSON, so a cache hit needs no joins and no reconstruction.
- **`expire_on_commit`**: after `db.commit()` SQLAlchemy marks loaded objects stale, and the next attribute read queries the database. `_store` reloads the two objects the route still reads, in the worker thread, so the event loop never makes a surprise query.

### Things worth knowing

- **Tests for a cache must prove it can fail.** Two mutations were tried: disabling the lookup, and making the key ignore the figures. Each made the relevant tests fail, and restoring the code made them pass.
- **A cached brief is not time-limited.** If the model improves, nothing refreshes it. Use `refresh=true`.
- **A failed generation stores nothing**, so the next request really generates.
- **Tokens spent on rejected claims are still counted**, since the provider bills for them.
- **The integration tests share your dev database** and delete the filings they create, which wiped the LEU filing you had ingested. The README now warns about it; a separate test database is on the ideas list.
- **The first measurement corrected an estimate:** one brief used about 2,600 input and 1,600 output tokens, well below the 7,000 input I had guessed. Measure before you budget.

## Quarterly figures and data freshness (added after Slice 7)

A brief built only from a 10-K describes the company as of its last fiscal year end. For LEU, on 1 November 2026, that meant 31 December 2025: ten months old, with a Q1 and a Q2 report already filed. This adds those.

### What was added

- `data_notice` on every brief: one sentence saying which reports the numbers come from and how old they are.
- `extract_quarterly_facts` (`app/services/xbrl_facts.py`): finds the latest 10-Q in SEC's company-facts payload and takes its balance-sheet values at the quarter end and its year-to-date flows with the same period a year earlier.
- Four columns on `financial_fact` (migration `0006`): `source_form`, `source_accession`, `source_filed`, `fiscal_period`, so every number says which report it came from. Existing rows were backfilled as annual.
- `quarterly_sources` (`app/services/brief_sources.py`): balance sheet vs. the fiscal year end, year to date vs. the same period last year, and trailing twelve months, all arithmetic in code, each citing its figures.
- `POST /companies/{ticker}/financials/ingest` now fetches again each time and replaces the stored figures; the response has `latest_quarter`.
- The fixture SEC client now includes a Q1 2026 10-Q laid out like a real one.

### Reading order

1. `extract_quarterly_facts` and `_pick_quarterly` in `app/services/xbrl_facts.py`, with the docstring on what a 10-Q contains.
2. `tests/unit/test_xbrl_quarterly.py`: one test per awkward layout.
3. `quarterly_sources` and its three helpers in `app/services/brief_sources.py`.
4. `ingest_financials` in `app/services/financials_service.py`.
5. `tests/integration/test_brief_endpoint.py`: "a newly filed quarter makes the stored brief stale".

### Concepts introduced

- **Read the real data before designing for it.** The first design came from reading what SEC holds for LEU: a 10-Q repeats the fiscal year end as a comparative balance sheet, lists several periods for each flow (the quarter, the year to date, each with a prior-year twin), and sometimes includes stray older quarter ends. The rules (take the quarter end only; take the *longest* period ending there; match the twin by span within a tolerance) came directly from that.
- **Trailing twelve months** = last fiscal year + year to date - the same period last year. It is only valid when the year to date begins right after that fiscal year ends, so the code checks the dates (a week of slack for 52/53-week years) and says nothing rather than add periods that do not join up.
- **Freshness belongs in the cache key.** The stored figures are part of a brief's cache key, so ingesting a new quarter makes the old brief stale by itself, with no flag and no timer.
- **Refetch vs. cache**: annual figures never change, but a new 10-Q appears every quarter, so "fetch once" became "fetch each time and replace" (one polite request to SEC).
- **Ordering is behaviour.** The agent sees only the first items of a section, so putting the quarterly lines last had hidden the newest data from it. They now come first.

### Things worth knowing

- **Verified against SEC's own numbers.** For LEU's Q2 2026 10-Q the code gives revenue for H1 of $252.8M against $227.6M, trailing-twelve-month revenue $473.9M, net income $48.5M, and operating cash flow of -$55.0M. All match arithmetic done by hand from the raw payload.
- **What the new numbers show about LEU:** H1 2026 revenue is up 11%, but net income is down 52% and operating cash flow is negative, against a profitable, cash-generating FY2025. Last year's numbers alone would have missed that.
- **Only figures are read, not the 10-Q's text.** Risk-factor and MD&A changes since the 10-K are not seen.
- **A new quarter is noticed only when the financials ingest is run again.** Nothing checks on a schedule.
- **There is no standalone Q4.** A fiscal year's fourth quarter is not a 10-Q; trailing twelve months covers it implicitly.
- **Two mutations were tried:** letting trailing twelve months ignore whether the periods join up, and picking the shortest period instead of the longest. Each made the matching test fail.

## Retrieval tuning on a real filing (added after Slice 7)

The brief's passages were weak on a real 10-K, so the retrieval was tuned with evals instead of by feel.

### What was added

- `data/eval/real_leu_questions.yaml`: 17 questions about LEU's real 10-K, each with an answer phrase copied from the filing, split into 9 `tune` and 8 `holdout`.
- `data/eval/real_leu_brief_queries.yaml`: for each brief section, the passages that belong in it and alternative wordings of its search query.
- `app/scripts/tune_retrieval.py`: the eval harness for five ablations (chunk size, query prefix, overlap, top-k, query wording). `app/scripts/fetch_filing_html.py` downloads the filing (git-ignored).
- The harness gained multi-phrase answers, the tune/holdout split, a query prefix option, and a count of answers cut in two by a chunk boundary.
- `config/brief.yaml`: the business-summary and revenue-drivers queries were rewritten.

### Reading order

1. "Tuning on a real filing" in `docs/RAG.md`.
2. `app/scripts/tune_retrieval.py`, then the two YAML files it reads.
3. `app/services/retrieval_eval.py` (`evaluate`, `EvalSummary.where`).

### Concepts introduced

- **Evals**: a scored test of AI behaviour. An **eval set** holds the cases; the **eval harness** runs them and applies **metrics** (hit rate @k, MRR). All of these have entries in the guide's Jargon tab.
- **Tune / holdout split**: choose settings on one group of questions and check them on the other, so a gain is not just overfitting to the questions you tuned on.
- **Ablation**: change one factor at a time and compare. Five were run; four changed nothing worth keeping.
- **Ground truth from the document itself**: the answer phrases come from the filing's text, and the runner refuses to start if any phrase is missing from it.
- **Generalisation check**: query wordings were chosen and scored on the same passages, so they were then read against a second company's filing before being adopted.

### Things worth knowing

- **A synthetic result can mislead.** On the synthetic filing smaller chunks won and 1,500 was worst. On the real filing 1,500 was as good as any size and 400 was worst. The synthetic document had short, tidy paragraphs; real ones are long and dense.
- **Most ideas did not help.** The query prefix, overlap and a larger chunk size were measured and not adopted. The change that mattered was the wording of three search queries, and one of them did not hold up on the second company, so it was left alone.
- **A bias worry that turned out not to matter:** long answer phrases can be cut by a chunk boundary and unfairly penalise small chunks. They were shortened and the numbers did not change; the count of split answers stayed at zero.
- **Scores are noisy at this size.** 17 questions means one question is 11 to 12 points.

### Closing the last retrieval gap (changes vs. prior year)

- `app/scripts/tune_section.py` and `data/eval/real_changes_section.yaml` test search-query wordings for one brief section across three real filings (LEU, BWXT, SMR), and also test **multi-query retrieval**: run two queries and merge the rankings with **reciprocal rank fusion**.
- A new metric, **coverage**: how many *different* right answers appear in the top results. Rank alone would have picked a cash-flow-only query, which ranks first but covers one answer of three.
- Adopted: a **statement-style query** (written the way the filing words a change, with the numbers blanked) and `top_k` 4. On the real LEU brief the passages went from pension paragraphs to the net income and operating cash flow explanations.
- Merging two queries did not beat the best single query, so it was left out of the app.
- Honest weakness: on SMR the new wording ranks the right passage first but covers fewer different answers than the old one in the top 4. Its Item 7 is only 24 chunks.
- A **generalisation check**, again: the wording was chosen using two filings and read against a third; the third showed the weakness above, which is why it is written down.

## The web page (Slice 8, step 1)

### What was added
A browser page at `/ui` where you type a request and the agent runs. It lives in `frontend/` and is
a black box by design (see the Frontend section of `CLAUDE.md`); what matters for you is how the
backend serves and supports it.

### Reading order
1. `app/main.py`: `create_app` mounts the built files with `StaticFiles` when `frontend/dist` exists.
2. `tests/unit/test_ui_mount.py`: the page loads without a key, the API still needs one, and a
   missing build just means no `/ui`.
3. `Dockerfile`: a multi-stage build. Stage one (Node) builds the page, stage two (Python) copies
   only the output, so the API image has no Node in it.
4. `docs/FRONTEND.md` for the frontend's pieces.

### Concepts introduced
- **Static files from the API.** `app.mount("/ui", StaticFiles(...))` attaches a whole sub-application at
  a path. (Spring Boot comparison: files under `static/` are served automatically; here it is explicit.)
- **Same origin.** The page and the API share one address, so the browser sends no CORS preflight and
  nothing needs allow-listing.
- **Multi-stage Docker builds.** The same idea as building in one CI step and shipping only the artifact.
- **A dev proxy.** `npm run dev` runs the page on port 5173 and forwards API paths to port 8000, so
  development looks like production.

### Things worth knowing
- The page loads without the API key; only its calls to the API carry it. The key is therefore
  visible to anyone using the page, which is why real authentication comes next.
- `/agent/ask` blocks until the run finishes. A streaming endpoint is the next backend change if the
  page should show steps as they happen.

### Getting a brief without the agent (Slice 8, step 2)

#### What was added
`GET /companies/{ticker}/profile` (is a valid brief stored, and if not, what would a build do and cost?),
`POST /companies/{ticker}/profile` (return the brief, running whatever is missing), and
`GET /companies` (the known tickers, for suggestions). The page's "Get a brief" panel uses them.

#### Reading order
1. `app/services/brief_service.py`: `find_stored_brief` uses the same cache key as `generate_brief`, so
   "stored" means exactly "this request would be free". `_from_stored` is shared by both.
2. `app/services/profile_service.py`: `steps_needed` (what is missing, in order), `build_profile`
   (runs the steps, then the brief), `estimate_brief_tokens` (the average of earlier briefs).
3. `app/routers/companies.py`: the three endpoints; `to_brief_response` is now shared.
4. `tests/integration/test_profile_endpoint.py`: the second request makes no model call, the status
   endpoint costs nothing, a never-screened company is screened first, a rejected one is refused.

#### Concepts introduced
- **A deterministic workflow beside the agent.** The agent decides each step with model calls; this
  does the same fixed steps in code, so the only model cost left is the brief itself.
- **A read-only check before a costly write.** The GET reports what a POST would do and cost, so a
  person confirms before anything is spent (a "dry run").
- **Idempotent steps.** Each step is skipped when its result already exists, so repeating the request
  is safe and cheap.

#### Things worth knowing
- With `BRIEF_PROVIDER=extractive` nothing is ever stored, so the brief is free but rebuilt each time.
  Stored briefs only exist when the provider is `claude`.
- The agent's `generate_brief` tool still writes a brief silently if none is stored. Only the page's
  Build button asks first.

## A separate test database

### What was added
The test suite now runs against its own database, so running it can no longer overwrite real screens
or delete real filings and stored briefs.

### Reading order
1. `tests/conftest.py`: it computes the test database's name (`<name>_test`), refuses anything not
   named that way, points the app's settings at it, then creates and migrates it at the start of a run.
2. Run `pytest` twice and compare row counts in the app's database before and after: they do not change.

### Concepts introduced
- **Test isolation.** Tests must not depend on, or damage, anything outside themselves. A shared
  database made every run destructive.
- **A guard against your own mistakes.** The run stops before any test if the database is not named
  like a test database, so a wrong URL cannot wipe real data.
- **Why in a conftest, at import time.** The app builds its database engine when it is first imported.
  Settings have to change before that, so this runs at the top of `conftest.py`, not in a fixture.
  (Spring comparison: a test profile that points at its own schema.)
- **Migrations as part of test setup.** Running `alembic upgrade head` each time keeps the test schema
  current with no manual step; it does nothing when already current.

### Things worth knowing
- This is not staging: it is an empty, throwaway database that only the tests use.
- Real data (briefs, filings, the latest screens) is safe from test runs, and nothing needs restoring afterwards.

## The valuation report, slice A: data and history (Steps 1-2)

The target form is the TSLA valuation report (`TSLA — Valuation Report.md`), a worked solution:
for each step, what we do, why, the formula, the substitution with real numbers, the result.
Slice A builds its first two steps. It is deliberately **not** RAG: every number is arithmetic on
structured data, so it is plain code with no model call.

- **Where the numbers come from.** `app/services/history_facts.py` reads SEC's XBRL company-facts
  payload (the same one the brief uses) but keeps the whole history, about eleven fiscal years,
  not one filing. `config/valuation_history.yaml` lists the tags per metric, in priority order:
  an old year can come from an older tag name than a recent one (`SalesRevenueNet` before 2018).
- **Trailing twelve months (TTM)** = last fiscal year + this year's year-to-date - last year's
  same year-to-date, both from the latest 10-Q. A 10-Q holds the year to date, and the fourth
  quarter exists only inside the 10-K, so summing four quarters directly is not possible.
- **The arithmetic** (`history_calc.py`): FCF = OCF - CapEx, FCF - SBC, owner earnings =
  OCF - D&A - SBC, growth rates (CAGR), ROIC, net cash, years FCF fell, dilution. Missing input,
  missing output (`None`). A growth rate from or to a non-positive number is "not computable",
  not a number. Each block also returns its substitution as text ("FCF 2025 = 14.747 − 8.527 =
  6.220"), so a figure can be checked by hand.
- **Anomaly rules** (`history_anomalies.py`): five rules that only detect and describe (tax
  benefit, CapEx surge, cover-page vs balance-sheet share count, debt mismatch, share counts not
  adjusted for splits). Anything that needs judgment ("this one-off was a tax benefit") is a later
  language-model step that fills `explanation`, with a citation. The share count used per share
  is the cover-page one; a mismatch with the balance sheet is shown, never resolved silently.
- **Golden test.** `tests/unit/test_history_calc.py` feeds the report's own inputs
  (`tests/fixtures/tsla_2026_11_29.json`) and checks every figure of Step 2 against the number
  printed in the report, including the whole summary table.

**Known limits, stated plainly**
- The XBRL tag aliases in the YAML are **not verified against a real Tesla payload**. The golden
  test proves the formulas, not the tags. A real run may show missing metrics; that is what
  `metrics_missing` is for.
- **No price.** The market-data clients return fundamentals, not a quote, so Step 1's price row is
  reported as missing (it is needed from Step 5 on).
- XBRL share counts are as reported at the time, not split-adjusted; a jump of 1.8x or more is
  flagged and share growth is not computed.
- Fiscal years are named after the calendar year their last day falls in; a 52/53-week year that
  ends in early January would be named one year late.
- Nothing is stored and nothing is cached: each request reads SEC again.

## The valuation report, slice C: assumptions, DCF, margin of safety, reverse DCF (Steps 3-6)

- **The assumption ledger** (`valuation_assumptions.py`) is the one place judgment enters. Every
  assumption (A1 cash-flow base, A2/A3 growth, A4 discount rate, A5 terminal multiple, A6 shares,
  A7 net cash) has a value, a reason and a source: a **rule default** from `valuation_model.yaml`
  or an **override**. The code validates every value: outside its usual range it needs a written
  reason, and some bounds are never crossed. The same gate will check a model-proposed adjustment.
- **DCF** (`valuation_dcf.py`): project the cash flow 10 years (growth g1 for 5, g2 for 5), discount
  each year by (1 + r)^t, add a terminal value (year-10 FCF × M, discounted), add net cash, divide by
  shares. The terminal value is usually more than half of the total, which is why it is the fragile part.
- **Reverse DCF**: the same function run backwards. Bisection (test the midpoint, keep the half that
  still contains the target) finds the constant growth at which the DCF equals the price. It answers
  "what must the market believe?" without guessing the future.
- **Golden tests** feed the TSLA report's judgment calls through the ledger as overrides and
  check base $49.81, bear $17.70, bull $315.06, both sensitivity grids, margin of safety −703%
  and reverse growth 41.59%. The defaults are tested on their own.
- **Live data does not reproduce 49.81** because SEC's D&A and debt differ from Alpha Vantage's
  (see `docs/DECISIONS.md`); the formulas are the same.

## The valuation report, slice D: Steps 7-11

- **Inversion** (Munger): ask what ruins the investment instead of what makes it work. Three DCFs
  (bear, base, bull) with their own cash-flow base, growth and terminal multiple; a probability-weighted
  expected value; a maximum buy price (E[V] × 0.7); and four pass/fail rules on the numbers. The
  default probabilities (25/50/25) are placeholders the reader is meant to change.
- **Moat** is the one step where a rule only *proposes*: ROIC above 15% in most years is the
  evidence, but the rating, the sources of the advantage and the threats are judgment. A rating that
  differs from the rule needs a written reason, the same gate as the ledger.
- **Buffett's dollar test**: did each retained dollar create at least a dollar of market value?
  (market cap added) / (equity added). It uses the market price as the judge, which is its weakness.
- **Graham's seven criteria** score pass 1, partial 0.5, fail 0. Most growth companies score near
  zero: it rewards a stable past. A missing input is "not testable", never a guess.
- **The summary reads the sensitivity grids**: which assumption moves the value most is simply the
  largest difference between the grid's ends, so the claim can be checked against the table.
- **Live Tesla vs. the report.** Graham still scores 1.5 of 7 and the dollar test passes, but the
  DCF values differ from the report's (D&A and debt come from SEC, not Alpha Vantage).

## The valuation report, slice B: the document

- **One document model.** Each step builds plain objects (`Block`, `Table`, `Step`); the Markdown
  renderer and the web page both read those objects. That is why adding Steps 7-11 needed no new
  rendering code, and why short mode is one function (`shorten`) that blanks two fields.
- **Short mode** is a property of the document, not of the arithmetic: the same numbers, less teaching.
- **`format` and `mode` are query parameters** on one POST endpoint; FastAPI returns the Markdown as a
  plain `Response` and skips response validation for it.

## The job audit trail (an observer on top of the job)

- **The problem it solves.** An in-memory job disappears on restart, and a UI error message is gone once the
  page is refreshed. A table that records each job answers "what happened?" with one SQL query.
- **Observer pattern.** The job announces events (`created`, `stage`, `finished`) to registered listeners and
  does not know what they do. The audit is one listener. In Java/Spring this is an `ApplicationListener`; in
  .NET, an event handler or a domain-event subscriber.
- **Open/closed principle.** Open for extension, closed for modification: the extension point is added once, and
  the next behaviour is a new class. It cannot be literally zero edits: something must say "the job ended, and
  here is why".
- **`Protocol`** is Python's structural interface: any class with the right methods qualifies, with no
  `implements`. That is why `JobAudit` does not inherit from anything.
- **A listener must not break what it watches.** `notify` catches each listener's exception and logs it.
- **`lifespan`** is FastAPI's startup/shutdown hook (like `IHostedService` in .NET or a Spring
  `ApplicationRunner`). The audit registers there and closes the books on jobs a restart cut off.
- **One clock.** Rows that are compared must be stamped by the same clock. The database's `now()` is the one
  source here; mixing Python's clock with it lost a join in the first version.

## Deleting a product (2026-12-05)

- **Delete by following references, not by guessing.** The order was: list every file that mentions the old
  concept, delete the leaves (routers, models), let `mypy` and `ruff` show what still pointed at them, then fix
  the tests. About a fifth of the tests were for features that no longer exist and went with them.
- **A README guarded by a test** (`tests/unit/test_readme.py`) catches the docs that still describe deleted
  endpoints: the failing test was the checklist.
- **A migration that drops tables is one-way in practice.** The downgrade can recreate the tables, not the rows.
- **One writer, many readers.** Only the valuation stores the 10-K; the brief and Ask only read. That removed
  a whole class of "who ingests?" bugs and the gate that decided who could.

## Storing what you already downloaded

- **Do not throw away work you paid for.** The research agent downloaded and embedded a 10-K (about 25 s)
  every time, then discarded it. Reusing the ingest that already existed made it a stored copy: the second
  request took 0.5 s. The change was a few lines because the ingest was already a separate, tested service.
- **A precondition (a gate) belongs to the product it serves.** "Ingest only for screened companies" was true
  for the old theme screener and wrong for the valuation product. Rules left over from an old product show up
  as errors the new product's users cannot explain.
- **Fail open on an optimization.** Storing the 10-K must never stop the report, so a failure there falls back
  to the old behaviour (read it from memory) and logs a warning.
- **Create the row when the data needs it.** `ensure_company` adds the company from SEC's list the first time a
  stored valuation needs its 10-K: a lazy "get or create", like `FirstOrDefault` plus `Add` in EF Core.
- **Tests must create their own prerequisites.** The brief tests passed by accident because earlier tests left
  valuation rows behind; `tests/integration/stored_valuations.py` makes each test store the row it needs.

## The Claude step of the valuation report

- **Three jobs, three different shapes.** Research is an *agent loop* (the model chooses tools over
  several turns). The assumption step is one structured call. The writer is one big call with a
  validator behind it. Use the simplest shape that does the job; only the first needs a loop.
- **The loop is a `while`.** Ask, run the tools the model asked for, send the results back, repeat,
  with caps on turns, searches and dollars. A cap that lives in the loop (not in a prompt) cannot be
  talked around.
- **Tool use as structured output.** The final answer is a tool call (`submit_research`) whose input
  schema is the format you want. The code validates it and, if wrong, returns an error the model can
  read and fix. This is how to get JSON you can trust without regexing prose.
- **Prompt caching** is a prefix match. Keep the system prompt identical (nothing dated or
  company-specific in it), and move one cache marker to the newest block each request, so everything
  already said is read at a tenth of the price. `usage` tells you what was read from the cache.
- **Server tools** (web search) run on the provider's side inside one request; their results come
  back as blocks you must send back unchanged. `pause_turn` means "continue", not "done".
- **Never let the model do the arithmetic.** Code computes; the model chooses inputs and writes words.
  The validator then checks every number in the words against the computed ones, retries once, and
  marks what still fails. Trust, but verify mechanically.
- **Model proposes, code disposes.** The model's assumption changes pass the same range gate as a
  user's, a user's value always wins, and an out-of-order scenario is dropped rather than repaired.
- **Fakes make this affordable.** 40+ tests exercise the whole thing, including the caps and the retry,
  with no key and no cost. The fake is an implementation of the same interface, in the same way a
  mock repository stands in for a database in Spring or .NET.
