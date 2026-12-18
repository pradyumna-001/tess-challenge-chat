"""Eval test for tool happy path (CLAUDE.md §7, ADR 006, ADR 024).

Proves: internet question → response with cited source + audit.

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
from app.tools.web_search import WebSearchOutput, WebSearchResult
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
async def test_tool_happy_path_cites_source_and_audits(db_session, monkeypatch):
    """Internet question → cited source + tool_call_succeeded + message_completed."""
    unique_email = f"eval-happy-{uuid.uuid4().hex[:8]}@example.com"
    user = User(
        email=unique_email,
        password_hash=hash_password("x"),
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)

    conv = Conversation(user_id=str(user.id), title="eval happy")
    db_session.add(conv)
    await db_session.flush()

    canned = WebSearchOutput(
        results=[
            WebSearchResult(
                title="Source Page",
                url="https://example.com/source",
                content="The answer is 42.",
            )
        ],
        source_url="https://example.com/source",
        title="Source Page",
        fetched_at="2026-12-15T00:00:00+00:00",
    )

    async def _fake_web_search(query, max_results=5, client=None):
        return canned

    monkeypatch.setattr(nodes_mod, "_web_search_fn", _fake_web_search)
    monkeypatch.setattr(
        chat_mod,
        "llm_stream",
        _FakeLLMStream(
            scripts=[
                [("Looking up ", "Looking up ", [_web_search_tool_call()])],
                [("The answer is 42 per https://example.com/source (Source Page).", "The answer is 42 per https://example.com/source (Source Page).", None)],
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
                json={"content": "What is the answer?"},
                headers={"Authorization": f"Bearer {token}"},
            )
        assert resp.status_code == 200, resp.text
        body = resp.text
        assert "event: done\ndata:" in body
        assert "event: error" not in body
        assert "https://example.com/source" in body
        assert "Source Page" in body

        result = await db_session.execute(
            __import__("sqlalchemy", fromlist=["select"]).select(ToolCall).where(
                ToolCall.conversation_id == str(conv.id)
            )
        )
        assert result.scalars().all()

        result = await db_session.execute(
            __import__("sqlalchemy", fromlist=["select"]).select(AuditEvent).where(
                AuditEvent.conversation_id == str(conv.id)
            )
        )
        names = [e.event_name for e in result.scalars().all()]
        assert "tool_call_succeeded" in names
        assert "message_completed" in names
    finally:
        app.dependency_overrides.pop(get_db, None)
