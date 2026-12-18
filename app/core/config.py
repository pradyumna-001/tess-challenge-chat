"""Application configuration loaded from environment variables.

Uses pydantic-settings so all configuration is explicit, typed,
and sourced from environment / .env file. No secrets are hardcoded.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration.

    Values are read from environment variables or `.env` (never committed).
    Placeholder-safe defaults are used only where safe (e.g. ports).
    Secrets (API keys, SECRET_KEY, DATABASE_URL passwords) must be provided
    via environment and are never logged.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- Application ---
    APP_NAME: str = "Trilha"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"

    # --- Database ---
    # Async DSN used by SQLAlchemy (asyncpg driver).
    DATABASE_URL: str
    # Sync DSN used by Alembic migrations (psycopg driver).
    MIGRATION_DATABASE_URL: str | None = None

    # --- Security ---
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # --- LLM provider (NVIDIA NIM) ---
    NVIDIA_API_KEY: str
    NVIDIA_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    NVIDIA_MODEL: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    # Vision turns (issue #9) always run on a VLM, even if NVIDIA_MODEL is
    # repointed at a text-only model in production.
    NVIDIA_VISION_MODEL: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    NVIDIA_FALLBACK_MODEL: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    NVIDIA_TITLE_MODEL: str = "nvidia/nemotron-3.5-lightning-30b-a3b"

    # --- Web search / scraping (Tavily) ---
    TAVILY_API_KEY: str | None = None

    # --- Redis ---
    REDIS_URL: str = "redis://localhost:6379/0"

    # --- Credits (ADR 008/013) ---
    # Spendable remainder is cap_cents + balance_cents (balance starts at
    # 0 and decreases as credits are spent; see app/services/credits.py).
    CREDIT_DEFAULT_CAP_CENTS: int = 10000
    CREDIT_RESERVE_CENTS: int = 5
    CREDIT_PRICE_CENTS_PER_1K_TOKENS: float = 0.05


settings = Settings()
