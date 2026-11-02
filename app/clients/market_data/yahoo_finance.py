import asyncio
import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import pandas as pd
import yfinance

from app.clients.market_data.base import CompanyFundamentals, MarketDataProvider
from app.clients.market_data.statements import BalanceFigures, QuarterFigures, compute_fundamentals
from app.clients.pacing import Pacer
from app.config import settings
from app.core.exceptions import UpstreamProviderError


@dataclass
class YahooFrames:
    """What one yfinance lookup returns, kept raw so the mapping below can be tested without a
    network: statement tables (one column per period, newest first) and the latest price."""

    income: pd.DataFrame
    balance: pd.DataFrame
    cash_flow: pd.DataFrame
    price: float | None


class YahooFinanceMarketDataProvider(MarketDataProvider):
    """Market data from Yahoo Finance, through the `yfinance` library.

    Unofficial: Yahoo publishes no API for this, `yfinance` reads the same endpoints Yahoo's own
    website uses. It can break or be blocked without notice, and Yahoo's terms limit it to personal
    use. Fine for a tool only its author uses; not something to build a product on. There is no
    daily quota, so requests are only paced lightly, to avoid being blocked.

    `yfinance` is synchronous (it blocks while it waits for the network). The project's rule is
    that outbound HTTP is async, so the blocking call runs in a worker thread with
    `asyncio.to_thread`, and the event loop stays free meanwhile. (C# comparison: `Task.Run`.)
    """

    name = "yfinance"

    _pacer = Pacer()  # shared by the whole process, like the Alpha Vantage one

    def __init__(self, min_interval_seconds: float | None = None) -> None:
        self._min_interval = (
            settings.yfinance_min_interval_seconds
            if min_interval_seconds is None
            else min_interval_seconds
        )

    async def get_fundamentals(self, symbol: str) -> CompanyFundamentals:
        await self._pacer.wait(self._min_interval)
        try:
            frames = await asyncio.to_thread(self._fetch, symbol)
        except UpstreamProviderError:
            raise
        except Exception as exc:  # yfinance raises many unrelated types; none of them are ours
            raise UpstreamProviderError(
                f"Yahoo Finance request failed for {symbol}: {exc}"
            ) from exc
        return self._combine(symbol, frames)

    def _fetch(self, symbol: str) -> YahooFrames:
        ticker = yfinance.Ticker(symbol)
        price = ticker.fast_info["last_price"]
        return YahooFrames(
            income=ticker.quarterly_income_stmt,
            balance=ticker.quarterly_balance_sheet,
            cash_flow=ticker.quarterly_cashflow,
            price=None if price is None else float(price),
        )

    def _combine(self, symbol: str, frames: YahooFrames) -> CompanyFundamentals:
        if frames.income.empty:
            # An unknown or delisted symbol comes back as empty tables. Say so rather than
            # returning a company with every figure unknown.
            raise UpstreamProviderError(f"Yahoo Finance has no statements for {symbol}")
        quarters = [
            QuarterFigures(
                period_end=_as_date(column),
                revenue=_cell(frames.income, "Total Revenue", column),
                gross_profit=_cell(frames.income, "Gross Profit", column),
                net_income=_cell(frames.income, "Net Income", column),
                operating_cash_flow=_cell(frames.cash_flow, "Operating Cash Flow", column),
            )
            for column in frames.income.columns
        ]
        newest = frames.balance.columns[0] if len(frames.balance.columns) else None
        balance = BalanceFigures(
            cash=_cell(frames.balance, "Cash And Cash Equivalents", newest),
            total_liabilities=_cell(
                frames.balance, "Total Liabilities Net Minority Interest", newest
            ),
            equity=_cell(frames.balance, "Stockholders Equity", newest),
            shares_outstanding=_cell(frames.balance, "Ordinary Shares Number", newest),
            price=None if frames.price is None else Decimal(str(frames.price)),
        )
        return compute_fundamentals(symbol, quarters, balance)


def _as_date(column: Any) -> date:
    return column.date() if hasattr(column, "date") else date.fromisoformat(str(column)[:10])


def _cell(table: pd.DataFrame, row: str, column: Any) -> Decimal | None:
    """One value from a statement table; None if the row, column or value is missing (NaN)."""
    if column is None or row not in table.index or column not in table.columns:
        return None
    value = table.at[row, column]
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return Decimal(str(value))
