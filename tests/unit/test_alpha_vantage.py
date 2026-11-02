import asyncio
import json
import time
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.clients.market_data.alpha_vantage import AlphaVantageMarketDataProvider
from app.core.exceptions import UpstreamProviderError


def _quarters(**per_quarter: list[str]) -> list[dict[str, str]]:
    """Reports newest first. Dates are the five quarter-ends from 2026-07-31 back to 2025-07-31."""
    dates = ["2026-07-31", "2026-04-30", "2026-01-31", "2025-10-31", "2025-07-31"]
    return [
        {"fiscalDateEnding": d, **{k: v[i] for k, v in per_quarter.items()}}
        for i, d in enumerate(dates)
    ]


INCOME = {
    "quarterlyReports": _quarters(
        totalRevenue=["116", "100", "90", "80", "80"],
        grossProfit=["66", "50", "40", "30", "40"],
        netIncome=["-10", "-20", "-30", "-40", "-50"],
    )
}
BALANCE = {
    "quarterlyReports": [
        {
            "fiscalDateEnding": "2026-07-31",
            "cashAndCashEquivalentsAtCarryingValue": "415",
            "totalLiabilities": "866",
            "totalShareholderEquity": "564",
            "commonStockSharesOutstanding": "100",
        }
    ]
}
CASH_FLOW = {"quarterlyReports": _quarters(operatingCashflow=["-5", "-5", "-5", "-5", "-5"])}
QUOTE = {"Global Quote": {"05. price": "20.00"}}


def _combine(**overrides: Any) -> Any:
    payloads = {
        "income": INCOME,
        "balance_sheet": BALANCE,
        "cash_flow": CASH_FLOW,
        "quote": QUOTE,
    } | overrides
    return AlphaVantageMarketDataProvider(api_key="k")._combine("pl", **payloads)


def test_figures_are_computed_from_the_statements() -> None:
    f = _combine()

    assert f.symbol == "PL"
    assert f.revenue_growth_yoy == Decimal("116") / Decimal("80") - 1  # +45%
    assert f.gross_margin == Decimal("186") / Decimal("386")  # newest four quarters
    assert f.debt_to_equity == Decimal("866") / Decimal("564")
    assert f.cash == Decimal("415")
    assert f.cash_burn_quarterly == Decimal("5")  # trailing operating cash flow -20, over 4
    assert f.description is None  # only the premium OVERVIEW endpoint provided it


def test_a_loss_making_company_has_no_pe_but_still_has_eps() -> None:
    f = _combine()

    assert f.eps == Decimal("-100") / Decimal("100")
    assert f.pe_ratio is None


def test_a_profitable_company_gets_price_over_earnings() -> None:
    profitable = {
        "quarterlyReports": _quarters(
            netIncome=["100"] * 5, totalRevenue=["1"] * 5, grossProfit=["1"] * 5
        )
    }

    f = _combine(income=profitable)

    assert f.eps == Decimal("4")  # 400 / 100 shares
    assert f.pe_ratio == Decimal("5")  # 20.00 / 4


def test_fewer_than_four_quarters_means_unknown_not_a_partial_sum() -> None:
    short = {"quarterlyReports": INCOME["quarterlyReports"][:3]}

    f = _combine(income=short)

    assert f.gross_margin is None
    assert f.eps is None and f.pe_ratio is None
    assert f.revenue_growth_yoy is None  # no quarter a year back either


def test_a_missing_value_is_unknown_not_zero() -> None:
    gappy = {
        "quarterlyReports": _quarters(
            totalRevenue=["116", "100", "90", "80", "None"],
            grossProfit=["66", "50", "None", "30", "40"],
            netIncome=["-10"] * 5,
        )
    }

    f = _combine(income=gappy)

    assert f.gross_margin is None  # one of the four gross profit values is missing
    assert f.revenue_growth_yoy is None  # the year-ago revenue is "None"


def test_cash_flow_positive_company_has_no_burn() -> None:
    f = _combine(cash_flow={"quarterlyReports": _quarters(operatingCashflow=["9"] * 5)})

    assert f.cash_burn_quarterly is None


def test_cash_flow_falls_back_to_the_annual_report_without_four_quarters() -> None:
    f = _combine(cash_flow={"annualReports": [{"operatingCashflow": "-40"}]})

    assert f.cash_burn_quarterly == Decimal("10")


def _transport(responses: dict[str, dict[str, Any]], seen: list[str]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        function = request.url.params["function"]
        seen.append(function)
        return httpx.Response(200, content=json.dumps(responses[function]))

    return httpx.MockTransport(handler)


def test_one_company_costs_four_requests_and_never_asks_for_the_premium_endpoint() -> None:
    seen: list[str] = []
    responses = {
        "INCOME_STATEMENT": INCOME,
        "BALANCE_SHEET": BALANCE,
        "CASH_FLOW": CASH_FLOW,
        "GLOBAL_QUOTE": QUOTE,
    }
    provider = AlphaVantageMarketDataProvider(
        api_key="k", min_interval_seconds=0, transport=_transport(responses, seen)
    )

    asyncio.run(provider.get_fundamentals("PL"))

    assert sorted(seen) == sorted(responses)
    assert "OVERVIEW" not in seen


def test_a_rejected_request_names_the_call_and_the_symbol_but_not_the_key() -> None:
    seen: list[str] = []
    rejected = {"Information": "This is a premium endpoint."}
    provider = AlphaVantageMarketDataProvider(
        api_key="SECRET-KEY",
        min_interval_seconds=0,
        transport=_transport({"INCOME_STATEMENT": rejected}, seen),
    )

    with pytest.raises(UpstreamProviderError) as error:
        asyncio.run(provider.get_fundamentals("PL"))

    assert "INCOME_STATEMENT" in str(error.value) and "PL" in str(error.value)
    assert "SECRET-KEY" not in str(error.value)


def test_a_missing_key_is_reported_before_any_request() -> None:
    provider = AlphaVantageMarketDataProvider(api_key="x", min_interval_seconds=0)
    provider._api_key = None

    with pytest.raises(UpstreamProviderError, match="not configured"):
        asyncio.run(provider.get_fundamentals("PL"))


def test_concurrent_callers_are_spaced_at_least_the_minimum_interval_apart() -> None:
    AlphaVantageMarketDataProvider._pacer.reset()
    provider = AlphaVantageMarketDataProvider(api_key="k", min_interval_seconds=0.05)
    times: list[float] = []

    async def one() -> None:
        await provider._pacer.wait(0.05)
        times.append(time.monotonic())

    async def three_at_once() -> None:
        await asyncio.gather(one(), one(), one())

    asyncio.run(three_at_once())

    times.sort()
    # Asked for 0.05 s apart; Windows timers tick every ~15 ms, so allow some slack. Unpaced,
    # the three calls would land within a millisecond of each other.
    assert times[1] - times[0] >= 0.03
    assert times[2] - times[1] >= 0.03
    AlphaVantageMarketDataProvider._pacer.reset()
