"""Unit tests for cancel + edit-and-regenerate (issue #65).

Mocked-session route tests mirroring tests/unit/test_chat.py:
- POST /cancel signals the active generation (and reports a miss)
- a user-cancelled stream persists the partial reply as interrupted,
  audits generation_cancelled, settles, and completes exactly once
- POST /edit-last replaces the last user text, supersedes the old
  reply, and audits message_edited with the previous text hash
- regenerate streams a new reply without saving a duplicate user
  message
- a second send during an active generation is a 409
"""

import asyncio
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

import app.api.routes.chat as chat_mod
from app.main import app

FAKE_USER_ID = "user-123"
FAKE_CONV_ID = "conv-abc"


def _fake_user():
    return SimpleNamespace(id=FAKE_USER_ID, email="alice@example.com", is_active=True)


def _message_stub(role, content, order_number, message_id):
    return SimpleNamespace(
        id=message_id,
        role=role,
        order_number=order_number,
        interrupted=False,
        superseded=False,
        chunks=[],
        parts=[SimpleNamespace(type="text", content=content, content_json=None)],
    )


def _mock_session(conversation=None, history=None, last_user=None, later=None):
    session = AsyncMock()
    conv_result = MagicMock()
    conv_result.scalar_one_or_none.return_value = conversation
    conv_result.scalar_one.return_value = 3
    conv_result.scalars.return_value.all.return_value = history or []

    message_result = MagicMock()
    message_result.scalar_one_or_none.return_value = last_user
    message_result.scalar_one.return_value = 3
    message_result.scalars.return_value.all.return_value = later or []

    credit_account = SimpleNamespace(
        id="credit-account-1",
        user_id=FAKE_USER_ID,
        balance_cents=0,
        cap_cents=10000,
    )
    credit_result = MagicMock()
    credit_result.scalar_one_or_none.return_value = credit_account
    none_result = MagicMock()
    none_result.scalar_one_or_none.return_value = None
    none_result.scalars.return_value.all.return_value = []

    async def _execute(statement, *args, **kwargs):
        descriptions = getattr(statement, "column_descriptions", [])
        entity = descriptions[0].get("entity") if descriptions else None
        entity_name = getattr(entity, "__name__", None)
        if entity_name == "CreditAccount":
            return credit_result
        if entity_name in {
            "CreditLedgerEntry",
            "AuditEvent",
            "Document",
            "MessagePart",
            "CompactionSnapshot",
        }:
            return none_result
        if entity_name == "Message":
            # _load_messages selects Message rows for history; the
            # edit/regenerate lookups also select Message. Distinguish
            # by the statement: the last-user lookup carries a LIMIT,
            # the supersede sweep filters on order_number >, and the
            # history load is the remaining Message select.
            if getattr(statement, "_limit_clause", None) is not None:
                return message_result
            if "order_number >" in str(statement):
                later_result = MagicMock()
                later_result.scalars.return_value.all.return_value = later or []
                return later_result
            return conv_result
        return conv_result

    session.execute = AsyncMock(side_effect=_execute)
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
    session.close = AsyncMock()
    session.rollback = AsyncMock()
    return session


def _overrides(session):
    async def _get_db():
        yield session

    async def _get_user():
        return _fake_user()

    app.dependency_overrides[chat_mod.get_db] = _get_db
    app.dependency_overrides[chat_mod.get_current_manager] = _get_user


def _added(session, event_name=None, role=None):
    out = []
    for call in session.add.call_args_list:
        obj = call[0][0]
        if event_name and getattr(obj, "event_name", None) != event_name:
            continue
        if role and getattr(obj, "role", None) != role:
            continue
        out.append(obj)
    return out


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    chat_mod._ACTIVE_GENERATIONS.clear()


def test_cancel_endpoint_reports_miss_and_hit(client):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation)
    _overrides(session)

    resp = client.post(f"/api/chat/{FAKE_CONV_ID}/cancel", json={})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"cancelled": False}

    event = chat_mod._register_generation(FAKE_CONV_ID)
    resp = client.post(f"/api/chat/{FAKE_CONV_ID}/cancel", json={})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"cancelled": True}
    assert event.is_set()
    chat_mod._unregister_generation(FAKE_CONV_ID, event)


