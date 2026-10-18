# Your turn

Small, scoped exercises per slice. Each lists the files to touch and how to
verify it worked.

## Slice 0

1. **Add a `/version` endpoint.** Return `{"app_name": ..., "environment":
   ...}` from `app.config.settings`.
   - Files: new route in `app/routers/health.py` (or a new
     `app/routers/version.py` + register it in `app/main.py`).
   - Verify: `curl http://localhost:8000/version`; add a test in
     `tests/test_health.py` (or a new `tests/test_version.py`) asserting
     the JSON shape.

2. **Make `/health` fail loudly on a dead DB, on purpose.** Temporarily
   point `DATABASE_URL` at a port nothing is listening on, hit `/health`,
   and read the traceback FastAPI returns. Note what a real caller would
   see today (a raw 500) — this is the gap Slice 1's exception handlers
   will close.
   - Files: none to edit; `.env` only, temporarily.
   - Verify: you can explain, in your own words, why this is a shortcut
     and what you'd want instead.

3. **Write a test that exercises the DB failure path without touching
   `.env`.** Override the `get_db` dependency in a test (`app.dependency_
   overrides[get_db] = ...`) with one that raises, and assert `/health`
   returns a 500. This is your first look at FastAPI's dependency
   override mechanism, which later slices use heavily for mocking.
   - Files: `tests/test_health.py`.
   - Verify: `pytest -v` shows the new test passing.

## Slice 1

1. **Add an interest-coverage ratio to the screen.** A new optional field
   on `CompanyFundamentals`/`FundamentalsSnapshot`, a new entry in
   `config/scoring.yaml` under `components`, a new `_score_*`/`_reason_*`
   pair in `screening_service.py`, and a weight that still sums to 1.0
   across all components. Add fixture data for it so the endpoint
   actually exercises it.
   - Files: `app/clients/market_data/base.py`, `app/models/fundamentals.py`
     (+ a migration), `config/scoring.yaml`, `app/services/
     screening_service.py`, `app/clients/market_data/fixture.py`.
   - Verify: a new unit test in `tests/unit/test_screening_service.py`
     asserting the new component's reason string and its effect on score.

2. **Revisit the "unknown debt-to-equity scores 0" choice.** Right now a
   missing D/E is treated the same as the worst possible D/E, which is
   arguably unfair (see `docs/LEARNING.md`'s "deliberate design choice"
   note). Try an alternative: when a component is unknown, drop it from
   both the weighted sum and the weight total (renormalize over only the
   known components), instead of scoring it 0.
   - Files: `app/services/screening_service.py::score_company`.
   - Verify: update/add unit tests that pin down the new behavior for a
     company missing one component vs. missing all of them.

3. **Add a `source` filter to `GET /themes/{slug}/screen/latest`.** A
   query param (e.g. `?status=active`) that filters results before they're
   returned, reusing the existing pagination dependency's style.
   - Files: `app/routers/themes.py`, `app/repositories/screen_repo.py`.
   - Verify: `curl .../screen/latest?status=active` only returns active
     companies; add an integration test.

4. **Build a small eval set for the agent (prep for Slice 6).** Not
   implementable yet (no agent exists), but worth drafting now while the
   screening endpoint's real behavior is fresh: a handful of questions
   like "which Nuclear Energy names pass the screen?" paired with the
   known-correct answer (tickers + whether the agent should say the sector
   is hot/cold), so Slice 6 has something concrete to measure "did it pick
   the right tool and get the right answer" against.
   - Files: a new `docs/agent_eval_set.md` or `data/eval/nuclear_energy.yaml`
     — just capture the Q/A pairs for now.
   - Verify: nothing to run yet; this becomes Slice 6's test fixture.

## Slice 2

1. **Add a seventh theme.** Pick one (e.g. Cybersecurity, Biotech
   tools, Drones). Create `data/themes/<theme>.yaml` and
   `data/universe/<theme>_seed.csv`, with CIKs verified against SEC EDGAR
   and only 10-K filers. Add fixture entries for its tickers.
   - Files: the two new data files, `app/clients/market_data/fixture.py`,
     and the `THEME_SLUGS` list in `tests/unit/test_theme_configs.py`.
   - Verify: `pytest tests/unit/test_theme_configs.py`, then re-run the
     seed script and `POST /themes/<slug>/screen`.

2. **Throttle the Alpha Vantage calls.** `_load_fundamentals` fires every
   cache miss at once, which breaks the free tier's ~1 request/second pace.
   Add an `asyncio.Semaphore` (or a small delay) inside
   `AlphaVantageMarketDataProvider` so requests are spaced out.
   - Files: `app/clients/market_data/alpha_vantage.py`; the limit value
     belongs in `app/config.py` / `.env.example`, not hardcoded.
   - Verify: a unit test with a mocked `httpx` transport that records
     request timestamps and asserts the spacing.

3. **A cross-theme view.** Add `GET /screen/latest` returning the latest
   result for every theme, paginated with the existing dependency. Decide
   what to do about a company tagged to more than one theme.
   - Files: `app/routers/themes.py` (or a new router),
     `app/repositories/screen_repo.py`.
   - Verify: an integration test asserting results from at least two
     themes appear.
