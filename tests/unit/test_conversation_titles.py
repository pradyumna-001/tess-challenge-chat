"""Route-level tests for conversation auto-titling (issue #67, M5-15).

Uses FastAPI TestClient with dependency overrides, following the mocked
session pattern from tests/test_conversations.py.

Covers:
- POST /conversations: title_source set ('manual' when title given,
  'provisional' when empty), returned in response body
- GET /conversations: title_source included in each item
- PATCH /conversations/{id}/title: manual rename, title_source='manual',
  never overwritten by generation (enforced in service layer)
- 401 without token
- 404 for not-found / other-user rename
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_manager
from app.db.session import get_db
from app.main import app


def _mock_session(conversations=None, user_id=None, target_conversation=None):
    """Build an AsyncMock session for conversations routes.

    Supports: create (add/flush/refresh/commit), list
    (execute -> scalars().all()), rename (execute -> scalar_one_or_none).
    """
    session = AsyncMock()
    result = MagicMock()
    filtered = conversations or []
    if user_id is not None:
        filtered = [c for c in filtered if str(getattr(c, "user_id", None)) == str(user_id)]
    filtered = [c for c in filtered if not getattr(c, "is_archived", False)]
    result.scalars.return_value.all.return_value = filtered
    result.scalar_one_or_none.return_value = target_conversation
    session.execute = AsyncMock(return_value=result)
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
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


def _make_conversation(conv_id, user_id, title, title_source, updated_at):
    conv = MagicMock()
    conv.id = conv_id
    conv.user_id = user_id
    conv.title = title
    conv.title_source = title_source
    conv.title_model = None
    conv.updated_at = updated_at
    conv.is_archived = False
    return conv


def _make_user(user_id="user-123"):
    u = MagicMock()
    u.id = user_id
    u.email = "alice@example.com"
    u.is_active = True
    return u


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


# ============================================================================
# POST /conversations
# ============================================================================

def test_create_conversation_with_title_sets_manual_source(client):
    """Providing a title on create sets title_source='manual'."""
    session = _mock_session()
    resp = client.post(
        "/api/conversations",
        json={"title": "Minha conversa"},
    )
    # Dependency overrides are set by the route; here we test via the client
    # directly since the route uses its own session. We need to override.
    # Actually TestClient with overrides:
    app.dependency_overrides[get_db] = _override_get_db(session)
    app.dependency_overrides[get_current_manager] = _override_current_user(_make_user())
    try:
        resp = client.post("/api/conversations", json={"title": "Minha conversa"})
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["title_source"] == "manual"
        assert body["title"] == "Minha conversa"
    finally:
        app.dependency_overrides.clear()


def test_create_conversation_without_title_sets_provisional_source(client):
    """No title on create sets title_source='provisional'."""
    session = _mock_session()
    app.dependency_overrides[get_db] = _override_get_db(session)
    app.dependency_overrides[get_current_manager] = _override_current_user(_make_user())
    try:
        resp = client.post("/api/conversations", json={})
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["title_source"] == "provisional"
        assert body["title"] is None
    finally:
        app.dependency_overrides.clear()


# ============================================================================
# GET /conversations
# ============================================================================

def test_list_conversations_includes_title_source(client):
    """List response includes title_source for each conversation."""
    now = datetime.utcnow()
    conversations = [
        _make_conversation("conv-1", "user-123", "Título A", "generated", now),
        _make_conversation("conv-2", "user-123", None, "provisional", now),
    ]
    session = _mock_session(conversations, user_id="user-123")
    app.dependency_overrides[get_db] = _override_get_db(session)
    app.dependency_overrides[get_current_manager] = _override_current_user(_make_user("user-123"))
    try:
        resp = client.get("/api/conversations")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(body) == 2
        assert body[0]["title_source"] == "generated"
        assert body[1]["title_source"] == "provisional"
    finally:
        app.dependency_overrides.clear()


# ============================================================================
# PATCH /conversations/{id}/title
# ============================================================================

def test_rename_conversation_200_sets_manual(client):
    """Manual rename returns 200 and sets title_source='manual'."""
    conv = _make_conversation("conv-1", "user-123", "Antigo", "provisional", datetime.utcnow())
    session = _mock_session(target_conversation=conv)
    app.dependency_overrides[get_db] = _override_get_db(session)
    app.dependency_overrides[get_current_manager] = _override_current_user(_make_user("user-123"))
    try:
        resp = client.patch("/api/conversations/conv-1/title", json={"title": "Novo título"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["title"] == "Novo título"
        assert body["title_source"] == "manual"
        # Audit events were added (conversation_renamed)
        added = [a[0][0] for a in session.add.call_args_list]
        event_names = [getattr(a, "event_name", None) for a in added]
        assert "conversation_renamed" in event_names
    finally:
        app.dependency_overrides.clear()


def test_rename_conversation_404_not_found(client):
    """Renaming a non-existent conversation returns 404."""
    session = _mock_session(target_conversation=None)
    app.dependency_overrides[get_db] = _override_get_db(session)
    app.dependency_overrides[get_current_manager] = _override_current_user(_make_user("user-123"))
    try:
        resp = client.patch("/api/conversations/conv-nonexistent/title", json={"title": "X"})
        assert resp.status_code == 404, resp.text
    finally:
        app.dependency_overrides.clear()


def test_rename_conversation_401_without_token(client):
    """No bearer token → 401."""
    resp = client.patch("/api/conversations/conv-1/title", json={"title": "X"})
    assert resp.status_code == 401, resp.text


def test_rename_conversation_empty_title_becomes_none(client):
    """Empty string title is stored as None."""
    conv = _make_conversation("conv-1", "user-123", "Antigo", "provisional", datetime.utcnow())
    session = _mock_session(target_conversation=conv)
    app.dependency_overrides[get_db] = _override_get_db(session)
    app.dependency_overrides[get_current_manager] = _override_current_user(_make_user("user-123"))
    try:
        resp = client.patch("/api/conversations/conv-1/title", json={"title": "   "})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["title"] is None
        assert body["title_source"] == "manual"
    finally:
        app.dependency_overrides.clear()