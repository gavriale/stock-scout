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
