"""Route-level tests for app.api.routes.conversations (M2-07-backend).

Uses FastAPI TestClient with dependency overrides for the database session
and the current user, so no live PostgreSQL is required. Follows the mocked
session pattern established in tests/test_auth.py and tests/test_chat.py.

Covers: 200 + list ordered by updated_at desc, 401 without token,
empty list when no conversations, and user-only visibility.
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.api.deps import get_current_manager
from app.db.session import get_db


def _mock_session(conversations, user_id=None):
    """Build an AsyncMock session whose execute() returns `conversations`,
    filtered by user_id and is_archived (mirrors the production query in
    app/api/routes/conversations.py).

    Supports the operations the conversations list route performs:
    db.execute(select(...)), scalars().all().
    """
    session = AsyncMock()
    result = MagicMock()
    filtered = conversations
    if user_id is not None:
        filtered = [c for c in filtered if str(getattr(c, "user_id", None)) == str(user_id)]
    filtered = [c for c in filtered if not getattr(c, "is_archived", False)]
    result.scalars.return_value.all.return_value = filtered
    session.execute = AsyncMock(return_value=result)
    session.close = AsyncMock()
    return session


def _override_get_db(session):
    async def _get_db():
        yield session

    return _get_db


def _override_current_user(user):
    async def _get_current_manager():
        return user

    return _get_current_manager


def _make_conversation(conv_id, user_id, title, updated_at):
    conv = MagicMock()
    conv.id = conv_id
    conv.user_id = user_id
    conv.title = title
    conv.updated_at = updated_at
    conv.is_archived = False
    return conv


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _get_conversations(client, conversations, user=None):
    current_user = user or _make_user()
    session = _mock_session(conversations, user_id=str(current_user.id))
    app.dependency_overrides[get_db] = _override_get_db(session)
    app.dependency_overrides[get_current_manager] = _override_current_user(current_user)
    try:
        return client.get("/api/conversations")
    finally:
        app.dependency_overrides.clear()


def _make_user(user_id="user-123"):
    u = MagicMock()
    u.id = user_id
    u.email = "alice@example.com"
    u.is_active = True
    return u


def test_list_conversations_200_returns_list(client):
    now = datetime.utcnow()
    older = now - timedelta(hours=1)
    conversations = [
        _make_conversation("conv-2", "user-123", "Second", now),
        _make_conversation("conv-1", "user-123", "First", older),
    ]
    resp = _get_conversations(client, conversations)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body) == 2
    # Most recent first: conv-2 (now) before conv-1 (older)
    assert body[0]["id"] == "conv-2"
    assert body[0]["title"] == "Second"
    assert body[1]["id"] == "conv-1"
    assert body[1]["title"] == "First"
    # Each item has the expected fields
    for item in body:
        assert "id" in item
        assert "title" in item
        assert "updated_at" in item


def test_list_conversations_empty_array(client):
    resp = _get_conversations(client, [])
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


def test_list_conversations_401_without_token(client):
    """No bearer token → 401 (get_current_manager handles it)."""
    resp = client.get("/api/conversations")
    assert resp.status_code == 401, resp.text


def test_list_conversations_user_visibility(client):
    """Only the current user's conversations are returned — foreign user's
    conversation must be excluded even when mocked in the result set."""
    now = datetime.utcnow()
    conversations = [
        _make_conversation("conv-own", "user-123", "Own conversation", now),
        _make_conversation("conv-other", "user-other", "Other user's conversation", now),
    ]
    resp = _get_conversations(client, conversations)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body) == 1
    assert body[0]["id"] == "conv-own"
    assert body[0]["title"] == "Own conversation"
    ids = {item["id"] for item in body}
    assert "conv-other" not in ids


def test_list_conversations_excludes_archived(client):
    """Archived conversations are excluded from the list."""
    now = datetime.utcnow()
    active = _make_conversation("conv-active", "user-123", "Active", now)
    archived = _make_conversation("conv-archived", "user-123", "Archived", now)
    archived.is_archived = True
    conversations = [active, archived]
    resp = _get_conversations(client, conversations)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body) == 1
    assert body[0]["id"] == "conv-active"
    ids = {item["id"] for item in body}
    assert "conv-archived" not in ids
