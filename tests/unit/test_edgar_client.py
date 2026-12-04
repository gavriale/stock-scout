import asyncio
import time
from datetime import date

import httpx
import pytest

from app.clients.sec.edgar import EdgarSecClient
from app.config import settings
from app.core.exceptions import FilingNotFoundError, UpstreamProviderError

# A trimmed version of what https://data.sec.gov/submissions/CIK##########.json
# returns: parallel arrays under filings.recent, newest filing first.
SUBMISSIONS = {
    "filings": {
        "recent": {
            "accessionNumber": ["0001065059-26-000030", "0001065059-26-000020", "0001065059-25-9"],
            "filingDate": ["2026-05-01", "2026-03-01", "2025-03-01"],
            "form": ["10-Q", "10-K", "10-K"],
            "primaryDocument": ["q1.htm", "annual.htm", "old-annual.htm"],
        }
    }
}


def make_client(
    transport: httpx.MockTransport, max_requests_per_second: float | None = None
) -> EdgarSecClient:
    # MockTransport replaces the network: every request is answered by our
    # handler function instead -- like a mocked HttpClient in Java/C#.
    return EdgarSecClient(
        contact_email="test@example.com",
        max_requests_per_second=max_requests_per_second,
        transport=transport,
    )


def test_picks_the_newest_10k_skipping_other_forms() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=SUBMISSIONS)

    client = make_client(httpx.MockTransport(handler))

    ref = asyncio.run(client.get_latest_10k_ref("1065059"))

    assert ref.accession_number == "0001065059-26-000020"
    assert ref.filing_date == date(2026, 3, 1)
    assert ref.cik == "0001065059"
    assert ref.source_url == (
        "https://www.sec.gov/Archives/edgar/data/1065059/000106505926000020/annual.htm"
    )
    assert str(seen[0].url) == "https://data.sec.gov/submissions/CIK0001065059.json"


def test_requests_identify_us_with_a_contact_address() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=SUBMISSIONS)

    asyncio.run(make_client(httpx.MockTransport(handler)).get_latest_10k_ref("1065059"))

    assert "test@example.com" in seen[0].headers["User-Agent"]


def test_no_10k_on_file_raises_filing_not_found() -> None:
    only_10q = {"filings": {"recent": {"form": ["10-Q"]}}}
    client = make_client(httpx.MockTransport(lambda r: httpx.Response(200, json=only_10q)))

    with pytest.raises(FilingNotFoundError):
        asyncio.run(client.get_latest_10k_ref("1065059"))


def test_http_error_becomes_upstream_provider_error() -> None:
    client = make_client(httpx.MockTransport(lambda r: httpx.Response(503)))

    with pytest.raises(UpstreamProviderError):
        asyncio.run(client.get_latest_10k_ref("1065059"))


def test_non_json_response_becomes_upstream_provider_error() -> None:
    client = make_client(httpx.MockTransport(lambda r: httpx.Response(200, text="<html>oops")))

    with pytest.raises(UpstreamProviderError):
        asyncio.run(client.get_latest_10k_ref("1065059"))


def test_missing_contact_email_refuses_to_call_sec(monkeypatch: pytest.MonkeyPatch) -> None:
    # monkeypatch undoes the change after the test -- pytest's built-in way
    # to temporarily override a setting (no JUnit/xUnit equivalent needed).
    monkeypatch.setattr(settings, "sec_contact_email", None)
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json=SUBMISSIONS)

    client = EdgarSecClient(transport=httpx.MockTransport(handler))

    with pytest.raises(UpstreamProviderError, match="SEC_CONTACT_EMAIL"):
        asyncio.run(client.get_latest_10k_ref("1065059"))
    assert called is False


def test_requests_are_spaced_by_the_rate_limit() -> None:
    client = make_client(
        httpx.MockTransport(lambda r: httpx.Response(200, json=SUBMISSIONS)),
        max_requests_per_second=20,  # 0.05s between requests
    )

    async def three_calls() -> None:
        for _ in range(3):
            await client.get_latest_10k_ref("1065059")

    started = time.monotonic()
    asyncio.run(three_calls())

    # 3 requests -> at least 2 gaps of 0.05s. Generous lower bound avoids flakiness.
    assert time.monotonic() - started >= 0.09


def test_company_facts_url_is_zero_padded_and_returns_the_payload() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"facts": {"us-gaap": {}}})

    payload = asyncio.run(make_client(httpx.MockTransport(handler)).get_company_facts("1836833"))

    assert payload == {"facts": {"us-gaap": {}}}
    assert str(seen[0].url) == "https://data.sec.gov/api/xbrl/companyfacts/CIK0001836833.json"
    assert "test@example.com" in seen[0].headers["User-Agent"]


def test_company_facts_404_becomes_upstream_provider_error() -> None:
    client = make_client(httpx.MockTransport(lambda r: httpx.Response(404)))

    with pytest.raises(UpstreamProviderError):
        asyncio.run(client.get_company_facts("1836833"))


def test_a_ticker_is_resolved_through_secs_ticker_list_and_the_list_is_fetched_once() -> None:
    from app.clients.sec.edgar import EdgarSecClient as Client

    Client._tickers = None  # the list is cached per process; start clean
    calls: list[str] = []
    listing = {
        "0": {"cik_str": 1318605, "ticker": "TSLA", "title": "Tesla, Inc."},
        "1": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json=listing)

    client = make_client(httpx.MockTransport(handler))

    tsla = asyncio.run(client.resolve_ticker("tsla"))
    aapl = asyncio.run(client.resolve_ticker("AAPL"))
    nothing = asyncio.run(client.resolve_ticker("NOPE"))

    assert tsla is not None and (tsla.cik, tsla.name) == ("0001318605", "Tesla, Inc.")
    assert aapl is not None and aapl.cik == "0000320193"
    assert nothing is None
    assert len(calls) == 1 and calls[0].endswith("/files/company_tickers.json")
    Client._tickers = None


def test_a_connection_that_cannot_open_is_retried_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.clients.sec.edgar.CONNECT_RETRY_SECONDS", 0.0)
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        if len(attempts) < 3:  # a DNS lookup that fails twice, as seen in the container
            raise httpx.ConnectError("[Errno -5] No address associated with hostname")
        return httpx.Response(200, json=SUBMISSIONS)

    client = make_client(httpx.MockTransport(handler))

    ref = asyncio.run(client.get_latest_10k_ref("1065059"))

    assert len(attempts) == 3 and ref.accession_number == "0001065059-26-000020"


def test_a_connection_that_never_opens_ends_in_a_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.clients.sec.edgar.CONNECT_RETRY_SECONDS", 0.0)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("No address associated with hostname")

    client = make_client(httpx.MockTransport(handler))

    with pytest.raises(UpstreamProviderError, match="SEC request failed"):
        asyncio.run(client.get_latest_10k_ref("1065059"))
