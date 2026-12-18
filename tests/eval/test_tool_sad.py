"""Eval test for tool sad path (CLAUDE.md §7, ADR 006, ADR 024).

Proves: dead URL / timeout / huge page → clear fallback + tool_call_failed
event; chat continues degraded.

``llm_stream`` and the Tavily tool function are monkeypatched, so no real
NVIDIA NIM / Tavily call is made. Runs without credentials.
"""

from httpx import AsyncClient, ASGITransport
import pytest

from app.main import app
import app.api.routes.chat as chat_mod
import app.graph.nodes as nodes_mod
from app.db.session import get_db
from app.db.models import AuditEvent, Conversation, ToolCall, User
from app.core.security import create_access_token, hash_password
from app.tools.web_search import WebSearchOutput
import uuid


def _web_search_tool_call() -> dict:
    return {
        "id": "call_1",
        "type": "function",
        "function": {"name": "web_search", 'arguments': '{"query": "q"}'},
    }


class _FakeLLMStream:
    def __init__(self, scripts):
        self.scripts = list(scripts)

    async def __call__(self, state, client=None, tools=None, model=None, system_prompt=None):
        for delta, accumulated, tool_calls in self.scripts.pop(0):
            state["tool_calls"] = tool_calls or []
            yield delta, accumulated, tool_calls


@pytest.mark.asyncio
async def test_tool_sad_path_timeout_fallback_and_audit(db_session, monkeypatch):
    """Tavily timeout → degraded answer continues, tool_call_failed audited."""
    unique_email = f"eval-sad-{uuid.uuid4().hex[:8]}@example.com"
    user = User(
        email=unique_email,
        password_hash=hash_password("x"),
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)

    conv = Conversation(user_id=str(user.id), title="eval sad")
    db_session.add(conv)
    await db_session.flush()

    # Tool returns a typed timeout error (no network).
    async def _fake_web_search_timeout(query, max_results=5, client=None):
        return WebSearchOutput(
            results=[],
            source_url=None,
            title=None,
            fetched_at="2026-12-15T00:00:00+00:00",
            error="tavily request timed out after 15s",
            error_type="tool_timeout",
        )

    monkeypatch.setattr(nodes_mod, "_web_search_fn", _fake_web_search_timeout)
    monkeypatch.setattr(
        chat_mod,
        "llm_stream",
        _FakeLLMStream(
            scripts=[
                [("Searching... ", "Searching... ", [_web_search_tool_call()])],
                [("I could not complete the search. ", "I could not complete the search, but here is a general answer.", None)],
            ]
        ),
    )

    token = create_access_token({"sub": str(user.id)})
    transport = ASGITransport(app=app)

    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                f"/api/chat/{conv.id}/message",
                json={"content": "What is happening now?"},
                headers={"Authorization": f"Bearer {token}"},
            )
        assert resp.status_code == 200, resp.text
        body = resp.text
        # Chat continues degraded (no SSE error event cutting the stream).
        assert "event: done\ndata:" in body
        assert "event: error" not in body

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
    finally:
        app.dependency_overrides.pop(get_db, None)
