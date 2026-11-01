# CLAUDE.md

Context for working in this repo. Full brief: `kickoff_prompt.md` — read it
first if you haven't.

## Working style

- Teaching codebase for a backend engineer (C#/.NET, Java/Spring) learning
  Python + agentic AI. Optimize for readable, conventional, line-by-line
  explainable code. Boring beats clever.
- Build in vertical slices (see `kickoff_prompt.md`). Finish a slice, run
  tests, commit, update `docs/LEARNING.md` and `docs/YOUR_TURN.md`, then
  **stop and wait** — don't start the next slice unprompted.
- Where Python idioms differ from Java/C# (`Depends` DI, Pydantic
  validation, context managers, async, comprehensions), add a short comment
  noting the difference.
- Every optimization gets an **Optimization record** in `docs/guide.html`, under the
  tab it belongs to, in the same change: what was optimized, why, how the approach
  was chosen, why this way and not another, which known issue it solves, the result
  (say what was *not* measured) and the trade-off. Use AI-engineering terms and add
  every new term to the guide's Jargon tab. Run `npm run check` in
  `docs/guide_checks/` after editing the guide.
- Never fabricate financial data or filing content. Missing data is
  represented as missing, not guessed.

## Stack & layering

- Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (sync), Alembic,
  Postgres + pgvector.
- Async is used only for outbound HTTP calls (SEC, market data, LLM
  clients); the DB layer is sync throughout.
- Layering: routers -> services -> repositories, DI via `Depends`. Pydantic
  schemas are kept separate from SQLAlchemy models.
- Every external call (SEC, market data, LLM) goes through a client class
  in `app/clients/`, so it can be mocked in tests.

## Commands

- `docker compose up --build` — run the full stack
- `docker compose exec api alembic upgrade head` — run migrations (inside
  the compose network)
- `docker compose exec api python -m app.scripts.seed_universe` — seed
  themes + companies from `data/themes/` and `data/universe/` (idempotent)
- `ruff check .` / `mypy app` / `pytest`
- Running `pytest`/`alembic` from the host instead of in Docker? Override
  `DATABASE_URL` to use `localhost` instead of `db` (see README).

## Guardrails

- Themes, scoring weights, and thresholds are config (YAML/.env), never
  hardcoded.
- The tool outputs research leads, not investment advice.
- If a brief instruction conflicts with a free-tier limit, say so and
  propose an alternative instead of silently working around it.
