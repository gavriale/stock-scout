from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App configuration, loaded from environment variables / .env.

    Java/C# comparison: this is the Pydantic equivalent of a Spring
    @ConfigurationProperties class or an ASP.NET IOptions<T> -- a typed,
    validated view over configuration, instead of reading raw strings out
    of a dictionary by key.
    """

    app_name: str = "stock-scout"
    environment: str = "development"
    log_level: str = "INFO"
    database_url: str

    # Simple shared-secret auth (brief: "simple API-key auth"). Callers send
    # it as the X-API-Key header; see app/core/security.py.
    api_key: str = "dev-local-key"

    # "fixture" (default) uses synthetic test data, no network calls, no key
    # required -- the default for local dev per the free-tier scoping
    # decision. Switch to "alpha_vantage" once ALPHA_VANTAGE_API_KEY is set.
    market_data_provider: str = "fixture"
    alpha_vantage_api_key: str | None = None

    # How long a stored fundamentals_snapshot is considered fresh before the
    # screening service fetches a new one from the provider. Keeps us well
    # under free-tier rate limits.
    fundamentals_cache_ttl_hours: int = 24

    scoring_config_path: str = "config/scoring.yaml"
    themes_config_dir: str = "data/themes"
    universe_data_dir: str = "data/universe"

    # extra="ignore": .env also carries POSTGRES_* vars consumed directly by
    # the postgres container, not by this class. Without "ignore", pydantic-
    # settings would reject the file for containing unrecognized fields.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


# Built once at import time and shared everywhere via `from app.config import
# settings`. Equivalent in spirit to a singleton-scoped bean/service.
settings = Settings()
