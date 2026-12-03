"""Share prices, splits and dividends: what the valuation report needs besides SEC's statements.

Same pattern as the other clients: an interface, a Yahoo Finance implementation (unofficial, through
`yfinance`) and an offline fixture, chosen by `PRICE_PROVIDER`. Services depend on `PriceProvider`
only, so tests never touch the network.
"""

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date

import pandas as pd
import yfinance

from app.clients.pacing import Pacer
from app.config import settings
from app.core.exceptions import UpstreamProviderError


@dataclass(frozen=True)
class Quote:
    price: float
    as_of: date  # the trading day the price is the close of


@dataclass(frozen=True)
class Split:
    on: date  # the first day the stock traded split-adjusted
    ratio: float  # 3.0 for a three-for-one split


@dataclass(frozen=True)
class MonthlyClose:
    on: date
    close: float  # adjusted for splits, not for dividends


@dataclass(frozen=True)
class PriceData:
    """Everything the report needs about the price of one stock."""

    quote: Quote
    monthly: list[MonthlyClose]  # oldest first
    splits: list[Split]
    dividends: list[tuple[date, float]]  # oldest first (ex-date, amount per share)
    source: str


class PriceProvider(ABC):
    name: str

    @abstractmethod
    async def get_price_data(self, symbol: str, years: int = 12) -> PriceData:
        """Raises UpstreamProviderError when the source is unreachable or knows no such symbol."""


class FixturePriceProvider(PriceProvider):
    """Deterministic offline prices. Not real: the numbers are invented for tests and demos."""

    name = "fixture"

    async def get_price_data(self, symbol: str, years: int = 12) -> PriceData:
        return PriceData(
            quote=Quote(price=100.0, as_of=date(2026, 11, 27)),
            monthly=[MonthlyClose(on=date(2015, 12, 31), close=10.0)],
            splits=[],
            dividends=[],
            source=self.name,
        )


class YahooPriceProvider(PriceProvider):
    """Prices from Yahoo Finance through `yfinance`.

    Unofficial, like the fundamentals client: it can break or be blocked without notice and Yahoo's
    terms limit it to personal use. The library blocks while it waits for the network, so the call
    runs in a worker thread (`asyncio.to_thread`) and the event loop stays free.
    """

    name = "yfinance"
    _pacer = Pacer()

    async def get_price_data(self, symbol: str, years: int = 12) -> PriceData:
        await self._pacer.wait(settings.yfinance_min_interval_seconds)
        try:
            return await asyncio.to_thread(self._fetch, symbol, years)
        except UpstreamProviderError:
            raise
        except Exception as exc:  # yfinance raises many unrelated types; none of them are ours
            raise UpstreamProviderError(
                f"Yahoo Finance price lookup failed for {symbol}: {exc}"
            ) from exc

    def _fetch(self, symbol: str, years: int) -> PriceData:
        ticker = yfinance.Ticker(symbol)
        recent = ticker.history(period="5d", auto_adjust=False)
        monthly = ticker.history(period=f"{years}y", interval="1mo", auto_adjust=False)
        return price_data_from_frames(recent, monthly, ticker.splits, ticker.dividends, symbol)


def price_data_from_frames(
    recent: pd.DataFrame,
    monthly: pd.DataFrame,
    splits: pd.Series,
    dividends: pd.Series,
    symbol: str = "",
) -> PriceData:
    """Map yfinance's tables to our types. Pure, so it can be tested without a network."""
    if recent.empty:
        raise UpstreamProviderError(f"Yahoo Finance has no price for {symbol or 'this symbol'}")
    last = recent.dropna(subset=["Close"]).iloc[-1]
    quote = Quote(price=float(last["Close"]), as_of=_day(recent.dropna(subset=["Close"]).index[-1]))
    closes = [
        MonthlyClose(on=_day(index), close=float(row["Close"]))
        for index, row in monthly.dropna(subset=["Close"]).iterrows()
    ]
    return PriceData(
        quote=quote,
        monthly=closes,
        splits=[Split(on=_day(i), ratio=float(v)) for i, v in splits.items() if float(v) > 0],
        dividends=[(_day(i), float(v)) for i, v in dividends.items()],
        source="yfinance",
    )


def _day(index: object) -> date:
    return pd.Timestamp(index).date()


def get_price_provider() -> PriceProvider:
    """FastAPI dependency: picks the price provider from config (PRICE_PROVIDER)."""
    if settings.price_provider == "yfinance":
        return YahooPriceProvider()
    return FixturePriceProvider()
