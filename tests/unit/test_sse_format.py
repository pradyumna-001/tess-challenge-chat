"""Unit tests for SSE event formatting in app.api.routes.chat.

Tests the ``_sse()`` helper that formats server-sent events.
No database, no LLM — pure string formatting logic.
"""

import app.api.routes.chat as chat_mod


def test_sse_event_string_data():
    """_sse() with string data produces 'event: X\ndata: Y\n\n'."""
    result = chat_mod._sse("token", "hello ")
    assert result == "event: token\ndata: hello \n\n"


def test_sse_event_json_data():
    """_sse() with non-string data serializes to JSON."""
    result = chat_mod._sse("done", {"latency_ms": 123})
    assert result.startswith("event: done\ndata: ")
    assert '"latency_ms": 123' in result
    assert result.endswith("\n\n")


def test_sse_event_dict_with_non_ascii():
    """_sse() escapes non-ASCII in JSON payload (json.dumps default)."""
    result = chat_mod._sse("token", {"msg": "Olá, mundo!"})
    # json.dumps escapes non-ASCII by default: \u00e1
    assert "\\u00e1" in result
    assert result.endswith("\n\n")


def test_sse_event_empty_data():
    """_sse() with empty string data."""
    result = chat_mod._sse("done", {})
    assert result == "event: done\ndata: {}\n\n"
