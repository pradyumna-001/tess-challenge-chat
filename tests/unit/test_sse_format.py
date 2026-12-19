"""Unit tests for SSE event formatting in app.api.routes.chat.

Tests the ``_sse()`` helper that formats server-sent events.
No database, no LLM — pure string formatting logic.

Contract (issue #65): every payload is JSON-encoded, so token deltas
are JSON strings on exactly one ``data:`` line. Newlines, leading
spaces and JSON-looking text inside a delta can no longer break SSE
frame boundaries.
"""

import json

import app.api.routes.chat as chat_mod


def test_sse_token_delta_is_json_string():
    """_sse() with string data emits a quoted JSON string payload."""
    result = chat_mod._sse("token", "hello ")
    assert result == 'event: token\ndata: "hello "\n\n'


def test_sse_token_delta_with_newlines_stays_one_data_line():
    """A multiline delta is escaped, never split across SSE lines."""
    delta = "```python\ndef soma(a, b):\n\n    return a + b\n```"
    result = chat_mod._sse("token", delta)
    lines = [line for line in result.splitlines() if line]
    assert lines[0] == "event: token"
    assert len(lines) == 2
    assert lines[1].startswith("data: ")
    assert json.loads(lines[1][len("data: ") :]) == delta
    assert result.endswith("\n\n")


def test_sse_token_delta_leading_space_and_json_looking_text():
    """Leading spaces and JSON-looking deltas round-trip as strings."""
    for delta in (" do Brasil", "42", '"quoted"', "true", "\n- item"):
        result = chat_mod._sse("token", delta)
        payload = result.splitlines()[1][len("data: ") :]
        assert json.loads(payload) == delta


def test_sse_event_json_data():
    """_sse() with non-string data serializes to JSON."""
    result = chat_mod._sse("done", {"latency_ms": 123})
    assert result.startswith("event: done\ndata: ")
    assert '"latency_ms": 123' in result
    assert result.endswith("\n\n")


def test_sse_event_dict_with_non_ascii():
    """Non-ASCII stays readable (ensure_ascii=False) and round-trips."""
    result = chat_mod._sse("token", {"msg": "Olá, mundo!"})
    payload = result.splitlines()[1][len("data: ") :]
    assert json.loads(payload) == {"msg": "Olá, mundo!"}
    assert result.endswith("\n\n")


def test_sse_event_empty_data():
    """_sse() with empty dict data."""
    result = chat_mod._sse("done", {})
    assert result == "event: done\ndata: {}\n\n"
