"""Route-level tests for app.api.routes.conversations POST /conversations (issue #36).

Uses FastAPI TestClient with dependency overrides for the database session
and the current user, so no live PostgreSQL is required. Follows the mocked
session pattern established in tests/test_auth.py and tests/test_chat.py.

Covers: 201 created with {id, title, created_at}, 401 without token,
owner association (user_id = token sub), appears in GET list for owner,
excluded for other users, conversation_created audit event with
correlation_id.
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_manager
from app.db.session import get_db
from app.main import app


def _mock_session(conversations=None, user_id=None):
    """Build an AsyncMock session supporting create + list route operations.

    create_conversation uses db.add / db.flush / db.refresh / db.commit.
    list_conversations uses db.execute(...).scalars().all().
    """
    session = AsyncMock()
    result = MagicMock()
    filtered = conversations or []
    if user_id is not None:
        filtered = [c for c in filtered if str(getattr(c, "user_id", None)) == str(user_id)]
    filtered = [c for c in filtered if not getattr(c, "is_archived", False)]
    result.scalars.return_value.all.return_value = filtered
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


def _make_user(user_id="user-123"):
    u = MagicMock()
    u.id = user_id
    u.email = "alice@example.com"
    u.is_active = True
    return u


def _make_conversation(conv_id, user_id, title, updated_at):
    conv = MagicMock()
    conv.id = conv_id
    conv.user_id = user_id
    conv.title = title
    conv.title_source = "provisional"
    conv.updated_at = updated_at
    conv.is_archived = False
    return conv


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _post_create(client, body, session, user=None):
    current_user = user or _make_user()
    app.dependency_overrides[get_db] = _override_get_db(session)
    app.dependency_overrides[get_current_manager] = _override_current_user(current_user)
    try:
        return client.post("/api/conversations", json=body)
    finally:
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


def _added_objects(session):
    return [a[0][0] for a in session.add.call_args_list]


def test_create_conversation_201_returns_id_title_created_at(client):
    session = _mock_session()
    resp = _post_create(client, {"title": "Minha primeira conversa"}, session)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert "id" in body and body["id"]
    assert body["title"] == "Minha primeira conversa"
    assert "created_at" in body
    # A Conversation and an AuditEvent were added and committed.
    added = _added_objects(session)
    assert any(type(a).__name__ == "Conversation" for a in added), added
    assert any(
        getattr(a, "event_name", None) == "conversation_created" for a in added
    ), added
    assert session.commit.await_count >= 1


def test_create_conversation_owner_association(client):
    """The created conversation belongs to the current user (JWT sub)."""
    session = _mock_session()
    user = _make_user("user-42")
    resp = _post_create(client, {"title": "Owned"}, session, user=user)
    assert resp.status_code == 201, resp.text
    added = _added_objects(session)
    conv = next(a for a in added if type(a).__name__ == "Conversation")
    assert str(conv.user_id) == "user-42"


def test_create_conversation_401_without_token(client):
    session = _mock_session()
    resp = client.post("/api/conversations", json={"title": "x"})
    assert resp.status_code == 401, resp.text


def test_create_conversation_audit_event_has_correlation_id(client):
    session = _mock_session()
    resp = _post_create(client, {"title": "t"}, session)
    assert resp.status_code == 201, resp.text
    added = _added_objects(session)
    audit = next(
        a for a in added if getattr(a, "event_name", None) == "conversation_created"
    )
    assert audit.correlation_id  # correlation id recorded from request middleware


def test_created_conversation_appears_in_get_list_for_owner(client):
    now = datetime.utcnow()
    created = _make_conversation("conv-new", "user-123", "New", now)
    resp = _get_conversations(client, [created], user=_make_user("user-123"))
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()}
    assert "conv-new" in ids


def test_created_conversation_excluded_for_other_user(client):
    now = datetime.utcnow()
    created = _make_conversation("conv-new", "user-123", "New", now)
    resp = _get_conversations(client, [created], user=_make_user("user-other"))
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()}
    assert "conv-new" not in ids
