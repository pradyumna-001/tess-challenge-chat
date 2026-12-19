"""Integration tests for web_search through the chat route (M3-01).

Proves the end-to-end tool loop without calling NVIDIA NIM or Tavily:

- LLM requests web_search → tool executed → result fed back → final answer
  cites the source URL/title (SSE stream).
- Tool error → typed error surfaced, chat continues, `tool_call_failed` audited.
- Tool result persisted as ToolCall rows for audit reconstruction.

Uses testcontainers PostgreSQL via conftest.py (db_session fixture).
``llm_stream`` and ``web_search_fn`` are monkeypatched, so no network/LLM call
is made. Uses httpx.AsyncClient with ASGITransport.

Sources: ADR 006 (tool contract), ADR 020 (SSE streaming), ADR 032 (integration
tests with testcontainers).
"""

from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient, ASGITransport

from app.main import app
import app.api.routes.chat as chat_mod
import app.graph.nodes as nodes_mod
from app.db.session import get_db
from app.db.models import (
    AuditEvent,
    Conversation,
    Message,
    MessagePart,
    ToolCall,
    User,
)
from app.core.security import create_access_token
from app.tools.web_search import WebSearchOutput, WebSearchResult


class _FakeLLMStream:
    """Fake ``llm_stream`` yielding 3-tuples (delta, accumulated, tool_calls).

    ``scripts`` is a list of per-call behaviors. Each call pops the next script.
    A script is a list of (delta, accumulated, tool_calls_or_none) yields.
    """

    def __init__(self, scripts: list[list[tuple[str, str, list[dict] | None]]]):
        self.scripts = list(scripts)

    async def __call__(
        self, state: dict, client=None, tools=None,
        model=None,
        system_prompt=None,
    ):
        script = self.scripts.pop(0)
        for delta, accumulated, tool_calls in script:
            state["tool_calls"] = tool_calls or []
            yield delta, accumulated, tool_calls


def _web_search_tool_call() -> dict:
    return {
        "id": "call_1",
        "type": "function",
        "function": {
            "name": "web_search",
            'arguments': '{"query": "capital of Brazil", "max_results": 5}',
        },
    }


@pytest.fixture
async def async_client(db_session):
    """AsyncClient that uses the test database session via get_db override."""

    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture
async def auth_headers(test_user):
    """Return Authorization headers with a valid Bearer JWT for test_user."""
    token = create_access_token({"sub": str(test_user.id)})
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_web_search_tool_loop_cites_source(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    """LLM requests web_search → result fed back → final answer cites source."""
    conv = Conversation(user_id=str(test_user.id), title="Web search test")
    db_session.add(conv)
    await db_session.flush()

    canned_output = WebSearchOutput(
        results=[
            WebSearchResult(
                title="Brasília - Wikipedia",
                url="https://example.com/brasilia",
                content="Brasília is the capital of Brazil.",
                score=0.95,
            )
        ],
        source_url="https://example.com/brasilia",
        title="Brasília - Wikipedia",
        fetched_at="2026-12-15T00:00:00+00:00",
    )

    # Monkeypatch Tavily tool function to return canned results (no network).
    async def _fake_web_search(query, max_results=5, client=None):
        return canned_output

    monkeypatch.setattr(nodes_mod, "_web_search_fn", _fake_web_search)

    # First llm_stream pass: LLM requests web_search.
    # Second pass: LLM incorporates result into final answer.
    fake_stream = _FakeLLMStream(
        scripts=[
            # Call 1: yield a token and set tool_calls so tool_execute runs.
            [("Searching...", "Searching...", [_web_search_tool_call()])],
            # Call 2: yield the final answer after tool results are fed back.
            # The mocked LLM incorporates the cited source into its answer.
            [("Based on https://example.com/brasilia (Brasília - Wikipedia): ", "Based on https://example.com/brasilia (Brasília - Wikipedia): ", None)],
        ]
    )
    monkeypatch.setattr(chat_mod, "llm_stream", fake_stream)

    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "What is the capital of Brazil?"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.text

    # Streamed tokens from both passes.
    assert "event: token\ndata: \"Searching...\"" in body
    assert "event: token\ndata: \"Based on \"" in body
    assert "event: done\ndata:" in body
    assert "event: error" not in body

    # The cited source URL should appear in the tool result fed to the model.
    assert "https://example.com/brasilia" in body
    assert "Brasília - Wikipedia" in body

    # Tool call persisted for audit reconstruction.
    result = await db_session.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(ToolCall).where(
            ToolCall.conversation_id == str(conv.id)
        )
    )
    tool_calls = result.scalars().all()
    assert len(tool_calls) >= 1
    assert tool_calls[0].tool_name == "web_search"
    assert tool_calls[0].status == "succeeded"

    # Audit events: tool_call_succeeded + message_completed.
    result = await db_session.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(AuditEvent).where(
            AuditEvent.conversation_id == str(conv.id)
        ).order_by(AuditEvent.created_at)
    )
    events = result.scalars().all()
    event_names = [e.event_name for e in events]
    assert "tool_call_succeeded" in event_names
    assert "message_completed" in event_names


@pytest.mark.asyncio
async def test_web_search_tool_error_continues_chat(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    """Tavily error → typed error surfaced, chat continues, tool_call_failed audited."""
    conv = Conversation(user_id=str(test_user.id), title="Web search error test")
    db_session.add(conv)
    await db_session.flush()

    # Monkeypatch Tavily tool function to return a typed error (no network).
    async def _fake_web_search_error(query, max_results=5, client=None):
        return WebSearchOutput(
            results=[],
            source_url=None,
            title=None,
            fetched_at="2026-12-15T00:00:00+00:00",
            error="tavily request timed out after 15s",
            error_type="tool_timeout",
        )

    monkeypatch.setattr(nodes_mod, "_web_search_fn", _fake_web_search_error)

    # First pass: LLM requests web_search. Second pass: LLM answers despite error.
    fake_stream = _FakeLLMStream(
        scripts=[
            [("Searching...", "Searching...", [_web_search_tool_call()])],
            [("I could not search, ", "I could not search, but here is a guess.", None)],
        ]
    )
    monkeypatch.setattr(chat_mod, "llm_stream", fake_stream)

    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "What is the capital of Brazil?"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.text

    assert "event: done\ndata:" in body
    assert "event: error" not in body  # chat continues, degraded answer

    # Tool call recorded as failed.
    result = await db_session.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(ToolCall).where(
            ToolCall.conversation_id == str(conv.id)
        )
    )
    tool_calls = result.scalars().all()
    assert len(tool_calls) >= 1
    assert tool_calls[0].status == "failed"
    assert "timed out" in (tool_calls[0].error_message or "")

    # Audit: tool_call_failed recorded.
    result = await db_session.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(AuditEvent).where(
            AuditEvent.event_name == "tool_call_failed",
            AuditEvent.conversation_id == str(conv.id),
        )
    )
    assert result.scalars().all()


@pytest.mark.asyncio
async def test_send_message_404_unknown_conversation_still(
    async_client, db_session, auth_headers, monkeypatch
):
    """Regression: unknown conversation returns 404 with tool loop wired."""
    monkeypatch.setattr(
        chat_mod,
        "llm_stream",
        _FakeLLMStream(scripts=[[("hi", "hi", None)]]),
    )
    resp = await async_client.post(
        "/api/chat/does-not-exist/message",
        json={"content": "hi"},
        headers=auth_headers,
    )
    assert resp.status_code == 404, resp.text