@pytest.mark.asyncio
async def test_user_cancel_persists_partial_interrupted_and_audits():
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    conversation.title = "t"
    conversation.title_source = "manual"
    session = _mock_session(conversation=conversation, history=[])
    _overrides(session)

    async def _hanging_stream(state, client=None, **kwargs):
        yield ("parcial ", "parcial ", None)
        await asyncio.sleep(30)
        yield ("nunca", "parcial nunca", None)  # pragma: no cover

    import app.api.routes.chat as cm

    original = cm.llm_stream
    cm.llm_stream = _hanging_stream
    sent_bodies = []
    request_sent = False
    cancel_sent = asyncio.Event()

    async def _receive():
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {
                "type": "http.request",
                "body": json.dumps({"content": "hello"}).encode(),
                "more_body": False,
            }
        await asyncio.sleep(30)
        return {"type": "http.disconnect"}  # pragma: no cover

    async def _send(message):
        if message["type"] == "http.response.body":
            body = message.get("body", b"")
            sent_bodies.append(body)
            if b"event: token" in body and not cancel_sent.is_set():
                cancel_sent.set()
                assert cm._request_generation_cancel(FAKE_CONV_ID)

    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": f"/api/chat/{FAKE_CONV_ID}/message",
        "raw_path": f"/api/chat/{FAKE_CONV_ID}/message".encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"testserver"),
            (b"content-type", b"application/json"),
        ],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }
    try:
        await asyncio.wait_for(app(scope, _receive, _send), timeout=10)
    finally:
        cm.llm_stream = original
        app.dependency_overrides.clear()
        chat_mod._ACTIVE_GENERATIONS.clear()

    body = b"".join(sent_bodies)
    assert b"parcial" in body
    assert b"event: done" in body
    assert b"event: error" not in body

    cancelled_events = _added(session, event_name="generation_cancelled")
    assert len(cancelled_events) == 1
    assert cancelled_events[0].event_metadata["tokens_estimated"] is True
    assert cancelled_events[0].tokens_used >= 1
    assert cancelled_events[0].event_metadata["message_id"]

    completions = _added(session, event_name="message_completed")
    assert len(completions) == 1
    assert completions[0].status == "succeeded"
    assert completions[0].event_metadata.get("cancelled") is True

    assistant = _added(session, role="assistant")
    assert len(assistant) == 1
    assert assistant[0].interrupted is True
    assert assistant[0].parts[0].content == "parcial "

    assert _added(session, event_name="credit_settled")


def test_edit_last_replaces_text_supersedes_reply_and_audits(client):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    last_user = _message_stub("user", "pergunta original", 1, "msg-user-1")
    old_reply = _message_stub("assistant", "resposta antiga", 2, "msg-asst-1")
    session = _mock_session(
        conversation=conversation, last_user=last_user, later=[old_reply]
    )
    _overrides(session)

    resp = client.post(
        f"/api/chat/{FAKE_CONV_ID}/edit-last",
        json={"content": "pergunta editada"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"edited": True, "message_id": "msg-user-1"}
    assert last_user.parts[0].content == "pergunta editada"
    assert old_reply.superseded is True

    edited = _added(session, event_name="message_edited")
    assert len(edited) == 1
    expected_hash = hashlib.sha256("pergunta original".encode()).hexdigest()
    assert edited[0].event_metadata["previous_text_hash"] == expected_hash
    assert edited[0].event_metadata["message_id"] == "msg-user-1"


def test_edit_last_same_text_is_noop_and_active_generation_blocks(client):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    last_user = _message_stub("user", "mesma pergunta", 1, "msg-user-1")
    session = _mock_session(conversation=conversation, last_user=last_user)
    _overrides(session)

    resp = client.post(
        f"/api/chat/{FAKE_CONV_ID}/edit-last",
        json={"content": "mesma pergunta"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["edited"] is False
    assert _added(session, event_name="message_edited") == []

    event = chat_mod._register_generation(FAKE_CONV_ID)
    resp = client.post(
        f"/api/chat/{FAKE_CONV_ID}/edit-last",
        json={"content": "outra pergunta"},
    )
    assert resp.status_code == 409, resp.text
    chat_mod._unregister_generation(FAKE_CONV_ID, event)


def test_regenerate_streams_without_duplicate_user_message(client, monkeypatch):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    conversation.title = "t"
    conversation.title_source = "manual"
    last_user = _message_stub("user", "pergunta editada", 1, "msg-user-1")
    session = _mock_session(
        conversation=conversation, history=[last_user], last_user=last_user
    )
    _overrides(session)

    async def _fake_stream(state, client=None, **kwargs):
        yield ("nova ", "nova ", None)
        yield ("resposta", "nova resposta", None)

    monkeypatch.setattr(chat_mod, "llm_stream", _fake_stream)
    resp = client.post(
        f"/api/chat/{FAKE_CONV_ID}/message",
        json={"content": "pergunta editada", "regenerate": True},
    )
    assert resp.status_code == 200, resp.text
    assert 'event: token\ndata: "nova "' in resp.text
    assert "event: done" in resp.text

    user_messages = _added(session, role="user")
    assert user_messages == []
    assistant = _added(session, role="assistant")
    assert len(assistant) == 1
    assert assistant[0].parts[0].content == "nova resposta"
    assert assistant[0].interrupted is False

    sent = _added(session, event_name="message_sent")
    assert sent and sent[0].event_metadata.get("regenerated") is True


def test_second_send_during_active_generation_is_409(client):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation)
    _overrides(session)
    event = chat_mod._register_generation(FAKE_CONV_ID)
    resp = client.post(
        f"/api/chat/{FAKE_CONV_ID}/message", json={"content": "oi"}
    )
    assert resp.status_code == 409, resp.text
    chat_mod._unregister_generation(FAKE_CONV_ID, event)
