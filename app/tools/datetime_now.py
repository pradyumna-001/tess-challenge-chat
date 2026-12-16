"""Datetime tool — Tier 2 deterministic tool (ADR 023).

Returns the current server time with an explicit timezone (America/Sao_Paulo
default). Deterministic, cheap, no external call.

Contract:
- Pydantic input schema (validated)
- Structured output ``{content, error, error_type}``
- Timezone explicitly reported so the answer is unambiguous
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

_DEFAULT_TIMEZONE = "America/Sao_Paulo"


class DatetimeNowInput(BaseModel):
    """Validated input for the datetime_now tool."""

    timezone: str = Field(
        default=_DEFAULT_TIMEZONE,
        description="IANA timezone name (default America/Sao_Paulo).",
    )


class DatetimeNowOutput(BaseModel):
    """Structured tool output."""

    content: str
    timezone: str
    error: str | None = None
    error_type: str | None = None


def datetime_now(timezone: str = _DEFAULT_TIMEZONE) -> DatetimeNowOutput:
    """Return the current time in the given IANA timezone.

    Unknown timezones produce a typed error rather than a crash.
    """
    try:
        tz = ZoneInfo(timezone)
    except (KeyError, ValueError):
        return DatetimeNowOutput(
            content="",
            timezone=timezone,
            error=f"unknown timezone: {timezone}",
            error_type="tool_invalid_input",
        )

    now = datetime.now(tz)
    return DatetimeNowOutput(
        content=now.isoformat(),
        timezone=timezone,
    )
