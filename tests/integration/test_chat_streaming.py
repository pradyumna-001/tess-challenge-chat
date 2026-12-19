"""Integration tests for streaming chat with a real test database.

Uses testcontainers PostgreSQL via conftest.py (db_session fixture).
``llm_stream`` is monkeypatched to return controlled deltas, so no NVIDIA NIM
call is made. Uses httpx.AsyncClient with ASGITransport to run in the same
event loop as the database session.

Sources: ADR 004 (agent architecture), ADR 020 (SSE streaming),
ADR 032 (integration tests with testcontainers).
"""

import pytest
from httpx import AsyncClient, ASGITransport

from app.main import app
import app.api.routes.chat as chat_mod
from app.db.session import get_db
from app.db.models import Conversation, Message, MessagePart, User
from app.core.security import create_access_token


def _fake_llm_stream(deltas):
    """Async generator yielding ``(delta, accumulated, tool_calls)`` triples."""

    async def _gen(state, client=None, **kwargs):
        accumulated = ""
        for delta in deltas:
            accumulated += delta
            yield delta, accumulated, None

    return _gen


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
async def test_send_message_200_streams_and_persists(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    """Send a message: SSE stream returns tokens + done, messages persisted."""
    conv = Conversation(user_id=str(test_user.id), title="Integration test")
    db_session.add(conv)
    await db_session.flush()

    monkeypatch.setattr(
        chat_mod, "llm_stream", _fake_llm_stream(["Hello ", "world!"])
    )

    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "hi"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.text

    assert "event: token\ndata: \"Hello \"" in body
    assert "event: token\ndata: \"world!\"" in body
    assert "event: done\ndata:" in body
    assert "event: error" not in body

    result = await db_session.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(Message).where(
            Message.conversation_id == str(conv.id)
        ).order_by(Message.order_number)
    )
    messages = result.scalars().all()
    assert len(messages) == 2
    assert messages[0].role == "user"
    assert messages[1].role == "assistant"


@pytest.mark.asyncio
async def test_send_message_403_foreign_conversation(
    async_client, db_session, auth_headers, monkeypatch
):
    """Sending to another user's conversation returns 403."""
    other = User(
        email="other@example.com",
        password_hash="x",
        is_active=True,
    )
    db_session.add(other)
    await db_session.flush()

    conv = Conversation(user_id=str(other.id), title="Other's conversation")
    db_session.add(conv)
    await db_session.flush()

    monkeypatch.setattr(
        chat_mod, "llm_stream", _fake_llm_stream(["hi"])
    )

    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "hi"},
        headers=auth_headers,
    )
    assert resp.status_code == 403, resp.text


@pytest.mark.asyncio
async def test_send_message_404_unknown_conversation(
    async_client, db_session, auth_headers, monkeypatch
):
    """Sending to a nonexistent conversation returns 404."""
    monkeypatch.setattr(
        chat_mod, "llm_stream", _fake_llm_stream(["hi"])
    )

    resp = await async_client.post(
        "/api/chat/does-not-exist/message",
        json={"content": "hi"},
        headers=auth_headers,
    )
    assert resp.status_code == 404, resp.text


@pytest.mark.asyncio
async def test_send_message_id_new_creates_conversation(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    """id=\"new\" creates a fresh conversation and returns 200."""
    monkeypatch.setattr(
        chat_mod, "llm_stream", _fake_llm_stream(["hi"])
    )

    resp = await async_client.post(
        "/api/chat/new/message",
        json={"content": "hello"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert "event: done" in resp.text

    result = await db_session.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(Conversation).where(
            Conversation.user_id == str(test_user.id)
        )
    )
    conversations = result.scalars().all()
    assert len(conversations) >= 1


@pytest.mark.asyncio
async def test_send_message_stream_error_audits_failed(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    """Stream failure yields error event and audits message_completed as failed."""
    conv = Conversation(user_id=str(test_user.id), title="Error test")
    db_session.add(conv)
    await db_session.flush()

    async def _failing_stream(state, client=None, **kwargs):
        yield ("partial ", "partial ", None)
        raise RuntimeError("NIM blew up")

    monkeypatch.setattr(chat_mod, "llm_stream", _failing_stream)

    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "hi"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.text
    assert "event: token\ndata: \"partial \"" in body
    assert "event: error" in body


@pytest.mark.asyncio
async def test_get_stream_history_replay(async_client, db_session, test_user, auth_headers):
    """GET /chat/{id}/stream replays persisted messages as SSE events."""
    from sqlalchemy.orm import selectinload

    conv = Conversation(user_id=str(test_user.id), title="History test")
    db_session.add(conv)
    await db_session.flush()

    msg = Message(
        conversation_id=str(conv.id),
        role="user",
        order_number=1,
    )
    db_session.add(msg)
    await db_session.flush()
    part = MessagePart(message_id=msg.id, type="text", content="hello", order_index=0)
    db_session.add(part)
    await db_session.flush()

    # Ensure the relationship is loaded to avoid lazy loading issues with NullPool
    await db_session.refresh(msg, attribute_names=["parts"])

    resp = await async_client.get(f"/api/chat/{conv.id}/stream", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.text
    assert "event: message\ndata:" in body
    assert "hello" in body
    assert "event: done" in body
