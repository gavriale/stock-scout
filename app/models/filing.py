from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import Date, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

# Output size of the embedding model (bge-small-en-v1.5 = 384). It is baked
# into the column type, so a model with a different size needs a migration
# (and re-ingesting every filing) -- not just a config change.
EMBEDDING_DIMENSIONS = 384


class Filing(Base):
    """One 10-K we have ingested. `accession_number` is SEC's unique id for
    the filing, which makes it the natural cache key: if it's already here,
    we never download or embed that filing again.
    """

    __tablename__ = "filing"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    accession_number: Mapped[str] = mapped_column(String(25), unique=True)
    form_type: Mapped[str] = mapped_column(String(10))
    filing_date: Mapped[date] = mapped_column(Date)
    source_url: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20))  # which SecFilingClient produced it
    # Which model produced this filing's vectors. Vectors from different
    # models live in different spaces and must never be compared, so search
    # refuses to run if this doesn't match the configured provider.
    embedding_model: Mapped[str] = mapped_column(String(100))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class FilingChunk(Base):
    """A slice of one section of a filing, with its embedding. Section
    metadata travels with every chunk so a retrieved passage can always be
    cited back to "Item 1A, Risk Factors" (Slice 4 builds on that).
    """

    __tablename__ = "filing_chunk"

    id: Mapped[int] = mapped_column(primary_key=True)
    filing_id: Mapped[int] = mapped_column(ForeignKey("filing.id", ondelete="CASCADE"), index=True)
    section_item: Mapped[str] = mapped_column(String(4))  # "1A"
    section_name: Mapped[str] = mapped_column(String(100))  # "Risk Factors"
    chunk_index: Mapped[int]  # order within the whole filing, starting at 0
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))

    __table_args__ = (
        # HNSW = approximate nearest-neighbour index. "vector_cosine_ops"
        # makes it serve ORDER BY embedding <=> query (cosine distance).
        # Without an index pgvector still works, by scanning every row --
        # fine for a few thousand chunks, slow beyond that.
        Index(
            "ix_filing_chunk_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )
