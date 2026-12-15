"""Unit tests for AgentState building in app.graph.checkpointer.

Tests ``build_state()`` creates a correct initial AgentState for a turn.
No database, no LLM — pure dict construction logic.
"""

from app.graph.checkpointer import build_state


def test_build_state_defaults():
    """build_state() returns a state with all expected keys and defaults."""
    state = build_state(
        conversation_id="conv-1",
        user_id="user-1",
        correlation_id="corr-1",
        messages=[{"role": "user", "content": "hello"}],
        user_message="hello",
    )

    assert state["conversation_id"] == "conv-1"
    assert state["user_id"] == "user-1"
    assert state["correlation_id"] == "corr-1"
    assert state["messages"] == [{"role": "user", "content": "hello"}]
    assert state["user_message"] == "hello"
    assert state["tool_calls"] == []
    assert state["tool_results"] == []
    assert state["response"] is None
    assert state["model"] is None
    assert state["tokens_used"] is None
    assert state["cost_cents"] is None
    assert state["latency_ms"] is None
    assert state["error"] is None
    assert state["next"] == "llm_reason"
    assert state["streaming"] is True


def test_build_state_no_user_message():
    """build_state() works without user_message."""
    state = build_state(
        conversation_id="conv-1",
        user_id="user-1",
        correlation_id="corr-1",
        messages=[],
    )
    assert state["user_message"] is None


def test_build_state_empty_messages():
    """build_state() with empty messages list."""
    state = build_state(
        conversation_id="conv-1",
        user_id="user-1",
        correlation_id="corr-1",
        messages=[],
        user_message="hi",
    )
    assert state["messages"] == []
    assert state["user_message"] == "hi"
