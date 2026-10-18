import csv
from pathlib import Path

import pytest

from app.config import settings
from app.services.config_loader import load_theme_config

THEME_SLUGS = [
    "ai",
    "quantum-computing",
    "nuclear-energy",
    "silicon-photonics",
    "robotics",
    "space",
]


def _seed_rows(slug: str) -> list[dict[str, str]]:
    config = load_theme_config(slug)
    seed_path = Path(settings.universe_data_dir) / config.seed_csv
    with seed_path.open(newline="") as f:
        return list(csv.DictReader(f))


# parametrize is pytest's version of JUnit 5's @ParameterizedTest / xUnit's
# [Theory]: the test body runs once per value in the list, and each run is
# reported (and can fail) separately.
@pytest.mark.parametrize("slug", THEME_SLUGS)
def test_theme_config_loads_and_slug_matches_filename(slug: str) -> None:
    config = load_theme_config(slug)

    assert config.slug == slug
    assert config.name
    assert len(config.keywords) > 0


@pytest.mark.parametrize("slug", THEME_SLUGS)
def test_seed_csv_rows_are_well_formed(slug: str) -> None:
    rows = _seed_rows(slug)

    assert len(rows) >= 4
    for row in rows:
        assert len(row["cik"]) == 10 and row["cik"].isdigit()
        assert row["ticker"] == row["ticker"].upper()
        assert row["name"]


@pytest.mark.parametrize("slug", THEME_SLUGS)
def test_seed_csv_has_no_duplicate_tickers(slug: str) -> None:
    tickers = [row["ticker"] for row in _seed_rows(slug)]

    assert len(tickers) == len(set(tickers))
