from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All tunables come from env vars (or a local .env file)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://usage:usage@localhost:5432/usage"

    # Per uvicorn worker. Total DB connections = workers x pool_max_size.
    pool_min_size: int = 5
    pool_max_size: int = 10
    # Seconds to wait for a free connection before answering 503.
    pool_acquire_timeout_s: float = 2.0
    # Server-side cap on any single query.
    statement_timeout_ms: int = 5000

    max_batch_size: int = 1000
    api_key_cache_ttl_s: int = 60


settings = Settings()
