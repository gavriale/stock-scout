from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.clients.market_data.base import CompanyFundamentals, MarketDataProvider
from app.clients.market_data.statements import BalanceFigures, QuarterFigures, compute_fundamentals
from app.clients.pacing import Pacer
from app.config import settings
from app.core.exceptions import UpstreamProviderError

_BASE_URL = "https://www.alphavantage.co/query"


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
    computed from the statements instead (see statements.py). The company
    description came only from OVERVIEW, so it is left empty.

    Free tier: 25 requests/day and about 1/second, so about 6 companies a
    day. That is what the fundamentals_snapshot cache and its TTL are for.
    """

    name = "alpha_vantage"

    # One pacer for the whole process: the limit is per key, not per company.
    _pacer = Pacer()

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

    async def _call(self, client: httpx.AsyncClient, function: str, symbol: str) -> dict[str, Any]:
        await self._pacer.wait(self._min_interval)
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
        # Operating cash flow is in a different statement; join it to the income quarters by date.
        operating_cash_flow = {
            r["fiscalDateEnding"]: _decimal(r.get("operatingCashflow"))
            for r in cash_flow.get("quarterlyReports") or []
        }
        quarters = [
            QuarterFigures(
                period_end=date.fromisoformat(r["fiscalDateEnding"]),
                revenue=_decimal(r.get("totalRevenue")),
                gross_profit=_decimal(r.get("grossProfit")),
                net_income=_decimal(r.get("netIncome")),
                operating_cash_flow=operating_cash_flow.get(r["fiscalDateEnding"]),
            )
            for r in income.get("quarterlyReports") or []
        ]
        latest = _latest_report(balance_sheet)
        balance = BalanceFigures(
            cash=_decimal(_get(latest, "cashAndCashEquivalentsAtCarryingValue")),
            total_liabilities=_decimal(_get(latest, "totalLiabilities")),
            equity=_decimal(_get(latest, "totalShareholderEquity")),
            shares_outstanding=_decimal(_get(latest, "commonStockSharesOutstanding")),
            price=_decimal((quote.get("Global Quote") or {}).get("05. price")),
        )
        annual = _latest_annual_report(cash_flow)
        return compute_fundamentals(
            symbol, quarters, balance, _decimal(_get(annual, "operatingCashflow"))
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
