"""Seed themes + their curated company universe into the database.

Run inside the compose network (so it uses the same DATABASE_URL as the
api container):

    docker compose exec api python -m app.scripts.seed_universe

Idempotent: re-running it upserts rather than duplicating rows, so it's
safe to run again after editing a theme's YAML or seed CSV.

This is a plain script, not an endpoint -- there's no HTTP request to hang
a FastAPI Depends() off of, so it builds its own DB session directly from
SessionLocal, same as a Spring CommandLineRunner or an EF Core
`dotnet ef database seed`-style console command would.
"""

import csv
from pathlib import Path

from app.config import settings
from app.db.base import SessionLocal
from app.repositories import company_repo, theme_repo
from app.services.config_loader import load_theme_config


def seed_all() -> None:
    theme_files = sorted(Path(settings.themes_config_dir).glob("*.yaml"))
    if not theme_files:
        print(f"No theme config files found under {settings.themes_config_dir}")
        return

    db = SessionLocal()
    try:
        for theme_file in theme_files:
            slug = theme_file.stem.replace("_", "-")
            theme_config = load_theme_config(slug)

            theme = theme_repo.upsert_theme(db, slug=theme_config.slug, name=theme_config.name)

            seed_path = Path(settings.universe_data_dir) / theme_config.seed_csv
            with seed_path.open(newline="") as f:
                for row in csv.DictReader(f):
                    company = company_repo.upsert_company(
                        db, cik=row["cik"], ticker=row["ticker"], name=row["name"]
                    )
                    company_repo.upsert_tag(
                        db,
                        company_id=company.id,
                        theme_id=theme.id,
                        source="seed_list",
                        confidence=1.0,
                    )

            print(f"Seeded theme '{theme_config.slug}' ({theme_config.name})")

        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    seed_all()
