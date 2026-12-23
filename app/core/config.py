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
    # Vision fallback (issue #10): when the vision model answers a transient
    # 503 ("content safety screening is temporarily unavailable") before any
    # token streams, the turn retries once on this model. The default is a
    # different-family VLM (Z.ai GLM) so the retry leaves the primary
    # model's serving path, where the screening outage sits; verified as a
    # live free endpoint (Multimodal / Image-to-Text) on build.nvidia.com
    # on 2026-12-18. The previous default, nvidia/nemotron-nano-12b-v2-vl,
    # reached end of life on 2026-08-26 and answers 410 Gone. Set
    # NVIDIA_VISION_FALLBACK_MODEL="" to disable the fallback (the
    # same-model retry from the #119 mitigation still applies).
    NVIDIA_VISION_FALLBACK_MODEL: str = "z-ai/glm-5.3-flash"
    NVIDIA_FALLBACK_MODEL: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    NVIDIA_TITLE_MODEL: str = "nvidia/nemotron-3.5-lightning-30b-a3b"

    # --- LLM streaming timeouts (issue #10) ---
    # A provider attempt that hangs must fail fast enough for the
    # retry/vision fallback to trigger and for the SSE stream to stay
    # alive: bound the wait for the first token per attempt, the gap
    # between streamed chunks once tokens flow, and the whole attempt.
    # The retry/fallback attempt gets a longer first-token budget
    # because it is the last chance to answer the turn.
    LLM_FIRST_TOKEN_TIMEOUT_SECONDS: float = 75.0
    LLM_RETRY_FIRST_TOKEN_TIMEOUT_SECONDS: float = 120.0
    LLM_STREAM_STALL_TIMEOUT_SECONDS: float = 60.0
    LLM_ATTEMPT_TIMEOUT_SECONDS: float = 300.0

    # --- Web search / scraping (Tavily) ---
    TAVILY_API_KEY: str | None = None

    # --- Redis ---
    REDIS_URL: str = "redis://localhost:6379/0"

    # --- Compaction (ADR 005/016, issue #12) ---
    # Hybrid preserve+summarize fires when the estimated context
    # reaches COMPACTION_TRIGGER_RATIO of the model window. The
    # window is configurable so the trigger is testable (and the
    # live probe reproducible) without an 800k-token conversation.
    COMPACTION_CONTEXT_WINDOW_TOKENS: int = 1_000_000
    COMPACTION_TRIGGER_RATIO: float = 0.8
    COMPACTION_KEEP_RECENT_MESSAGES: int = 20

    # --- Credits (ADR 008/013) ---
    # Spendable remainder is cap_cents + balance_cents (balance starts at
    # 0 and decreases as credits are spent; see app/services/credits.py).
    # New self-registered accounts start at US$ 2.00 (issue #102);
    # the seeded demo account gets its own cap from
    # SEED_DEMO_CAP_CENTS (default 500) at seed time.
    CREDIT_DEFAULT_CAP_CENTS: int = 200
    CREDIT_RESERVE_CENTS: int = 5
    CREDIT_PRICE_CENTS_PER_1K_TOKENS: float = 0.05

    # --- Rate limiting (issue #102) ---
    # Redis fixed windows protecting the public demo: login and
    # signup per IP, chat turns per user. A max/window of 0
    # disables that check. On Redis failure the limiter fails
    # open (demo stays up) and the credit cap still bounds spend;
    # see app/services/rate_limit.py.
    RATE_LIMIT_LOGIN_MAX: int = 10
    RATE_LIMIT_LOGIN_WINDOW_SECONDS: int = 60
    RATE_LIMIT_SIGNUP_MAX: int = 5
    RATE_LIMIT_SIGNUP_WINDOW_SECONDS: int = 3600
    RATE_LIMIT_CHAT_MAX: int = 20
    RATE_LIMIT_CHAT_WINDOW_SECONDS: int = 3600

    # --- MCP differential (ADR 023, issue #45) ---
    # One Streamable HTTP MCP server (the bundled example server on
    # loopback by default), a persisted registry, and an allowlist:
    # tools the server lists but the allowlist omits stay registered
    # disabled and are denied (audited) on invocation.
    MCP_SERVER_ID: str = "trilha-example"
    MCP_SERVER_URL: str = "http://127.0.0.1:8000/mcp-example"
    MCP_TIMEOUT_SECONDS: float = 15.0
    MCP_ALLOWED_TOOLS: str = (
        "mcp_time_now,mcp_calculator,mcp_filesystem_readonly,mcp_audit_lookup"
    )
    MCP_REGISTRY_TTL_SECONDS: int = 300

    # --- External MCP servers (issues #140-#142, spike #139) ---
    # Free, read-only, no-key servers only (zero-cost rule). Each
    # server is registered in code with a per-tool allowlist; this
    # flag is the kill switch for all of them. External output is
    # untrusted data: capped before it enters the prompt, with the
    # truncation declared, and no user/conversation ids are sent.
    MCP_EXTERNAL_ENABLED: bool = True
    MCP_EXTERNAL_TIMEOUT_SECONDS: float = 15.0
    MCP_EXTERNAL_MAX_CHARS: int = 12_000
    MCP_CONTEXT7_URL: str = "https://mcp.context7.com/mcp"
    MCP_DEEPWIKI_URL: str = "https://mcp.deepwiki.com/mcp"
    MCP_HUGGINGFACE_URL: str = "https://huggingface.co/mcp"

    # --- Cross-conversation memory (MAGMA-lite, ADR 046, issue #69) ---
    # Extraction runs off the reply path on a cheap model; retrieval
    # injects a delimited, budgeted block of active facts. The
    # confidence threshold discards (audited) weak candidates.
    MEMORY_MODEL: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    MEMORY_BUDGET_TOKENS: int = 300
    MEMORY_CONFIDENCE_THRESHOLD: float = 0.6
    MEMORY_MAX_ACTIVE: int = 200
    MEMORY_EXTRACTION_TIMEOUT_SECONDS: float = 30.0

    # --- External connectors (issue #46) ---
    # Google Drive read-only OAuth. Empty = connector disabled
    # (status reports configured=false, authorize returns 503).
    # Secrets via env only; tokens encrypted at rest.
    GOOGLE_OAUTH_CLIENT_ID: str = ""
    GOOGLE_OAUTH_CLIENT_SECRET: str = ""
    GOOGLE_OAUTH_REDIRECT_URI: str = ""


settings = Settings()
