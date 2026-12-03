"""Test setup that has to happen before any test module imports the app.

Two protections, both applied here because module-level code in a conftest runs before the app's
engine and settings are used:

1. Tests run against their OWN database, never the one the app uses. The integration tests delete
   filings, screen every theme and write fixture data, which would destroy real data in a shared
   database. The test database is the configured one with `_test` added to its name, created and
   migrated automatically.
2. Tests screen with the synthetic market data provider, whatever `.env` says.

(pytest comparison to Spring/.NET: this is the equivalent of a test profile pointing at its own
schema, plus a safety check that refuses to run against anything not named like a test database.)
"""

import os
import re
import subprocess
import sys
import warnings
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app.config import settings

REPO_ROOT = Path(__file__).resolve().parent.parent


def _test_database_url() -> str:
    """TEST_DATABASE_URL if set; else the configured URL with `_test` added to the database name."""
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return explicit
    url = make_url(settings.database_url)
    name = url.database or ""
    return url.set(database=name if name.endswith("_test") else f"{name}_test").render_as_string(
        hide_password=False
    )


TEST_DATABASE_URL = _test_database_url()
_TEST_DB_NAME = make_url(TEST_DATABASE_URL).database or ""

# The guard that matters: if this ever pointed at the real database, stop before any test runs.
if not re.fullmatch(r"[A-Za-z0-9_]+_test", _TEST_DB_NAME):
    raise RuntimeError(
        f"Refusing to run tests against database '{_TEST_DB_NAME}': a test database's name must "
        "end in '_test' (set TEST_DATABASE_URL, or let it be derived from DATABASE_URL)."
    )

# Point the app at the test database. The engine is built from this when `app.db.base` is first
# imported, which happens after this file, so no test can reach the real database.
settings.database_url = TEST_DATABASE_URL
# Subprocesses (the migrations below) read settings from the environment, which beats `.env`.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

# Every test screens with the synthetic provider. Settings are read from `.env`, so a developer who
# switches MARKET_DATA_PROVIDER to a real provider would otherwise make the whole suite call that
# provider over the network and get different (real) numbers. Tests that want another provider
# override the `get_market_data_provider` dependency instead.
settings.market_data_provider = "fixture"
settings.price_provider = "fixture"  # the valuation report never reaches Yahoo from a test


def _ensure_database() -> None:
    """Create the test database if it is missing, then bring it to the latest migration.

    Always runs the migrations (a no-op when current), so a new migration is picked up by the next
    test run with no manual step.
    """
    url = make_url(TEST_DATABASE_URL)
    maintenance = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with maintenance.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": _TEST_DB_NAME}
            ).scalar()
            if not exists:
                # The name was checked against a strict pattern above, so quoting it is safe.
                connection.execute(text(f'CREATE DATABASE "{_TEST_DB_NAME}"'))
    finally:
        maintenance.dispose()
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="session", autouse=True)
def test_database() -> None:
    try:
        _ensure_database()
    except OperationalError as exc:
        # Unit tests need no database, so a stopped Postgres must not fail them. Integration tests
        # that need it will fail with the connection error themselves.
        warnings.warn(f"Could not prepare the test database '{_TEST_DB_NAME}': {exc}", stacklevel=1)
