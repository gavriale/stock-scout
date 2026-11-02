import asyncio
from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from app.clients.market_data.base import CompanyFundamentals
from app.clients.market_data.statements import BalanceFigures, QuarterFigures, compute_fundamentals
from app.clients.market_data.yahoo_finance import YahooFinanceMarketDataProvider, YahooFrames
from app.core.exceptions import UpstreamProviderError

DATES = pd.to_datetime(["2026-07-31", "2026-04-30", "2026-01-31", "2025-10-31", "2025-07-31"])


def _table(rows: dict[str, list[float]]) -> pd.DataFrame:
    """A statement table the way yfinance returns it: one row per line item, one column per
    period, newest first."""
    return pd.DataFrame(rows, index=DATES[: len(next(iter(rows.values())))]).T


def _frames(**overrides: object) -> YahooFrames:
    base: dict[str, object] = {
        "income": _table(
            {
                "Total Revenue": [116, 100, 90, 80, 80],
                "Gross Profit": [66, 50, 40, 30, 40],
                "Net Income": [-10, -20, -30, -40, -50],
            }
        ),
        "balance": _table(
            {
                "Cash And Cash Equivalents": [415, 368],
                "Total Liabilities Net Minority Interest": [866, 807],
                "Stockholders Equity": [564, 443],
                "Ordinary Shares Number": [100, 99],
            }
        ),
        "cash_flow": _table({"Operating Cash Flow": [-5, -5, -5, -5, -5]}),
        "price": 20.0,
    }
    return YahooFrames(**(base | overrides))  # type: ignore[arg-type]


def _combine(frames: YahooFrames) -> CompanyFundamentals:
    return YahooFinanceMarketDataProvider(min_interval_seconds=0)._combine("pl", frames)


def test_yahoo_tables_give_the_same_figures_as_the_shared_maths() -> None:
    f = _combine(_frames())

    assert f.symbol == "PL"
    assert f.revenue_growth_yoy == Decimal("116") / Decimal("80") - 1
    assert f.gross_margin == Decimal("186") / Decimal("386")
    assert f.debt_to_equity == Decimal("866") / Decimal("564")
    assert f.cash == Decimal("415")
    assert f.cash_burn_quarterly == Decimal("5")
    assert f.eps == Decimal("-1")  # -100 / 100 shares
    assert f.pe_ratio is None  # loss-making


def test_a_missing_row_or_nan_is_unknown_not_zero() -> None:
    income = _table(
        {
            "Total Revenue": [116, 100, 90, 80, 80],
            "Net Income": [-10, -20, -30, -40, -50],
            # no "Gross Profit" row at all
        }
    )

    f = _combine(_frames(income=income))

    assert f.gross_margin is None
    income.loc["Total Revenue", DATES[4]] = float("nan")
    assert _combine(_frames(income=income)).revenue_growth_yoy is None


def test_empty_statements_for_an_unknown_symbol_are_an_error_not_an_all_unknown_company() -> None:
    empty = pd.DataFrame()

    with pytest.raises(UpstreamProviderError, match="no statements"):
        _combine(_frames(income=empty))


def test_a_failure_inside_yfinance_becomes_an_upstream_error_naming_the_symbol() -> None:
    provider = YahooFinanceMarketDataProvider(min_interval_seconds=0)

    def boom(symbol: str) -> YahooFrames:
        raise ConnectionError("blocked")

    provider._fetch = boom  # type: ignore[method-assign]

    with pytest.raises(UpstreamProviderError, match="PL.*blocked"):
        asyncio.run(provider.get_fundamentals("PL"))


def test_get_fundamentals_runs_the_blocking_fetch_and_combines_it() -> None:
    provider = YahooFinanceMarketDataProvider(min_interval_seconds=0)
    provider._fetch = lambda symbol: _frames()  # type: ignore[method-assign]

    f = asyncio.run(provider.get_fundamentals("pl"))

    assert f.symbol == "PL" and f.cash == Decimal("415")


def test_shared_maths_profitable_company_gets_price_over_earnings() -> None:
    quarters = [
        QuarterFigures(
            period_end=end,
            revenue=Decimal(1),
            gross_profit=Decimal(1),
            net_income=Decimal(100),
        )
        for end in (date(2026, 7, 31), date(2026, 4, 30), date(2026, 1, 31), date(2025, 10, 31))
    ]

    f = compute_fundamentals(
        "x", quarters, BalanceFigures(shares_outstanding=Decimal(100), price=Decimal(20))
    )

    assert f.eps == Decimal(4) and f.pe_ratio == Decimal(5)
