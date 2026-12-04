from abc import ABC, abstractmethod
from datetime import date
from typing import Any

from pydantic import BaseModel


class FilingRef(BaseModel):
    """Pointer to one filing: enough to identify it and to download it, but
    not the document itself. Splitting "find the latest 10-K" from "download
    it" lets the caller check its own cache (is this accession number
    already ingested?) before paying for a multi-megabyte download.
    """

    cik: str
    accession_number: str  # e.g. "0001065059-26-000012" -- SEC's unique filing id
    form_type: str  # "10-K"
    filing_date: date
    primary_document: str  # file name of the main document inside the filing
    source_url: str


class TickerRef(BaseModel):
    """A company SEC knows by ticker: enough to ask for its facts."""

    cik: str  # zero-padded to 10 digits
    ticker: str
    name: str


class SecFilingClient(ABC):
    """Every source of SEC filings implements this -- the real EDGAR client
    or the offline fixture. Services depend on this interface only, so tests
    never touch the network (same idea as MarketDataProvider).
    """

    name: str

    @abstractmethod
    async def get_latest_10k_ref(self, cik: str) -> FilingRef:
        """Raises FilingNotFoundError if the company has no 10-K on file,
        UpstreamProviderError if SEC can't be reached or answers badly.
        """

    @abstractmethod
    async def download_document(self, ref: FilingRef) -> str:
        """The filing's main document as raw HTML."""

    @abstractmethod
    async def get_company_facts(self, cik: str) -> dict[str, Any]:
        """SEC's XBRL "company facts" payload for one company: every numeric
        value it has ever tagged in a filing, each labelled with the
        accession number of the filing it came from. Returned raw; picking
        out the metrics we care about is a pure function in
        app/services/xbrl_facts.py, so it can be tested without a client.
        """

    async def get_recent_filing_refs(
        self, cik: str, forms: tuple[str, ...], limit: int = 2
    ) -> list[FilingRef]:
        """The newest filings of the given form types (for example 10-K and 10-Q), newest first.
        Clients that cannot list filings (the offline fixture) keep this default: none."""
        return []

    async def resolve_ticker(self, ticker: str) -> TickerRef | None:
        """The company SEC lists under this ticker, or None. Clients that cannot look tickers up
        (the offline fixture) keep this default, so an unknown ticker stays unknown."""
        return None
