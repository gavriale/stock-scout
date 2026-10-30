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

    # "fixture" (default) serves a synthetic 10-K, no network. "edgar" calls
    # SEC EDGAR for real and REQUIRES sec_contact_email: SEC's fair-access
    # policy asks every client to identify itself with a contact address.
    sec_provider: str = "fixture"
    sec_contact_email: str | None = None
    # SEC's published ceiling is 10 requests/second; stay well under it.
    sec_max_requests_per_second: float = 5.0

    # "fake" (default) = deterministic hash-based vectors, no model download.
    # "local" = the real sentence-transformers model below, run in-process.
    # Its output size must match EMBEDDING_DIMENSIONS in app/models/filing.py
    # (changing models to a different size means a new migration).
    embedding_provider: str = "fake"
    embedding_model_name: str = "BAAI/bge-small-en-v1.5"

    # Chunking: target maximum characters per stored chunk (~1500 chars is
    # roughly 300-400 tokens, comfortably inside bge-small's 512-token window).
    chunk_max_chars: int = 1500

    # How the company brief is written. "extractive" (default) calls no LLM:
    # it returns the matching 10-K passages verbatim plus the XBRL numbers, each
    # with a citation. "fake" is a canned LLM for offline development. "claude"
    # asks Anthropic's API to write the text and REQUIRES ANTHROPIC_API_KEY
    # (a paid API key, separate from a Claude.ai / Claude Code subscription).
    brief_provider: str = "extractive"
    anthropic_api_key: str | None = None
    llm_model: str = "claude-sonnet-5-5"
    llm_max_tokens: int = 1500
    llm_timeout_seconds: float = 60.0

    scoring_config_path: str = "config/scoring.yaml"
    brief_config_path: str = "config/brief.yaml"
    financial_metrics_config_path: str = "config/financial_metrics.yaml"
    themes_config_dir: str = "data/themes"
    universe_data_dir: str = "data/universe"

    # extra="ignore": .env also carries POSTGRES_* vars consumed directly by
    # the postgres container, not by this class. Without "ignore", pydantic-
    # settings would reject the file for containing unrecognized fields.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


# Built once at import time and shared everywhere via `from app.config import
# settings`. Equivalent in spirit to a singleton-scoped bean/service.
settings = Settings()
