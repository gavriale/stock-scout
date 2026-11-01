from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.brief import Brief


def get(db: Session, filing_id: int, generator: str, config_hash: str) -> Brief | None:
    return db.execute(
        select(Brief).where(
            Brief.filing_id == filing_id,
            Brief.generator == generator,
            Brief.config_hash == config_hash,
        )
    ).scalar_one_or_none()


def replace(
    db: Session,
    *,
    filing_id: int,
    generator: str,
    config_hash: str,
    sections: list[dict[str, Any]],
    disclaimer: str,
    input_tokens: int,
    output_tokens: int,
) -> Brief:
    """Store a brief, replacing any with the same key (a refresh). Delete then
    insert inside the caller's transaction; flush only, the service commits, as
    with every repository here.
    """
    db.execute(
        delete(Brief).where(
            Brief.filing_id == filing_id,
            Brief.generator == generator,
            Brief.config_hash == config_hash,
        )
    )
    brief = Brief(
        filing_id=filing_id,
        generator=generator,
        config_hash=config_hash,
        sections=sections,
        disclaimer=disclaimer,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )
    db.add(brief)
    db.flush()
    db.refresh(brief)  # load created_at, which the database fills in
    return brief
