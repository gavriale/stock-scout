from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class CitationOut(BaseModel):
    kind: Literal["filing_chunk", "xbrl_fact"]
    label: str  # e.g. "Item 1A Risk Factors, chunk 14" or "us-gaap:Assets, 2025-12-31"
    # filing_chunk: look the passage up again with GET .../filings/search
    chunk_id: int | None = None
    section_item: str | None = None
    section_name: str | None = None
    chunk_index: int | None = None
    excerpt: str | None = None
    # xbrl_fact
    metric: str | None = None
    xbrl_tag: str | None = None
    period_end: date | None = None


class BriefItemOut(BaseModel):
    text: str
    citations: list[CitationOut]  # never empty: an uncited statement is not returned


class BriefSectionOut(BaseModel):
    id: str
    title: str
    status: Literal["supported", "not_supported"]
    items: list[BriefItemOut]
    reason: str | None  # set when status == "not_supported"
    gaps: list[str]  # wanted figures the filing does not report: shown, not guessed
    dropped_claims: int  # LLM claims rejected for missing/unknown citations (0 in extractive mode)


class BriefResponse(BaseModel):
    ticker: str
    accession_number: str  # the single filing every citation refers to
    filing_date: date
    generator: str  # "extractive" (no LLM) or the model that wrote the text
    disclaimer: str
    # Which reports the numbers come from and how old they are, in one sentence.
    data_notice: str
    sections: list[BriefSectionOut]
    # LLM-written briefs are stored. cached=True means this one was served from storage
    # and no model was called now; the token counts are what writing it originally cost.
    cached: bool
    generated_at: datetime | None  # when the stored brief was written; None if not stored
    input_tokens: int  # 0 for the extractive mode, which calls no model
    output_tokens: int
