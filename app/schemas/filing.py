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
    source_form: str  # "10-K" (annual) or "10-Q" (quarterly)
    source_accession: str | None  # the SEC report this number is from
    source_filed: date | None  # when SEC received that report
    fiscal_period: str | None  # "FY", or "Q1".."Q3" for a quarterly report


class LatestQuarterOut(BaseModel):
    form: str
    fiscal_period: str | None
    period_end: date  # the quarter's last day
    accession_number: str | None
    filed: date | None


class FinancialsResponse(BaseModel):
    ticker: str
    accession_number: str  # every fact below comes from this filing
    filing_date: date
    fiscal_year_end: date | None  # of the 10-K the annual figures come from
    already_ingested: bool | None = None  # only set by the POST (ingest) route
    # The newest quarterly report whose figures are stored; None if there is none newer
    # than the 10-K (or financials were not re-ingested since one appeared).
    latest_quarter: LatestQuarterOut | None
    facts: list[FinancialFactOut]  # annual: this and the prior year; quarterly: see source_form
    metrics_missing: list[str]  # no matching XBRL tag in this filing -- shown, not guessed
