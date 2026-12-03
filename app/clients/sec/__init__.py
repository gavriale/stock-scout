from app.clients.sec.base import FilingRef, SecFilingClient, TickerRef
from app.clients.sec.edgar import EdgarSecClient
from app.clients.sec.fixture import FixtureSecClient
from app.config import settings


def get_sec_client() -> SecFilingClient:
    """FastAPI dependency: picks the SEC client from config, same pattern
    as get_market_data_provider. Tests swap it with
    `app.dependency_overrides[get_sec_client] = ...`.
    """
    if settings.sec_provider == "edgar":
        return EdgarSecClient()
    return FixtureSecClient()


__all__ = ["FilingRef", "SecFilingClient", "TickerRef", "get_sec_client"]
