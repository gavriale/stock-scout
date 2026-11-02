from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.filing import Filing, FilingChunk


@dataclass
class ChunkToStore:
    section_item: str
    section_name: str
    text: str
    embedding: list[float]


@dataclass
class ChunkMatch:
    chunk: FilingChunk
    similarity: float  # cosine similarity: 1.0 = same direction, 0 = unrelated


def get_by_accession(db: Session, accession_number: str) -> Filing | None:
    return db.execute(
        select(Filing).where(Filing.accession_number == accession_number)
    ).scalar_one_or_none()


def get_latest_for_company(db: Session, company_id: int) -> Filing | None:
    stmt = (
        select(Filing)
        .where(Filing.company_id == company_id)
        .order_by(Filing.filing_date.desc(), Filing.id.desc())
        .limit(1)
    )
    return db.execute(stmt).scalar_one_or_none()


def count_chunks(db: Session, filing_id: int) -> int:
    stmt = select(func.count()).select_from(FilingChunk).where(FilingChunk.filing_id == filing_id)
    return db.execute(stmt).scalar_one()


def get_section_items(db: Session, filing_id: int) -> list[str]:
    """Which Item keys ("1", "1A", ...) have at least one stored chunk."""
    stmt = select(FilingChunk.section_item).where(FilingChunk.filing_id == filing_id).distinct()
    return list(db.execute(stmt).scalars())


def create_filing_with_chunks(
    db: Session,
    *,
    company_id: int,
    accession_number: str,
    form_type: str,
    filing_date: date,
    source_url: str,
    source: str,
    embedding_model: str,
    chunks: list[ChunkToStore],
) -> Filing:
    """Insert a filing and all its chunks in the caller's transaction (flush,
    never commit -- like every repository here).
    """
    filing = Filing(
        company_id=company_id,
        accession_number=accession_number,
        form_type=form_type,
        filing_date=filing_date,
        source_url=source_url,
        source=source,
        embedding_model=embedding_model,
    )
    db.add(filing)
    db.flush()

    db.add_all(
        FilingChunk(
            filing_id=filing.id,
            section_item=c.section_item,
            section_name=c.section_name,
            chunk_index=index,
            text=c.text,
            embedding=c.embedding,
        )
        for index, c in enumerate(chunks)
    )
    db.flush()
    return filing


def get_chunks(
    db: Session, *, filing_id: int, section_item: str | None = None
) -> list[FilingChunk]:
    """Every chunk of one filing (or of one Item of it), in reading order. Used by keyword search,
    which ranks the chunks itself instead of asking pgvector."""
    stmt = select(FilingChunk).where(FilingChunk.filing_id == filing_id)
    if section_item is not None:
        stmt = stmt.where(FilingChunk.section_item == section_item)
    return list(db.execute(stmt.order_by(FilingChunk.chunk_index)).scalars())


def search_chunks(
    db: Session,
    *,
    filing_id: int,
    query_embedding: list[float],
    limit: int,
    section_item: str | None = None,
) -> list[ChunkMatch]:
    """The `limit` chunks of one filing closest to `query_embedding`.

    `cosine_distance` compiles to pgvector's `<=>` operator, so ORDER BY
    distance ASC is "most similar first" and can be served by the HNSW
    index. Similarity is reported as 1 - distance, which reads more
    naturally (bigger = better) in an API response.
    """
    distance = FilingChunk.embedding.cosine_distance(query_embedding)
    stmt = select(FilingChunk, distance.label("distance")).where(FilingChunk.filing_id == filing_id)
    if section_item is not None:
        stmt = stmt.where(FilingChunk.section_item == section_item)
    stmt = stmt.order_by(distance).limit(limit)
    return [
        ChunkMatch(chunk=row.FilingChunk, similarity=1.0 - row.distance) for row in db.execute(stmt)
    ]
