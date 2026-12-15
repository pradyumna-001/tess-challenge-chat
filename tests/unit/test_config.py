"""Unit tests for application configuration in app.core.config.

Tests Settings loading and defaults. Uses environment variables set in
the test process to override any values from the local .env file.
"""

import os
from app.core.config import Settings


def test_settings_defaults(monkeypatch):
    """Settings uses defaults for optional fields."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@localhost:5432/test")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-nvidia-key")
    # Override any .env value for TAVILY_API_KEY so the test is deterministic.
    monkeypatch.setenv("TAVILY_API_KEY", "")

    settings = Settings()
    assert settings.APP_NAME == "Trilha"
    assert settings.APP_VERSION == "0.1.0"
    assert settings.ENVIRONMENT == "development"
    assert settings.ALGORITHM == "HS256"
    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES == 30
    assert settings.NVIDIA_BASE_URL == "https://integrate.api.nvidia.com/v1"
    assert settings.NVIDIA_MODEL == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert settings.NVIDIA_FALLBACK_MODEL == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert settings.TAVILY_API_KEY == ""
    assert settings.REDIS_URL == "redis://localhost:6379/0"


def test_settings_required_fields_have_no_default():
    """DATABASE_URL, SECRET_KEY, NVIDIA_API_KEY are required (no default)."""
    from pydantic.fields import PydanticUndefined

    required = Settings.model_fields
    for field_name in ("DATABASE_URL", "SECRET_KEY", "NVIDIA_API_KEY"):
        field = required[field_name]
        assert field.default is PydanticUndefined, (
            f"{field_name} should be required (no default)"
        )


def test_settings_optional_fields_have_defaults():
    """Optional fields have sensible defaults."""
    settings = Settings.__new__(Settings)  # bypass env loading
    # Check default values are defined on the model fields.
    defaults = Settings.model_fields
    assert defaults["ENVIRONMENT"].default == "development"
    assert defaults["ALGORITHM"].default == "HS256"
    assert defaults["ACCESS_TOKEN_EXPIRE_MINUTES"].default == 30
    assert defaults["TAVILY_API_KEY"].default is None
    assert defaults["REDIS_URL"].default == "redis://localhost:6379/0"
