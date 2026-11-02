"""Turns a company's quarterly statements into the CompanyFundamentals the scoring model reads.

Both real providers (Alpha Vantage, Yahoo Finance) hand over statements, not ready-made ratios, so
the maths lives here once. A provider's only job is to put its own payload into these plain shapes.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.clients.market_data.base import CompanyFundamentals

# A quarter one year back is "about 365 days" earlier; fiscal calendars drift a little.
_YEAR_AGO_MIN_DAYS = 350
_YEAR_AGO_MAX_DAYS = 380


@dataclass(frozen=True)
class QuarterFigures:
    """One reported quarter. None = the provider did not report it (unknown, never zero)."""

    period_end: date
    revenue: Decimal | None = None
    gross_profit: Decimal | None = None
    net_income: Decimal | None = None
    operating_cash_flow: Decimal | None = None


@dataclass(frozen=True)
class BalanceFigures:
    """The latest balance sheet plus the share price."""

    cash: Decimal | None = None
    total_liabilities: Decimal | None = None
    equity: Decimal | None = None
    shares_outstanding: Decimal | None = None
    price: Decimal | None = None


def compute_fundamentals(
    symbol: str,
    quarters: list[QuarterFigures],
    balance: BalanceFigures,
    annual_operating_cash_flow: Decimal | None = None,
) -> CompanyFundamentals:
    """`quarters` newest first. Trailing twelve months (TTM) = the newest four quarters; anything
    short of four quarters with every value present gives None ("unknown"), never a partial sum.
    """
    revenue_ttm = _ttm([q.revenue for q in quarters])
    gross_profit_ttm = _ttm([q.gross_profit for q in quarters])
    net_income_ttm = _ttm([q.net_income for q in quarters])

    gross_margin = None
    if gross_profit_ttm is not None and revenue_ttm:
        gross_margin = gross_profit_ttm / revenue_ttm

    debt_to_equity = None
    if balance.total_liabilities is not None and balance.equity:
        debt_to_equity = balance.total_liabilities / balance.equity

    # Simple EPS (trailing net income / shares outstanding), not the diluted EPS a company
    # reports. P/E needs positive earnings; a loss-making company has no meaningful P/E.
    eps = None
    if net_income_ttm is not None and balance.shares_outstanding:
        eps = net_income_ttm / balance.shares_outstanding
    pe_ratio = None
    if eps is not None and eps > 0 and balance.price is not None:
        pe_ratio = balance.price / eps

    operating_cash_flow = _ttm([q.operating_cash_flow for q in quarters])
    if operating_cash_flow is None:
        operating_cash_flow = annual_operating_cash_flow
    cash_burn_quarterly = None
    if operating_cash_flow is not None and operating_cash_flow < 0:
        cash_burn_quarterly = abs(operating_cash_flow) / 4

    return CompanyFundamentals(
        symbol=symbol.upper(),
        description=None,
        pe_ratio=pe_ratio,
        eps=eps,
        revenue_growth_yoy=_growth_vs_year_ago(quarters),
        gross_margin=gross_margin,
        debt_to_equity=debt_to_equity,
        cash=balance.cash,
        cash_burn_quarterly=cash_burn_quarterly,
        as_of_date=date.today(),
    )


def _ttm(values: list[Decimal | None]) -> Decimal | None:
    """Sum of the newest four values; None unless there are four and all are known."""
    newest = values[:4]
    if len(newest) < 4 or any(v is None for v in newest):
        return None
    return sum((v for v in newest if v is not None), Decimal(0))


def _growth_vs_year_ago(quarters: list[QuarterFigures]) -> Decimal | None:
    """Latest quarter's revenue vs. the same quarter a year earlier, as a fraction (0.30 = +30%)."""
    if not quarters:
        return None
    latest = quarters[0]
    for quarter in quarters[1:]:
        days = (latest.period_end - quarter.period_end).days
        if _YEAR_AGO_MIN_DAYS <= days <= _YEAR_AGO_MAX_DAYS:
            if latest.revenue is None or not quarter.revenue:
                return None
            return latest.revenue / quarter.revenue - 1
    return None
