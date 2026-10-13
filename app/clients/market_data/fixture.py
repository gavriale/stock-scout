from datetime import date
from decimal import Decimal
from typing import Any

from app.clients.market_data.base import CompanyFundamentals, MarketDataProvider

# Synthetic data, not real reported financials -- illustrative of real
# shapes (profitable vs. not, fast vs. slow growth, cash-rich vs. burning)
# so the scoring model has something meaningfully different to chew on.
# Descriptions intentionally echo data/themes/nuclear_energy.yaml's keyword
# list, to exercise the keyword-tagging signal without a network call.
_FIXTURES: dict[str, dict[str, Any]] = {
    "LEU": dict(
        description=(
            "Centrus Energy provides nuclear fuel enrichment services, "
            "including HALEU production supporting advanced reactor fuel "
            "cycles."
        ),
        pe_ratio=Decimal("12.5"),
        eps=Decimal("8.10"),
        revenue_growth_yoy=Decimal("0.18"),
        gross_margin=Decimal("0.35"),
        debt_to_equity=Decimal("0.40"),
        cash=Decimal("350000000"),
        cash_burn_quarterly=None,
    ),
    "SMR": dict(
        description=(
            "NuScale Power designs small modular reactor technology for "
            "commercial nuclear power generation."
        ),
        pe_ratio=None,
        eps=Decimal("-0.35"),
        revenue_growth_yoy=Decimal("0.10"),
        gross_margin=Decimal("0.20"),
        debt_to_equity=Decimal("0.10"),
        cash=Decimal("200000000"),
        cash_burn_quarterly=Decimal("25000000"),
    ),
    "OKLO": dict(
        description=(
            "Oklo Inc. develops compact fission reactor technology aimed at "
            "advanced nuclear power generation, pre-revenue."
        ),
        pe_ratio=None,
        eps=Decimal("-0.30"),
        revenue_growth_yoy=None,
        gross_margin=None,
        debt_to_equity=Decimal("0.05"),
        cash=Decimal("250000000"),
        cash_burn_quarterly=Decimal("15000000"),
    ),
    "LTBR": dict(
        description=(
            "Lightbridge Corporation develops advanced nuclear fuel "
            "technology for the nuclear fuel cycle, pre-revenue."
        ),
        pe_ratio=None,
        eps=Decimal("-0.45"),
        revenue_growth_yoy=None,
        gross_margin=None,
        debt_to_equity=Decimal("0.02"),
        cash=Decimal("20000000"),
        cash_burn_quarterly=Decimal("3000000"),
    ),
    "UEC": dict(
        description=(
            "Uranium Energy Corp is a uranium mining and production company "
            "supplying uranium for the nuclear fuel cycle."
        ),
        pe_ratio=None,
        eps=Decimal("-0.05"),
        revenue_growth_yoy=Decimal("0.60"),
        gross_margin=Decimal("0.25"),
        debt_to_equity=Decimal("0.10"),
        cash=Decimal("150000000"),
        cash_burn_quarterly=Decimal("8000000"),
    ),
    "URG": dict(
        description=(
            "Ur-Energy Inc. is a uranium mining company ramping production "
            "for the nuclear fuel cycle."
        ),
        pe_ratio=None,
        eps=Decimal("-0.08"),
        revenue_growth_yoy=Decimal("0.80"),
        gross_margin=Decimal("0.15"),
        debt_to_equity=Decimal("0.15"),
        cash=Decimal("60000000"),
        cash_burn_quarterly=Decimal("5000000"),
    ),
    "BWXT": dict(
        description=(
            "BWX Technologies manufactures nuclear components and reactor "
            "fuel for government and commercial nuclear power customers."
        ),
        pe_ratio=Decimal("28.0"),
        eps=Decimal("2.75"),
        revenue_growth_yoy=Decimal("0.08"),
        gross_margin=Decimal("0.22"),
        debt_to_equity=Decimal("1.10"),
        cash=Decimal("120000000"),
        cash_burn_quarterly=None,
    ),
    "NNE": dict(
        description=(
            "Nano Nuclear Energy Inc. is an early-stage company developing "
            "microreactor nuclear technology, pre-revenue."
        ),
        pe_ratio=None,
        eps=Decimal("-0.60"),
        revenue_growth_yoy=None,
        gross_margin=None,
        debt_to_equity=Decimal("0.01"),
        cash=Decimal("40000000"),
        cash_burn_quarterly=Decimal("4000000"),
    ),
}


class FixtureMarketDataProvider(MarketDataProvider):
    """Synthetic test double: no network calls, no API key required.

    Default provider for local dev and tests (see Settings.market_data_
    provider). Numbers are illustrative, not real reported financials --
    use AlphaVantageMarketDataProvider for the real thing.
    """

    name = "fixture"

    async def get_fundamentals(self, symbol: str) -> CompanyFundamentals:
        data = _FIXTURES.get(symbol.upper(), {})
        return CompanyFundamentals(symbol=symbol.upper(), as_of_date=date.today(), **data)
