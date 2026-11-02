from app.clients.market_data.alpha_vantage import AlphaVantageMarketDataProvider
from app.clients.market_data.base import CompanyFundamentals, MarketDataProvider
from app.clients.market_data.fixture import FixtureMarketDataProvider
from app.clients.market_data.yahoo_finance import YahooFinanceMarketDataProvider
from app.config import settings


def get_market_data_provider() -> MarketDataProvider:
    """FastAPI dependency: picks the provider from config, not a hardcoded
    class. A route/service only ever depends on `MarketDataProvider`
    (the interface), so this is the one place that knows which concrete
    class is live -- swap `MARKET_DATA_PROVIDER` in .env, nothing else
    changes.
    """
    if settings.market_data_provider == "alpha_vantage":
        return AlphaVantageMarketDataProvider()
    if settings.market_data_provider == "yfinance":
        return YahooFinanceMarketDataProvider()
    return FixtureMarketDataProvider()


__all__ = [
    "CompanyFundamentals",
    "MarketDataProvider",
    "get_market_data_provider",
]
