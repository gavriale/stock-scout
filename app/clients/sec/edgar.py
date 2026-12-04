import asyncio
import time
from datetime import date
from typing import Any

import httpx

from app.clients.sec.base import FilingRef, SecFilingClient, TickerRef
from app.config import settings
from app.core.exceptions import FilingNotFoundError, UpstreamProviderError

CONNECT_ATTEMPTS = 3  # tries for one request when the connection cannot be opened
CONNECT_RETRY_SECONDS = 1.0  # pause before the next try; grows with each one

_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
_ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession_nodash}/{document}"


class EdgarSecClient(SecFilingClient):
    """Real SEC EDGAR client.

    Follows SEC's fair-access rules (https://www.sec.gov/os/webmaster-faq#developers):
      - a descriptive User-Agent that includes a contact address (from env),
      - no more than 10 requests/second (we default to 5, see `_throttle`).
    The third rule from the brief, caching, lives one layer up: the filing
    service stores every ingested filing by accession number and never
    downloads one twice.

    `transport` exists only so tests can hand in httpx.MockTransport and
    exercise this class without a network -- the same trick as swapping a
    Java HttpClient's connector or giving an ASP.NET HttpClient a fake
    HttpMessageHandler.
    """

    name = "edgar"

    def __init__(
        self,
        contact_email: str | None = None,
        max_requests_per_second: float | None = None,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._contact_email = contact_email or settings.sec_contact_email
        rate = max_requests_per_second or settings.sec_max_requests_per_second
        self._min_interval = 1.0 / rate
        self._timeout = timeout_seconds
        self._transport = transport
        self._lock = asyncio.Lock()
        self._last_request_at = 0.0

    async def get_latest_10k_ref(self, cik: str) -> FilingRef:
        url = _SUBMISSIONS_URL.format(cik=cik.zfill(10))
        payload = await self._get_json(url)

        recent = payload.get("filings", {}).get("recent", {})
        forms: list[str] = recent.get("form", [])
        # EDGAR lists "recent" filings newest-first, as parallel arrays: the
        # i-th entry of every array describes the same filing. Plain "10-K"
        # only -- amendments ("10-K/A") are often partial, so they are skipped.
        for i, form in enumerate(forms):
            if form == "10-K":
                accession = recent["accessionNumber"][i]
                document = recent["primaryDocument"][i]
                return FilingRef(
                    cik=cik.zfill(10),
                    accession_number=accession,
                    form_type=form,
                    filing_date=date.fromisoformat(recent["filingDate"][i]),
                    primary_document=document,
                    source_url=_ARCHIVE_URL.format(
                        cik_int=int(cik),
                        accession_nodash=accession.replace("-", ""),
                        document=document,
                    ),
                )
        raise FilingNotFoundError(f"No 10-K found on EDGAR for CIK {cik}")

    async def get_recent_filing_refs(
        self, cik: str, forms: tuple[str, ...], limit: int = 2
    ) -> list[FilingRef]:
        payload = await self._get_json(_SUBMISSIONS_URL.format(cik=cik.zfill(10)))
        recent = payload.get("filings", {}).get("recent", {})
        refs: list[FilingRef] = []
        for i, form in enumerate(recent.get("form", [])):  # EDGAR lists newest first
            if form not in forms:
                continue
            accession = recent["accessionNumber"][i]
            document = recent["primaryDocument"][i]
            refs.append(
                FilingRef(
                    cik=cik.zfill(10),
                    accession_number=accession,
                    form_type=form,
                    filing_date=date.fromisoformat(recent["filingDate"][i]),
                    primary_document=document,
                    source_url=_ARCHIVE_URL.format(
                        cik_int=int(cik),
                        accession_nodash=accession.replace("-", ""),
                        document=document,
                    ),
                )
            )
            if len(refs) == limit:
                break
        return refs

    async def download_document(self, ref: FilingRef) -> str:
        return (await self._get(ref.source_url)).text

    async def get_company_facts(self, cik: str) -> dict[str, Any]:
        return await self._get_json(_FACTS_URL.format(cik=cik.zfill(10)))

    # SEC's ticker list changes rarely and is about a megabyte: fetched once per process.
    _tickers: dict[str, TickerRef] | None = None

    async def resolve_ticker(self, ticker: str) -> TickerRef | None:
        if EdgarSecClient._tickers is None:
            payload = await self._get_json(_TICKERS_URL)
            EdgarSecClient._tickers = {
                str(row["ticker"]).upper(): TickerRef(
                    cik=str(row["cik_str"]).zfill(10),
                    ticker=str(row["ticker"]).upper(),
                    name=str(row["title"]),
                )
                for row in payload.values()
            }
        return EdgarSecClient._tickers.get(ticker.upper())

    async def _get_json(self, url: str) -> dict[str, Any]:
        response = await self._get(url)
        try:
            payload: dict[str, Any] = response.json()
        except ValueError as exc:
            raise UpstreamProviderError(f"SEC returned non-JSON from {url}") from exc
        return payload

    async def _get(self, url: str) -> httpx.Response:
        if not self._contact_email:
            raise UpstreamProviderError(
                "SEC_CONTACT_EMAIL is not configured; SEC requires a contact address"
            )
        headers = {"User-Agent": f"stock-scout learning project ({self._contact_email})"}

        for attempt in range(1, CONNECT_ATTEMPTS + 1):
            await self._throttle()
            try:
                async with httpx.AsyncClient(
                    timeout=self._timeout, headers=headers, transport=self._transport
                ) as client:
                    response = await client.get(url)
                    response.raise_for_status()
                return response
            except httpx.ConnectError as exc:
                # The connection never opened (a DNS lookup that failed for a moment, a refused
                # socket): nothing reached SEC, so asking again is safe and usually works.
                if attempt == CONNECT_ATTEMPTS:
                    raise UpstreamProviderError(f"SEC request failed for {url}: {exc}") from exc
                await asyncio.sleep(CONNECT_RETRY_SECONDS * attempt)
            except httpx.HTTPError as exc:
                raise UpstreamProviderError(f"SEC request failed for {url}: {exc}") from exc
        raise AssertionError("unreachable")  # the loop returns or raises

    async def _throttle(self) -> None:
        """Space requests at least `_min_interval` apart. The lock makes
        concurrent callers queue up instead of all firing at once -- which
        is exactly the failure mode SEC's rate limit punishes.
        """
        async with self._lock:
            wait = self._last_request_at + self._min_interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request_at = time.monotonic()
