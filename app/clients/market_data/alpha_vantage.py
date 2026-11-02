import asyncio
import time
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.clients.market_data.base import CompanyFundamentals, MarketDataProvider
from app.config import settings
from app.core.exceptions import UpstreamProviderError

_BASE_URL = "https://www.alphavantage.co/query"

# A quarter one year back is "about 365 days" earlier; fiscal calendars drift a little.
_YEAR_AGO_MIN_DAYS = 350
_YEAR_AGO_MAX_DAYS = 380


class AlphaVantageMarketDataProvider(MarketDataProvider):
    """Real market data client, backed by Alpha Vantage's REST API.

    Async (httpx.AsyncClient) per the project's rule that outbound HTTP
    calls are async while the DB layer stays sync. One get_fundamentals()
    call makes four requests and combines them into the CompanyFundamentals
    shape the interface promises:

        INCOME_STATEMENT  quarterly revenue, gross profit, net income
        BALANCE_SHEET     cash, liabilities, equity, shares outstanding
        CASH_FLOW         operating cash flow
        GLOBAL_QUOTE      the latest share price

    The OVERVIEW endpoint (which has ready-made P/E, EPS and growth) is a
    premium endpoint now, so a free key cannot use it; those figures are
    computed here from the statements instead. The company description came
    only from OVERVIEW, so it is left empty (theme keyword matching on the
    description then finds nothing; the seed-list tag still decides).

    Free tier: 25 requests/day and about 1/second, so about 6 companies a
    day. That is what the fundamentals_snapshot cache and its TTL are for.
    """

    name = "alpha_vantage"

    # Shared by every instance in the process: the screen asks for several companies at once
    # (asyncio.gather) but the key's limit is per key, not per company. This is the time at which
    # the next request may be sent.
    _next_slot = 0.0

    def __init__(
        self,
        api_key: str | None = None,
        timeout_seconds: float = 10.0,
        min_interval_seconds: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key or settings.alpha_vantage_api_key
        self._timeout = timeout_seconds
        self._min_interval = (
            settings.alpha_vantage_min_interval_seconds
            if min_interval_seconds is None
            else min_interval_seconds
        )
        self._transport = transport  # tests pass a fake transport; production leaves it None

    async def get_fundamentals(self, symbol: str) -> CompanyFundamentals:
        if not self._api_key:
            raise UpstreamProviderError("ALPHA_VANTAGE_API_KEY is not configured")

        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            try:
                income = await self._call(client, "INCOME_STATEMENT", symbol)
                balance_sheet = await self._call(client, "BALANCE_SHEET", symbol)
                cash_flow = await self._call(client, "CASH_FLOW", symbol)
                quote = await self._call(client, "GLOBAL_QUOTE", symbol)
            except httpx.HTTPError as exc:
                raise UpstreamProviderError(f"Alpha Vantage request failed: {exc}") from exc

        return self._combine(symbol, income, balance_sheet, cash_flow, quote)

    async def _wait_for_turn(self) -> None:
        """Space requests at least `min_interval` apart, across all concurrent callers.

        There is no `await` between reading and updating `_next_slot`, and asyncio only switches
        tasks at an `await`, so two callers can never claim the same slot. (In Java/C# this would
        need a lock; here the single-threaded event loop does that job.)
        """
        now = time.monotonic()
        slot = max(now, AlphaVantageMarketDataProvider._next_slot)
        AlphaVantageMarketDataProvider._next_slot = slot + self._min_interval
        if slot > now:
            await asyncio.sleep(slot - now)

    async def _call(self, client: httpx.AsyncClient, function: str, symbol: str) -> dict[str, Any]:
        await self._wait_for_turn()
        response = await client.get(
            _BASE_URL,
            params={"function": function, "symbol": symbol, "apikey": self._api_key},
        )
        response.raise_for_status()
        payload: dict[str, Any] = response.json()
        if "Note" in payload or "Information" in payload:
            # Alpha Vantage answers a rate-limited/rejected request with
            # HTTP 200 and a "Note"/"Information" body instead of an error
            # status. Say which call it was: the body alone ("This is a premium
            # endpoint") does not. The message never includes the API key.
            reason = payload.get("Note") or payload.get("Information")
            raise UpstreamProviderError(f"Alpha Vantage rejected {function} for {symbol}: {reason}")
        return payload

    def _combine(
        self,
        symbol: str,
        income: dict[str, Any],
        balance_sheet: dict[str, Any],
        cash_flow: dict[str, Any],
        quote: dict[str, Any],
    ) -> CompanyFundamentals:
        quarters = income.get("quarterlyReports") or []
        balance = _latest_report(balance_sheet)

        # Trailing twelve months = the newest four quarters. Anything short of four quarters with
        # every value present gives None ("unknown"), never a partial sum.
        revenue_ttm = _ttm(quarters, "totalRevenue")
        gross_profit_ttm = _ttm(quarters, "grossProfit")
        net_income_ttm = _ttm(quarters, "netIncome")

        gross_margin = None
        if gross_profit_ttm is not None and revenue_ttm:
            gross_margin = gross_profit_ttm / revenue_ttm

        revenue_growth_yoy = _growth_vs_year_ago(quarters, "totalRevenue")

        total_liabilities = _decimal(_get(balance, "totalLiabilities"))
        total_equity = _decimal(_get(balance, "totalShareholderEquity"))
        debt_to_equity = None
        if total_liabilities is not None and total_equity:
            debt_to_equity = total_liabilities / total_equity

        cash = _decimal(_get(balance, "cashAndCashEquivalentsAtCarryingValue"))

        # Simple EPS (trailing net income / shares outstanding), not the diluted EPS a company
        # reports. P/E needs positive earnings; a loss-making company has no meaningful P/E.
        shares = _decimal(_get(balance, "commonStockSharesOutstanding"))
        eps = None
        if net_income_ttm is not None and shares:
            eps = net_income_ttm / shares
        price = _decimal((quote.get("Global Quote") or {}).get("05. price"))
        pe_ratio = None
        if eps is not None and eps > 0 and price is not None:
            pe_ratio = price / eps

        operating_cash_flow = _ttm(cash_flow.get("quarterlyReports") or [], "operatingCashflow")
        if operating_cash_flow is None:
            annual = _latest_annual_report(cash_flow)
            operating_cash_flow = _decimal(_get(annual, "operatingCashflow"))
        cash_burn_quarterly = None
        if operating_cash_flow is not None and operating_cash_flow < 0:
            cash_burn_quarterly = abs(operating_cash_flow) / 4

        return CompanyFundamentals(
            symbol=symbol.upper(),
            description=None,
            pe_ratio=pe_ratio,
            eps=eps,
            revenue_growth_yoy=revenue_growth_yoy,
            gross_margin=gross_margin,
            debt_to_equity=debt_to_equity,
            cash=cash,
            cash_burn_quarterly=cash_burn_quarterly,
            as_of_date=date.today(),
        )


def _latest_annual_report(payload: dict[str, Any]) -> dict[str, Any] | None:
    reports = payload.get("annualReports")
    return reports[0] if reports else None


def _latest_report(payload: dict[str, Any]) -> dict[str, Any] | None:
    """The newest report: the latest quarter if there is one (more current), else the year."""
    quarterly = payload.get("quarterlyReports")
    if quarterly:
        return quarterly[0]
    return _latest_annual_report(payload)


def _get(report: dict[str, Any] | None, key: str) -> str | None:
    return report.get(key) if report else None


def _decimal(value: str | None) -> Decimal | None:
    if value is None or value in ("None", "-", ""):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def _ttm(quarters: list[dict[str, Any]], key: str) -> Decimal | None:
    """Sum of `key` over the newest four quarters; None unless all four have a value."""
    newest = quarters[:4]
    if len(newest) < 4:
        return None
    values = [_decimal(q.get(key)) for q in newest]
    if any(v is None for v in values):
        return None
    return sum((v for v in values if v is not None), Decimal(0))


def _growth_vs_year_ago(quarters: list[dict[str, Any]], key: str) -> Decimal | None:
    """Latest quarter vs. the same quarter a year earlier, as a fraction (0.30 = +30%)."""
    if not quarters:
        return None
    latest = _decimal(quarters[0].get(key))
    latest_end = date.fromisoformat(quarters[0]["fiscalDateEnding"])
    for quarter in quarters[1:]:
        days = (latest_end - date.fromisoformat(quarter["fiscalDateEnding"])).days
        if _YEAR_AGO_MIN_DAYS <= days <= _YEAR_AGO_MAX_DAYS:
            earlier = _decimal(quarter.get(key))
            if latest is None or not earlier:
                return None
            return latest / earlier - 1
    return None
