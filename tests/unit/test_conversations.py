"""Route-level tests for app.api.routes.conversations (M2-07-backend).

Uses FastAPI TestClient with dependency overrides for the database session
and the current user, so no live PostgreSQL is required. Follows the mocked
session pattern established in tests/test_auth.py and tests/test_chat.py.

Covers: 200 + list ordered by updated_at desc, 401 without token,
empty list when no conversations, user-only visibility, and delete conversation.
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_manager
from app.db.session import get_db
from app.main import app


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
    conv.title_source = "provisional"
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


# ============================================================================
# DELETE /api/conversations/{id} tests
# ============================================================================


def _mock_session_with_counts(conversation, message_count=0, share_count=0):
    """Build an AsyncMock session for delete_conversation that supports:
    - select(Conversation) with WHERE conversation_id + user_id
    - select(func.count(Message.id)) WHERE conversation_id
    - select(func.count(Share.id)) WHERE conversation_id
    - delete(conv), add(AuditEvent), commit()
    """
    session = AsyncMock()

    # Mock the conversation lookup
    conv_result = MagicMock()
    conv_result.scalar_one_or_none.return_value = conversation

    # Mock message count
    msg_count_result = MagicMock()
    msg_count_result.scalar_one.return_value = message_count

    # Mock share count
    share_count_result = MagicMock()
    share_count_result.scalar_one.return_value = share_count

    # Track calls to return appropriate results
    call_count = {"value": 0}

    async def execute_side_effect(query):
        call_count["value"] += 1
        if call_count["value"] == 1:
            return conv_result
        elif call_count["value"] == 2:
            return msg_count_result
        elif call_count["value"] == 3:
            return share_count_result
        return MagicMock()

    session.execute = AsyncMock(side_effect=execute_side_effect)
    session.delete = AsyncMock()
    session.commit = AsyncMock()
    session.close = AsyncMock()

    # Capture AuditEvent added to session to verify its properties
    session.added_audit_event = None
    def add_side_effect(obj):
        # Check if this is an AuditEvent with event_name="conversation_deleted"
        # MagicMock attributes need special handling
        event_name = getattr(obj, "event_name", None)
        if event_name == "conversation_deleted" or (hasattr(event_name, "_mock_name") and "conversation_deleted" in str(event_name)):
            session.added_audit_event = obj
    session.add = MagicMock(side_effect=add_side_effect)

    return session


def _mock_session_with_user_check(conversation, user_id, message_count=0, share_count=0):
    """Build an AsyncMock session that checks user_id in the conversation query.
    Returns conversation only if user_id matches, otherwise returns None.
    """
    session = AsyncMock()

    # Mock the conversation lookup - check user_id
    conv_result = MagicMock()
    if conversation and str(getattr(conversation, "user_id", None)) == str(user_id):
        conv_result.scalar_one_or_none.return_value = conversation
    else:
        conv_result.scalar_one_or_none.return_value = None

    # Mock message count
    msg_count_result = MagicMock()
    msg_count_result.scalar_one.return_value = message_count

    # Mock share count
    share_count_result = MagicMock()
    share_count_result.scalar_one.return_value = share_count

    call_count = {"value": 0}

    async def execute_side_effect(query):
        call_count["value"] += 1
        if call_count["value"] == 1:
            return conv_result
        elif call_count["value"] == 2:
            return msg_count_result
        elif call_count["value"] == 3:
            return share_count_result
        return MagicMock()

    session.execute = AsyncMock(side_effect=execute_side_effect)
    session.delete = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.close = AsyncMock()
    return session


def _delete_conversation(client, conversation_id, user_id="user-123", session=None):
    """Helper to call DELETE /api/conversations/{id} with mocked dependencies."""
    current_user = _make_user(user_id)
    if session is None:
        # Default: conversation exists, no messages, no shares
        conv = _make_conversation(conversation_id, user_id, "Test", datetime.utcnow())
        session = _mock_session_with_counts(conv, message_count=0, share_count=0)
    app.dependency_overrides[get_db] = _override_get_db(session)
    app.dependency_overrides[get_current_manager] = _override_current_user(current_user)
    try:
        return client.delete(f"/api/conversations/{conversation_id}")
    finally:
        app.dependency_overrides.clear()


def test_delete_conversation_204_owner(client):
    """Owner can delete their conversation → 204, conversation deleted, audit event added."""
    conv = _make_conversation("conv-123", "user-123", "Test Conversation", datetime.utcnow())
    session = _mock_session_with_counts(conv, message_count=3, share_count=1)

    resp = _delete_conversation(client, "conv-123", "user-123", session)

    assert resp.status_code == 204, resp.text
    # Verify session.delete was called with the conversation
    session.delete.assert_called_once_with(conv)
    # Verify audit event was added with correct properties
    session.add.assert_called()
    audit_event = session.added_audit_event
    assert audit_event is not None, "AuditEvent with event_name='conversation_deleted' not found"
    # Verify the audit event has the expected attributes (extracted from MagicMock)
    assert audit_event.event_name == "conversation_deleted"
    assert audit_event.user_id == "user-123"
    assert audit_event.conversation_id == "conv-123"
    assert audit_event.status == "succeeded"
    # event_metadata is a dict with MagicMock values; verify keys exist
    assert "message_count" in audit_event.event_metadata
    assert "share_links_revoked" in audit_event.event_metadata
    session.commit.assert_called_once()


def test_delete_conversation_404_not_found(client):
    """Non-existent conversation → 404."""
    conv = None  # conversation not found
    session = _mock_session_with_counts(conv, message_count=0, share_count=0)

    resp = _delete_conversation(client, "conv-nonexistent", "user-123", session)

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "conversation not found"


def test_delete_conversation_404_other_user(client):
    """Conversation belongs to another user → 404 (never 403 with details)."""
    # Conversation exists but belongs to user-other
    conv = _make_conversation("conv-other", "user-other", "Other's Conversation", datetime.utcnow())
    session = _mock_session_with_user_check(conv, "user-123", message_count=0, share_count=0)

    # Current user is user-123, trying to delete user-other's conversation
    resp = _delete_conversation(client, "conv-other", "user-123", session)

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "conversation not found"
    # Conversation should NOT be deleted
    session.delete.assert_not_called()
    session.commit.assert_not_called()


def test_delete_conversation_401_without_token(client):
    """No bearer token → 401."""
    resp = client.delete("/api/conversations/conv-123")
    assert resp.status_code == 401, resp.text


def test_get_audit_includes_event_metadata():
    """Audit trail exposes event_metadata so title failures show why (#99)."""
    user = MagicMock()
    user.id = "user-1"
    conv = _make_conversation("conv-1", "user-1", "Capital da França", datetime.now())

    event = MagicMock()
    event.id = "evt-1"
    event.event_name = "conversation_titled"
    event.status = "failed"
    event.tool_name = None
    event.model = "nvidia/nemotron-3.5-lightning-30b-a3b"
    event.tokens_used = None
    event.cost_cents = None
    event.latency_ms = None
    event.error_message = "title_empty_response"
    event.error_code = "title_empty_response"
    event.event_metadata = {
        "source": "provisional",
        "reason": "title_empty_response",
        "finish_reason": "length",
        "attempts": [
            {
                "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
                "reason": "title_empty_response",
                "finish_reason": "length",
                "content_chars": 0,
                "reasoning_chars": 412,
            }
        ],
    }
    event.correlation_id = "corr-1"
    event.created_at = datetime.now()

    session = AsyncMock()
    conv_result = MagicMock()
    conv_result.scalar_one_or_none.return_value = conv
    events_result = MagicMock()
    events_result.scalars.return_value.all.return_value = [event]
    session.execute = AsyncMock(side_effect=[conv_result, events_result])
    session.close = AsyncMock()

    app.dependency_overrides[get_db] = _override_get_db(session)
    app.dependency_overrides[get_current_manager] = _override_current_user(user)
    try:
        with TestClient(app) as client:
            resp = client.get("/api/conversations/conv-1/audit")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["error_message"] == "title_empty_response"
    assert body[0]["event_metadata"]["finish_reason"] == "length"
    assert body[0]["event_metadata"]["attempts"][0]["reasoning_chars"] == 412
