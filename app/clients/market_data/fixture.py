from datetime import date
from decimal import Decimal
from typing import Any

from app.clients.market_data.base import CompanyFundamentals, MarketDataProvider

# Synthetic data, not real reported financials -- illustrative of real
# shapes (profitable vs. not, fast vs. slow growth, cash-rich vs. burning)
# so the scoring model has something meaningfully different to chew on.
# Descriptions intentionally echo each theme's keyword list in
# data/themes/*.yaml, to exercise the keyword-tagging signal without a
# network call. A new theme's tickers need an entry here too, or they screen
# as all-unknown under the fixture provider.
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
    "BBAI": dict(
        description=(
            "BigBear.ai provides artificial intelligence and machine learning "
            "decision-support software for defense and government customers."
        ),
        pe_ratio=None,
        eps=Decimal("-0.20"),
        revenue_growth_yoy=Decimal("0.05"),
        gross_margin=Decimal("0.25"),
        debt_to_equity=Decimal("1.50"),
        cash=Decimal("50000000"),
        cash_burn_quarterly=Decimal("6000000"),
    ),
    "SOUN": dict(
        description=(
            "SoundHound AI develops conversational ai and voice "
            "technology for automotive and restaurant customers."
        ),
        pe_ratio=None,
        eps=Decimal("-0.25"),
        revenue_growth_yoy=Decimal("0.80"),
        gross_margin=Decimal("0.55"),
        debt_to_equity=Decimal("0.60"),
        cash=Decimal("200000000"),
        cash_burn_quarterly=Decimal("18000000"),
    ),
    "AI": dict(
        description=(
            "C3.ai sells enterprise artificial intelligence applications "
            "and a generative ai development platform."
        ),
        pe_ratio=None,
        eps=Decimal("-1.00"),
        revenue_growth_yoy=Decimal("0.15"),
        gross_margin=Decimal("0.60"),
        debt_to_equity=Decimal("0.15"),
        cash=Decimal("700000000"),
        cash_burn_quarterly=Decimal("25000000"),
    ),
    "INOD": dict(
        description=(
            "Innodata provides data engineering and machine learning "
            "training data services to large technology companies."
        ),
        pe_ratio=Decimal("45.0"),
        eps=Decimal("0.45"),
        revenue_growth_yoy=Decimal("0.60"),
        gross_margin=Decimal("0.40"),
        debt_to_equity=Decimal("0.25"),
        cash=Decimal("60000000"),
        cash_burn_quarterly=None,
    ),
    "PATH": dict(
        description=(
            "UiPath offers an automation platform combining robotic "
            "process automation with generative ai agents."
        ),
        pe_ratio=Decimal("70.0"),
        eps=Decimal("0.20"),
        revenue_growth_yoy=Decimal("0.10"),
        gross_margin=Decimal("0.82"),
        debt_to_equity=Decimal("0.30"),
        cash=Decimal("800000000"),
        cash_burn_quarterly=None,
    ),
    "APLD": dict(
        description=(
            "Applied Digital builds and operates ai data center campuses "
            "providing high-performance computing hosting."
        ),
        pe_ratio=None,
        eps=Decimal("-0.50"),
        revenue_growth_yoy=Decimal("0.70"),
        gross_margin=Decimal("0.20"),
        debt_to_equity=Decimal("1.80"),
        cash=Decimal("300000000"),
        cash_burn_quarterly=Decimal("40000000"),
    ),
    "IONQ": dict(
        description=(
            "IonQ builds trapped ion quantum computer systems and offers "
            "quantum networking and quantum sensing products."
        ),
        pe_ratio=None,
        eps=Decimal("-0.90"),
        revenue_growth_yoy=Decimal("0.90"),
        gross_margin=Decimal("0.50"),
        debt_to_equity=Decimal("0.10"),
        cash=Decimal("1000000000"),
        cash_burn_quarterly=Decimal("60000000"),
    ),
    "RGTI": dict(
        description=(
            "Rigetti Computing develops superconducting quantum computer "
            "chips and quantum computing cloud services."
        ),
        pe_ratio=None,
        eps=Decimal("-0.15"),
        revenue_growth_yoy=Decimal("0.05"),
        gross_margin=Decimal("0.30"),
        debt_to_equity=Decimal("0.05"),
        cash=Decimal("500000000"),
        cash_burn_quarterly=Decimal("15000000"),
    ),
    "QBTS": dict(
        description=(
            "D-Wave Quantum builds quantum annealing systems and offers "
            "quantum computer access through a cloud service."
        ),
        pe_ratio=None,
        eps=Decimal("-0.30"),
        revenue_growth_yoy=Decimal("0.40"),
        gross_margin=Decimal("0.70"),
        debt_to_equity=Decimal("0.08"),
        cash=Decimal("600000000"),
        cash_burn_quarterly=Decimal("20000000"),
    ),
    "QUBT": dict(
        description=(
            "Quantum Computing Inc. develops photonic quantum machines and "
            "thin-film lithium niobate quantum chips, pre-revenue."
        ),
        pe_ratio=None,
        eps=Decimal("-0.20"),
        revenue_growth_yoy=None,
        gross_margin=None,
        debt_to_equity=Decimal("0.01"),
        cash=Decimal("500000000"),
        cash_burn_quarterly=Decimal("10000000"),
    ),
    "INFQ": dict(
        description=(
            "Infleqtion develops neutral-atom quantum computers and quantum "
            "sensing and clocks for government customers."
        ),
        pe_ratio=None,
        eps=Decimal("-1.10"),
        revenue_growth_yoy=Decimal("0.10"),
        gross_margin=Decimal("0.35"),
        debt_to_equity=Decimal("0.30"),
        cash=Decimal("150000000"),
        cash_burn_quarterly=Decimal("20000000"),
    ),
    "LWLG": dict(
        description=(
            "Lightwave Logic develops electro-optic polymer photonic "
            "devices for optical interconnect, pre-revenue."
        ),
        pe_ratio=None,
        eps=Decimal("-0.25"),
        revenue_growth_yoy=None,
        gross_margin=None,
        debt_to_equity=Decimal("0.02"),
        cash=Decimal("80000000"),
        cash_burn_quarterly=Decimal("5000000"),
    ),
    "AAOI": dict(
        description=(
            "Applied Optoelectronics makes laser-based optical transceiver "
            "products for data center and cable television markets."
        ),
        pe_ratio=None,
        eps=Decimal("-0.60"),
        revenue_growth_yoy=Decimal("0.50"),
        gross_margin=Decimal("0.28"),
        debt_to_equity=Decimal("0.45"),
        cash=Decimal("90000000"),
        cash_burn_quarterly=Decimal("8000000"),
    ),
    "LITE": dict(
        description=(
            "Lumentum designs optical transceiver components and laser "
            "products for cloud data center and telecom networks."
        ),
        pe_ratio=None,
        eps=Decimal("-0.50"),
        revenue_growth_yoy=Decimal("0.20"),
        gross_margin=Decimal("0.33"),
        debt_to_equity=Decimal("2.50"),
        cash=Decimal("900000000"),
        cash_burn_quarterly=None,
    ),
    "COHR": dict(
        description=(
            "Coherent supplies silicon photonics lasers, optical transceiver modules "
            "and materials for networking and industrial markets."
        ),
        pe_ratio=Decimal("40.0"),
        eps=Decimal("1.80"),
        revenue_growth_yoy=Decimal("0.12"),
        gross_margin=Decimal("0.38"),
        debt_to_equity=Decimal("0.90"),
        cash=Decimal("600000000"),
        cash_burn_quarterly=None,
    ),
    "LASR": dict(
        description=(
            "nLIGHT produces semiconductor and fiber laser products for "
            "industrial and aerospace and defense customers."
        ),
        pe_ratio=None,
        eps=Decimal("-0.40"),
        revenue_growth_yoy=Decimal("0.10"),
        gross_margin=Decimal("0.30"),
        debt_to_equity=Decimal("0.20"),
        cash=Decimal("40000000"),
        cash_burn_quarterly=Decimal("3000000"),
    ),
    "FN": dict(
        description=(
            "Fabrinet provides precision optical, electro-mechanical and electronic "
            "manufacturing services including optical transceiver assembly."
        ),
        pe_ratio=Decimal("30.0"),
        eps=Decimal("9.00"),
        revenue_growth_yoy=Decimal("0.15"),
        gross_margin=Decimal("0.12"),
        debt_to_equity=Decimal("0.25"),
        cash=Decimal("900000000"),
        cash_burn_quarterly=None,
    ),
    "SERV": dict(
        description=(
            "Serve Robotics operates autonomous sidewalk delivery robot "
            "fleets for restaurant delivery platforms."
        ),
        pe_ratio=None,
        eps=Decimal("-0.70"),
        revenue_growth_yoy=Decimal("1.50"),
        gross_margin=Decimal("-0.20"),
        debt_to_equity=Decimal("0.05"),
        cash=Decimal("200000000"),
        cash_burn_quarterly=Decimal("20000000"),
    ),
    "RR": dict(
        description=(
            "Richtech Robotics builds service robot and automation products "
            "for hospitality and food service customers."
        ),
        pe_ratio=None,
        eps=Decimal("-0.20"),
        revenue_growth_yoy=Decimal("0.30"),
        gross_margin=Decimal("0.35"),
        debt_to_equity=Decimal("0.20"),
        cash=Decimal("15000000"),
        cash_burn_quarterly=Decimal("2500000"),
    ),
    "SYM": dict(
        description=(
            "Symbotic provides warehouse automation robotics systems "
            "and software for large retail customers."
        ),
        pe_ratio=None,
        eps=Decimal("-0.05"),
        revenue_growth_yoy=Decimal("0.25"),
        gross_margin=Decimal("0.15"),
        debt_to_equity=Decimal("0.80"),
        cash=Decimal("900000000"),
        cash_burn_quarterly=None,
    ),
    "PRCT": dict(
        description=(
            "PROCEPT BioRobotics makes surgical robot systems for "
            "minimally invasive urology procedures."
        ),
        pe_ratio=None,
        eps=Decimal("-1.30"),
        revenue_growth_yoy=Decimal("0.45"),
        gross_margin=Decimal("0.65"),
        debt_to_equity=Decimal("0.15"),
        cash=Decimal("300000000"),
        cash_burn_quarterly=Decimal("12000000"),
    ),
    "OUST": dict(
        description=(
            "Ouster designs lidar sensors for autonomous vehicles, "
            "industrial robotics and smart infrastructure."
        ),
        pe_ratio=None,
        eps=Decimal("-1.20"),
        revenue_growth_yoy=Decimal("0.30"),
        gross_margin=Decimal("0.40"),
        debt_to_equity=Decimal("0.20"),
        cash=Decimal("170000000"),
        cash_burn_quarterly=Decimal("8000000"),
    ),
    "CGNX": dict(
        description=(
            "Cognex develops machine vision systems and industrial "
            "barcode readers for factory automation."
        ),
        pe_ratio=Decimal("40.0"),
        eps=Decimal("1.00"),
        revenue_growth_yoy=Decimal("0.08"),
        gross_margin=Decimal("0.68"),
        debt_to_equity=Decimal("0.15"),
        cash=Decimal("300000000"),
        cash_burn_quarterly=None,
    ),
    "RKLB": dict(
        description=(
            "Rocket Lab provides orbital launch services, spacecraft and satellite "
            "components to commercial and government customers."
        ),
        pe_ratio=None,
        eps=Decimal("-0.30"),
        revenue_growth_yoy=Decimal("0.50"),
        gross_margin=Decimal("0.30"),
        debt_to_equity=Decimal("0.90"),
        cash=Decimal("500000000"),
        cash_burn_quarterly=Decimal("30000000"),
    ),
    "ASTS": dict(
        description=(
            "AST SpaceMobile is building a satellite constellation to deliver "
            "cellular broadband directly to phones from orbit."
        ),
        pe_ratio=None,
        eps=Decimal("-1.00"),
        revenue_growth_yoy=Decimal("0.20"),
        gross_margin=Decimal("-0.10"),
        debt_to_equity=Decimal("0.70"),
        cash=Decimal("900000000"),
        cash_burn_quarterly=Decimal("60000000"),
    ),
    "LUNR": dict(
        description=(
            "Intuitive Machines builds lunar landers and provides lunar "
            "delivery and space infrastructure services to NASA."
        ),
        pe_ratio=None,
        eps=Decimal("-0.60"),
        revenue_growth_yoy=Decimal("0.60"),
        gross_margin=Decimal("0.12"),
        debt_to_equity=Decimal("0.85"),
        cash=Decimal("200000000"),
        cash_burn_quarterly=Decimal("25000000"),
    ),
    "RDW": dict(
        description=(
            "Redwire manufactures spacecraft components, solar arrays and in-space "
            "infrastructure for civil and defense space customers."
        ),
        pe_ratio=None,
        eps=Decimal("-1.00"),
        revenue_growth_yoy=Decimal("0.15"),
        gross_margin=Decimal("0.15"),
        debt_to_equity=Decimal("1.20"),
        cash=Decimal("40000000"),
        cash_burn_quarterly=Decimal("10000000"),
    ),
    "PL": dict(
        description=(
            "Planet Labs operates earth observation satellites and sells "
            "satellite imagery and analytics subscriptions."
        ),
        pe_ratio=None,
        eps=Decimal("-0.30"),
        revenue_growth_yoy=Decimal("0.20"),
        gross_margin=Decimal("0.55"),
        debt_to_equity=Decimal("0.30"),
        cash=Decimal("250000000"),
        cash_burn_quarterly=Decimal("10000000"),
    ),
    "BKSY": dict(
        description=(
            "BlackSky operates earth observation satellites and delivers "
            "real-time geospatial imagery to government customers."
        ),
        pe_ratio=None,
        eps=Decimal("-1.50"),
        revenue_growth_yoy=Decimal("0.10"),
        gross_margin=Decimal("0.45"),
        debt_to_equity=Decimal("0.90"),
        cash=Decimal("60000000"),
        cash_burn_quarterly=Decimal("8000000"),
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
