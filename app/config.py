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

    # extra="ignore": .env also carries POSTGRES_* vars consumed directly by
    # the postgres container, not by this class. Without "ignore", pydantic-
    # settings would reject the file for containing unrecognized fields.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


# Built once at import time and shared everywhere via `from app.config import
# settings`. Equivalent in spirit to a singleton-scoped bean/service.
settings = Settings()
