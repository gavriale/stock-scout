# Kickoff prompt for Claude Desktop

Paste everything below the line into Claude Desktop (Claude Code) in an empty project folder.

---

## Who I am and how I want to work

I'm a backend engineer with 4 years of experience in C#/.NET Core and Java/Spring Boot. I'm moving to Python backend + agentic AI. I learn best by reading a real, working, industry-standard codebase and asking questions about it, then extending it myself.

So your job is to **build a complete, working, well-structured project for me to study**, not to teach me from scratch. Optimize for code that is readable, conventional, and explainable line by line. Prefer boring and idiomatic over clever. Where Python differs from Java/C# (dependency injection via `Depends`, Pydantic validation, context managers, async, comprehensions), use the idiom and add a short comment on the difference.

## The product: Small-Cap Theme Scout

An agent-driven tool that screens small/mid-cap US stocks (Russell 2000 universe) in a handful of themes, deep-dives the survivors via their 10-K, and gives a hot/cold reading per theme.

**Themes (v1):** AI, Quantum Computing, Nuclear Energy, Silicon Photonics, Robotics, Space. Themes must be config, not hardcoded, so adding a theme is a data change.

### Stage 1: Screen
1. Build the universe: Russell 2000 constituents (use the iShares IWM holdings CSV or a seeded CSV in `data/`; document the source and how to refresh it).
2. Tag companies to themes. Industry codes alone can't express "quantum" or "silicon photonics", so use a **curated seed list per theme** (YAML in `data/themes/`) plus keyword scoring on the company's SEC business description as a second signal. Store the tag source and confidence. Leave a clearly marked extension point for LLM-based classification, which I'll add myself.
3. Apply fundamentals filters: trailing earnings, P/E, debt-to-equity. **Important:** many small-cap names in these themes are unprofitable, so a hard "P/E below X" rule would eliminate almost everyone. Implement the screen as a **configurable scoring model**, not a pass/fail gate: handle null P/E explicitly, and include revenue growth, gross margin, cash runway (cash vs. burn) and D/E. All thresholds and weights live in config. Each company gets a score and a human-readable reason list ("passed: D/E 0.4 < 1.0; failed: negative EPS, but revenue growth 45% compensates"). Companies above the cutoff become `active`.

### Stage 2: 10-K ingestion and deep view
4. For an `active` company, fetch its latest 10-K from SEC EDGAR (respect their fair-access rules: a descriptive User-Agent header with contact email from env, max 10 req/s, caching).
5. Parse into sections (Business, Risk Factors, MD&A, etc.), chunk them with section metadata, embed them, and store them in **Postgres with pgvector** (one database, not a separate vector DB; explain this trade-off in the README).
6. Use a **local embedding model** (e.g. `bge-small` via sentence-transformers) so no extra API key is needed. Put it behind an interface so it's swappable.
7. On request, generate a company brief from the stored 10-K using retrieval + Claude: business summary, revenue drivers, key risks, balance-sheet health, and what changed vs. the prior year if available. Every claim in the brief must cite the source section/chunk. If the filing doesn't support a claim, the brief says so instead of guessing.

### Stage 3: Theme heat index
8. Compute a 0–100 hot/cold score per theme from a **transparent, deterministic formula**, not an LLM opinion. Suggested components, each normalized and weighted via config:
   - Relative price strength of the theme basket vs. IWM (e.g. 1m/3m)
   - Breadth: % of basket above its 50-day moving average
   - Volume trend vs. the 90-day average
   - News sentiment (optional, behind a flag)
9. Persist each day's index so I can see history. Expose component breakdowns, so the number is always explainable.

### The agent
10. A LangChain agent (tool-calling) that uses **the FastAPI service as its tools**: `screen_theme`, `get_company_score`, `ingest_10k`, `generate_brief`, `get_theme_heat`. It should handle real failure modes explicitly: HTTP timeouts, SEC being down, empty/garbled tool output, retries with backoff, and a max-steps guard. When a tool fails, the agent says so; it never invents data. Log the reasoning/tool trace so I can study it.
11. Example: "Which Nuclear Energy names pass the screen, brief me on the best one, and is the sector hot right now?"

### Data sources
- Fundamentals and prices: pick one free-tier-friendly provider, wrap it behind a `MarketDataProvider` interface, and implement it plus a **fake/fixture provider** for tests and offline dev. (I have an Alpha Vantage MCP connector available, but the app itself needs a normal API client and an env key.) Cache aggressively and respect rate limits.
- Filings: SEC EDGAR.
- State what free-tier limits mean for universe size, and design around it (e.g. incremental refresh, batch jobs).

## Technical standards (non-negotiable)

- Python 3.12, `uv` or `venv` + `requirements.txt` (pick one and explain)
- FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic migrations, Postgres + pgvector via Docker Compose
- Layered structure: routers → services → repositories, with dependency injection through `Depends`. Keep it as familiar as possible to someone from Spring/ASP.NET.
- Pydantic request/response models separate from DB models
- Consistent error handling: custom exceptions, global exception handlers, structured error responses
- Pagination on list endpoints; simple API-key auth
- Config via `pydantic-settings` and `.env` (provide `.env.example`; never commit secrets)
- Structured logging
- **pytest** with unit tests on the scoring/heat logic, mocked external APIs, and a few integration tests. I have no prior TDD/mocking experience, so write tests whose style I can copy.
- Ruff + mypy configured, GitHub Actions CI running lint and tests
- Dockerfile for the API; `docker compose up` brings up everything
- Every external call (SEC, market data, LLM) goes through a small client class so it can be mocked

## How to build it: this matters for me staying motivated

**Work in vertical slices, each ending with something I can run and see.** Do not build all the infrastructure first. Suggested order:

1. **Slice 0:** skeleton, Docker Compose, health endpoint, DB + first migration, CI green
2. **Slice 1:** one theme (Nuclear Energy), seeded universe, fundamentals, screening endpoint returning scored, explained results (this is the "it works!" moment)
3. **Slice 2:** all six themes via config
4. **Slice 3:** 10-K ingestion into pgvector + retrieval endpoint
5. **Slice 4:** brief generation with citations
6. **Slice 5:** heat index + history
7. **Slice 6:** the agent, with failure handling and trace logs
8. **Slice 7:** README, architecture diagram (Mermaid), error-handling and safety section, known limitations

After each slice:
- Run the tests and confirm they pass; make a git commit with a clear message
- Update `docs/LEARNING.md` with: what was added, a **reading order** for the new files, the 3–5 Python/FastAPI concepts used, and where it differs from Java/C#
- Add 2–3 items to `docs/YOUR_TURN.md`: small, well-scoped features for me to implement myself in that area (e.g. "add a new theme", "add an interest-coverage ratio to the screen", "add a `/themes/{id}/history` filter"), each with the files to touch and how to verify
- Then **stop and wait for me**. I'll read the code and ask questions before you continue. Don't run ahead to the next slice.

When I ask about code, explain it by pointing to the actual file and line, compare to the Java/C# equivalent when helpful, and say honestly if something is a trade-off or a shortcut rather than best practice.

## Guardrails

- Never fabricate financial data or filing content. Missing data is represented as missing.
- The tool outputs research leads, not investment advice. Put that disclaimer in the README and in the brief output.
- If a requirement here is unrealistic or conflicts with a free-tier limit, tell me and propose an alternative instead of silently working around it.
- Keep the scope as written. Put ideas beyond it in `docs/IDEAS.md`.

## Start

Before writing code, reply with: (a) the folder structure, (b) the data model (tables and key columns), (c) any decision above you'd change and why. Keep it short. Then, once I say go, begin Slice 0.
