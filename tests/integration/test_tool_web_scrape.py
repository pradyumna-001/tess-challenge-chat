"""Integration tests for web_scrape through the chat route (M3-02).

Proves the end-to-end tool loop without calling NVIDIA NIM or Tavily:

- LLM requests web_scrape → tool executed → result fed back → final answer
  cites the source URL/title (SSE stream).
- Tool error → typed error surfaced, chat continues, `tool_call_failed` audited.
- Tool result persisted as ToolCall rows for audit reconstruction.

Uses testcontainers PostgreSQL via conftest.py (db_session fixture).
``llm_stream`` and ``web_scrape_fn`` are monkeypatched, so no network/LLM call
is made. Uses httpx.AsyncClient with ASGITransport.

Sources: ADR 006 (tool contract), ADR 020 (SSE streaming), ADR 023 (tool
inventory), ADR 032 (integration tests with testcontainers).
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
from app.tools.web_scrape import WebScrapeOutput, WebScrapeResult


class _FakeLLMStream:
    """Fake ``llm_stream`` yielding 3-tuples (delta, accumulated, tool_calls)."""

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


def _web_scrape_tool_call() -> dict:
    return {
        "id": "call_1",
        "type": "function",
        "function": {
            "name": "web_scrape",
            'arguments': '{"url": "https://example.com/page"}',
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
async def test_web_scrape_tool_loop_cites_source(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    """LLM requests web_scrape → result fed back → final answer cites source."""
    conv = Conversation(user_id=str(test_user.id), title="Web scrape test")
    db_session.add(conv)
    await db_session.flush()

    canned_output = WebScrapeOutput(
        results=[
            WebScrapeResult(
                title="Example Page",
                url="https://example.com/page",
                content="The page says the answer is 42.",
            )
        ],
        source_url="https://example.com/page",
        title="Example Page",
        fetched_at="2026-12-15T00:00:00+00:00",
    )

    # Monkeypatch Tavily Extract tool function to return canned results (no network).
    async def _fake_web_scrape(url, client=None):
        return canned_output

    monkeypatch.setattr(nodes_mod, "_web_scrape_fn", _fake_web_scrape)

    # First llm_stream pass: LLM requests web_scrape.
    # Second pass: LLM incorporates result into final answer.
    fake_stream = _FakeLLMStream(
        scripts=[
            # Call 1: yield a token and set tool_calls so tool_execute runs.
            [("Scraping...", "Scraping...", [_web_scrape_tool_call()])],
            # Call 2: yield the final answer after tool results are fed back.
            [("Based on https://example.com/page (Example Page): ", "Based on https://example.com/page (Example Page): ", None)],
        ]
    )
    monkeypatch.setattr(chat_mod, "llm_stream", fake_stream)

    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "Scrape https://example.com/page and tell me the answer."},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.text

    # Streamed tokens from both passes.
    assert "event: token\ndata: \"Scraping...\"" in body
    assert "event: token\ndata: \"Based on \"" in body
    assert "event: done\ndata:" in body
    assert "event: error" not in body

    # The cited source URL should appear in the tool result fed to the model.
    assert "https://example.com/page" in body
    assert "Example Page" in body

    # Tool call persisted for audit reconstruction.
    result = await db_session.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(ToolCall).where(
            ToolCall.conversation_id == str(conv.id)
        )
    )
    tool_calls = result.scalars().all()
    assert len(tool_calls) >= 1
    assert tool_calls[0].tool_name == "web_scrape"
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
async def test_web_scrape_tool_error_continues_chat(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    """Tavily Extract error → typed error surfaced, chat continues, tool_call_failed audited."""
    conv = Conversation(user_id=str(test_user.id), title="Web scrape error test")
    db_session.add(conv)
    await db_session.flush()

    # Monkeypatch Tavily Extract tool function to return a typed error (no network).
    async def _fake_web_scrape_error(url, client=None):
        return WebScrapeOutput(
            results=[],
            source_url=None,
            title=None,
            fetched_at="2026-12-15T00:00:00+00:00",
            error="tavily extract timed out after 15s",
            error_type="tool_timeout",
        )

    monkeypatch.setattr(nodes_mod, "_web_scrape_fn", _fake_web_scrape_error)

    # First pass: LLM requests web_scrape. Second pass: LLM answers despite error.
    fake_stream = _FakeLLMStream(
        scripts=[
            [("Scraping...", "Scraping...", [_web_scrape_tool_call()])],
            [("I could not scrape, ", "I could not scrape, but here is a guess.", None)],
        ]
    )
    monkeypatch.setattr(chat_mod, "llm_stream", fake_stream)

    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "Scrape https://example.com/page and tell me the answer."},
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
