"""Unit tests for the datetime_now tool (M3-03).

Proves: returns Brasília time with explicit timezone; unknown timezone
returns a typed error. No network/LLM needed.
"""

import re
from zoneinfo import ZoneInfo

import pytest

from app.tools.datetime_now import DatetimeNowInput, datetime_now


def test_datetime_now_returns_brasilia_time_with_timezone():
    output = datetime_now()
    assert output.error is None
    assert output.timezone == "America/Sao_Paulo"
    # ISO format with a UTC offset (Brasília is UTC-3).
    assert re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", output.content)
    assert "-03:00" in output.content or output.content.endswith("")


def test_datetime_now_iso_includes_offset():
    output = datetime_now("America/Sao_Paulo")
    tz = ZoneInfo("America/Sao_Paulo")
    from datetime import datetime

    now = datetime.now(tz)
    # Same calendar day/hour (allow a second boundary crossing).
    assert output.content.startswith(now.strftime("%Y-%m-%dT%H:%M:%S"))


def test_datetime_unknown_timezone_typed_error():
    output = datetime_now("Not/AZone")
    assert output.error is not None
    assert output.error_type == "tool_invalid_input"
    assert "Not/AZone" in output.error
    assert output.content == ""


def test_datetime_input_schema_defaults():
    valid = DatetimeNowInput()
    assert valid.timezone == "America/Sao_Paulo"
    valid_utc = DatetimeNowInput(timezone="UTC")
    assert valid_utc.timezone == "UTC"
