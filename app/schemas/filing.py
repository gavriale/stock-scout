from datetime import date
from decimal import Decimal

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


class FinancialFactOut(BaseModel):
    metric: str
    label: str
    value: Decimal
    unit: str
    period_start: date | None  # None = a balance-sheet value at one date
    period_end: date
    xbrl_tag: str  # the XBRL tag the number came from -- part of the citation


class FinancialsResponse(BaseModel):
    ticker: str
    accession_number: str  # every fact below comes from this filing
    filing_date: date
    fiscal_year_end: date | None
    already_ingested: bool | None = None  # only set by the POST (ingest) route
    facts: list[FinancialFactOut]  # current fiscal year and, where tagged, the prior year
    metrics_missing: list[str]  # no matching XBRL tag in this filing -- shown, not guessed
