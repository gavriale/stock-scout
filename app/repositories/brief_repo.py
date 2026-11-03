from typing import Any

from sqlalchemy import delete, func, select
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


def average_tokens(db: Session) -> tuple[int, int] | None:
    """Average (input, output) tokens of the briefs already written; None if there are none."""
    row = db.execute(
        select(func.avg(Brief.input_tokens), func.avg(Brief.output_tokens), func.count())
    ).one()
    if not row[2]:
        return None
    return round(row[0]), round(row[1])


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
