from datetime import date

from pydantic import BaseModel


class IngestResponse(BaseModel):
    ticker: str
    accession_number: str
    form_type: str
    filing_date: date
    already_ingested: bool  # True = served from our own cache, SEC not downloaded again
    chunk_count: int
    sections_found: list[str]  # e.g. ["Business", "Risk Factors"]
    sections_missing: list[str]  # sections we could not find real content for
    embedding_model: str


class ChunkOut(BaseModel):
    section_item: str
    section_name: str
    chunk_index: int
    text: str
    similarity: float


class SearchResponse(BaseModel):
    ticker: str
    query: str
    accession_number: str
    filing_date: date
    embedding_model: str
    results: list[ChunkOut]
