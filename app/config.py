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
    # decision. "alpha_vantage" needs ALPHA_VANTAGE_API_KEY (free tier: about 6 companies a
    # day); "yfinance" needs no key but is unofficial (see yahoo_finance.py).
    market_data_provider: str = "fixture"
    alpha_vantage_api_key: str | None = None
    # Alpha Vantage's free key allows about one request a second; stay just over it.
    alpha_vantage_min_interval_seconds: float = 1.2
    # What one brief costs in model tokens, shown before building one when none has been written
    # yet (measured on Planet Labs' first Claude brief). Later estimates average the stored ones.
    brief_estimate_input_tokens: int = 9500
    brief_estimate_output_tokens: int = 3100
    # Yahoo Finance has no published quota, but hammering it gets an address blocked; go gently.
    yfinance_min_interval_seconds: float = 0.5
    # Share prices, splits and dividends for the valuation report: "fixture" (default, offline,
    # invented numbers) or "yfinance" (Yahoo Finance, unofficial).
    price_provider: str = "fixture"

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

    # The agent (app/agent/) is a CLIENT of this API: it reaches the service
    # over HTTP with its own key, like any other caller. It talks to the real
    # Claude model through langchain-anthropic, using ANTHROPIC_API_KEY and
    # LLM_MODEL above (AGENT_MODEL overrides the model for the agent only).
    agent_api_base_url: str = "http://localhost:8000"
    agent_api_key: str | None = None  # falls back to API_KEY
    agent_model: str | None = None  # falls back to LLM_MODEL
    agent_max_steps: int = 8  # model->tools round trips before the run is stopped
    agent_model_max_tokens: int = 2048
    agent_model_timeout_seconds: float = 60.0
    agent_model_max_retries: int = 3  # the Anthropic SDK retries 429/5xx itself
    # Tool calls: a screen or an ingest can take a while (market data, SEC,
    # embedding), so the timeout is generous. Retries apply to failures that
    # are safe to repeat (see app/agent/api_client.py).
    agent_tool_timeout_seconds: float = 120.0
    agent_tool_max_retries: int = 2
    agent_retry_backoff_seconds: float = 1.0
    agent_tool_max_output_chars: int = 12000  # tool output handed to the model is capped
    agent_trace_dir: str | None = "logs/agent"  # one JSON-lines trace file per run; empty = off

    scoring_config_path: str = "config/scoring.yaml"
    brief_config_path: str = "config/brief.yaml"
    financial_metrics_config_path: str = "config/financial_metrics.yaml"
    valuation_history_config_path: str = "config/valuation_history.yaml"
    valuation_model_config_path: str = "config/valuation_model.yaml"
    valuation_ai_config_path: str = "config/valuation_ai.yaml"
    # The Claude step of the valuation report (research, assumptions, writer): "off" (default, the
    # report is pure arithmetic), "fake" (canned replies, offline) or "claude" (REQUIRES
    # ANTHROPIC_API_KEY and spends money: see config/valuation_ai.yaml for the caps).
    valuation_ai_provider: str = "off"
    themes_config_dir: str = "data/themes"
    universe_data_dir: str = "data/universe"

    # extra="ignore": .env also carries POSTGRES_* vars consumed directly by
    # the postgres container, not by this class. Without "ignore", pydantic-
    # settings would reject the file for containing unrecognized fields.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


# Built once at import time and shared everywhere via `from app.config import
# settings`. Equivalent in spirit to a singleton-scoped bean/service.
settings = Settings()
