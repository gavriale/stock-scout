from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.clients.market_data.base import CompanyFundamentals, MarketDataProvider
from app.config import settings
from app.core.exceptions import UpstreamProviderError

_BASE_URL = "https://www.alphavantage.co/query"


class AlphaVantageMarketDataProvider(MarketDataProvider):
    """Real market data client, backed by Alpha Vantage's REST API.

    Async (httpx.AsyncClient) per the project's rule that outbound HTTP
    calls are async while the DB layer stays sync -- this is the one class
    in the app that actually exercises that. One get_fundamentals() call
    makes three HTTP requests (overview, balance sheet, cash flow) and
    combines them; callers only ever see the combined CompanyFundamentals
    shape the MarketDataProvider interface promises, never the three raw
    responses.

    Needs ALPHA_VANTAGE_API_KEY set (free tier: 25 requests/day, ~1/sec --
    get_fundamentals alone uses 3 of those per company, so this is not
    meant to be called for a large universe without real caching, which is
    exactly what the fundamentals_snapshot table + cache TTL in
    screening_service.py are for).
    """

    name = "alpha_vantage"

    def __init__(self, api_key: str | None = None, timeout_seconds: float = 10.0) -> None:
        self._api_key = api_key or settings.alpha_vantage_api_key
        self._timeout = timeout_seconds

    async def get_fundamentals(self, symbol: str) -> CompanyFundamentals:
        if not self._api_key:
            raise UpstreamProviderError("ALPHA_VANTAGE_API_KEY is not configured")

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            try:
                overview = await self._call(client, "OVERVIEW", symbol)
                balance_sheet = await self._call(client, "BALANCE_SHEET", symbol)
                cash_flow = await self._call(client, "CASH_FLOW", symbol)
            except httpx.HTTPError as exc:
                raise UpstreamProviderError(f"Alpha Vantage request failed: {exc}") from exc

        return self._combine(symbol, overview, balance_sheet, cash_flow)

    async def _call(self, client: httpx.AsyncClient, function: str, symbol: str) -> dict[str, Any]:
        response = await client.get(
            _BASE_URL,
            params={"function": function, "symbol": symbol, "apikey": self._api_key},
        )
        response.raise_for_status()
        payload: dict[str, Any] = response.json()
        if "Note" in payload or "Information" in payload:
            # Alpha Vantage answers a rate-limited/rejected request with
            # HTTP 200 and a "Note"/"Information" body instead of an error
            # status -- a real example of the "garbled/unexpected success
            # response" failure mode the brief calls out for the agent to
            # handle. We catch it here too, at the source.
            raise UpstreamProviderError(f"Alpha Vantage rejected the request: {payload}")
        return payload

    def _combine(
        self,
        symbol: str,
        overview: dict[str, Any],
        balance_sheet: dict[str, Any],
        cash_flow: dict[str, Any],
    ) -> CompanyFundamentals:
        latest_balance = _latest_annual_report(balance_sheet)
        latest_cash_flow = _latest_annual_report(cash_flow)

        total_liabilities = _decimal(_get(latest_balance, "totalLiabilities"))
        total_equity = _decimal(_get(latest_balance, "totalShareholderEquity"))
        cash = _decimal(_get(latest_balance, "cashAndCashEquivalentsAtCarryingValue"))
        operating_cash_flow = _decimal(_get(latest_cash_flow, "operatingCashflow"))

        cash_burn_quarterly = None
        if operating_cash_flow is not None and operating_cash_flow < 0:
            cash_burn_quarterly = abs(operating_cash_flow) / 4

        debt_to_equity = None
        if total_liabilities is not None and total_equity:
            debt_to_equity = total_liabilities / total_equity

        return CompanyFundamentals(
            symbol=symbol.upper(),
            description=overview.get("Description") or None,
            pe_ratio=_decimal(overview.get("PERatio")),
            eps=_decimal(overview.get("EPS")),
            revenue_growth_yoy=_decimal(overview.get("QuarterlyRevenueGrowthYOY")),
            gross_margin=_gross_margin(overview),
            debt_to_equity=debt_to_equity,
            cash=cash,
            cash_burn_quarterly=cash_burn_quarterly,
            as_of_date=date.today(),
        )


def _latest_annual_report(payload: dict[str, Any]) -> dict[str, Any] | None:
    reports = payload.get("annualReports")
    return reports[0] if reports else None


def _get(report: dict[str, Any] | None, key: str) -> str | None:
    return report.get(key) if report else None


def _decimal(value: str | None) -> Decimal | None:
    if value is None or value in ("None", "-", ""):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def _gross_margin(overview: dict[str, Any]) -> Decimal | None:
    gross_profit = _decimal(overview.get("GrossProfitTTM"))
    revenue = _decimal(overview.get("RevenueTTM"))
    if gross_profit is None or not revenue:
        return None
    return gross_profit / revenue
