"""Route-level tests for app.api.routes.chat (M2-04 streaming chat).

Uses FastAPI TestClient with dependency overrides for the database session and
the current user, so no live PostgreSQL or NVIDIA NIM is required. ``llm_stream``
is monkeypatched to return controlled deltas, proving real-time SSE streaming.

Covers: 200 + SSE ``token``/``done``, 403 ownership, 404 not found, ``id=new``
conversation creation, GET ``/stream`` history replay, and audit-event
persistence. Mirrors the mocked-session pattern established in
``tests/test_auth.py``.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

import app.api.routes.chat as chat_mod
from app.main import app

FAKE_USER_ID = "user-123"
FAKE_CONV_ID = "conv-abc"


class _FakeUser(SimpleNamespace):
    pass


def _fake_user():
    return _FakeUser(id=FAKE_USER_ID, email="alice@example.com", is_active=True)


def _mock_session(conversation=None, messages=None, scalar_one_value=1):
    """Build an AsyncMock session supporting the chat-route operations.

    Every ``db.execute(...)`` returns the same result mock, configured so that
    ``scalar_one_or_none()`` yields the conversation, ``scalar_one()`` yields
    the next order number, and ``scalars().all()`` yields the message history.
    """
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = conversation
    result.scalar_one.return_value = scalar_one_value

    # Convert dict messages to stub objects with .role / .parts (what
    # _load_messages reads) so tests can pass plain dicts.
    stub_messages = []
    for m in (messages or []):
        if isinstance(m, dict):
            stub = MagicMock()
            stub.role = m["role"]
            part = MagicMock()
            part.type = "text"
            part.content = m.get("content", "")
            stub.parts = [part]
            stub_messages.append(stub)
        else:
            stub_messages.append(m)
    result.scalars.return_value.all.return_value = stub_messages

    # Credit reserve/settle now runs on the chat path. Return a real-shaped
    # account for CreditAccount queries and no prior ledger entry for
    # idempotency lookups, instead of leaking the conversation mock into
    # balance arithmetic.
    credit_account = SimpleNamespace(
        id="credit-account-1",
        user_id=FAKE_USER_ID,
        balance_cents=0,
        cap_cents=10000,
    )
    credit_account_result = MagicMock()
    credit_account_result.scalar_one_or_none.return_value = credit_account
    ledger_entry_result = MagicMock()
    ledger_entry_result.scalar_one_or_none.return_value = None

    async def _execute(statement, *args, **kwargs):
        descriptions = getattr(statement, "column_descriptions", [])
        entity = descriptions[0].get("entity") if descriptions else None
        entity_name = getattr(entity, "__name__", None)
        if entity_name == "CreditAccount":
            return credit_account_result
        if entity_name == "CreditLedgerEntry":
            return ledger_entry_result
        return result

    session.execute = AsyncMock(side_effect=_execute)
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


def _fake_llm_stream(deltas):
    """Async generator yielding ``(delta, accumulated, tool_calls)`` triples."""

    async def _gen(state, client=None, **kwargs):
        accumulated = ""
        for delta in deltas:
            accumulated += delta
            yield delta, accumulated, None

    return _gen


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _post(client, conversation_id, content, session, user=None):
    app.dependency_overrides[chat_mod.get_db] = _override_get_db(session)
    app.dependency_overrides[
        chat_mod.get_current_manager
    ] = _override_current_user(user or _fake_user())
    try:
        return client.post(
            f"/api/chat/{conversation_id}/message", json={"content": content}
        )
    finally:
        app.dependency_overrides.clear()


def _get_stream(client, conversation_id, session, user=None):
    app.dependency_overrides[chat_mod.get_db] = _override_get_db(session)
    app.dependency_overrides[
        chat_mod.get_current_manager
    ] = _override_current_user(user or _fake_user())
    try:
        return client.get(f"/api/chat/{conversation_id}/stream")
    finally:
        app.dependency_overrides.clear()


def test_send_message_200_streams_token_done(client, monkeypatch):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation, messages=[])
    monkeypatch.setattr(
        chat_mod, "llm_stream", _fake_llm_stream(["Bonjour ", "le monde!"])
    )
    resp = _post(client, FAKE_CONV_ID, "hello", session)
    assert resp.status_code == 200, resp.text
    body = resp.text
    assert "event: token\ndata: Bonjour " in body
    assert "event: token\ndata: le monde!" in body
    assert "event: done\ndata:" in body
    assert "event: error" not in body
    # Persistence: user msg, assistant msg, message_sent + message_completed
    # audits were added and committed.
    added = [a[0][0] for a in session.add.call_args_list]
    assert any(
        getattr(a, "event_name", None) == "message_completed"
        and getattr(a, "status", None) == "succeeded"
        for a in added
    ), added
    assistant_messages = [
        a for a in added if getattr(a, "role", None) == "assistant"
    ]
    assert len(assistant_messages) == 1
    assert assistant_messages[0].parts[0].content == "Bonjour le monde!"
    assert session.commit.await_count >= 1


def test_send_message_persists_usage_in_completion_audit(client, monkeypatch):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation, messages=[])

    async def _stream_with_usage(state, **kwargs):
        state["tokens_used"] = 42
        yield ("A capital ", "A capital ", None)
        yield ("is Brasilia.", "A capital is Brasilia.", None)

    monkeypatch.setattr(chat_mod, "llm_stream", _stream_with_usage)

    resp = _post(client, FAKE_CONV_ID, "What is Brazil's capital?", session)

    assert resp.status_code == 200, resp.text
    assert "event: token\ndata: A capital " in resp.text
    assert "event: token\ndata: is Brasilia." in resp.text
    assert "event: done" in resp.text
    assert "event: error" not in resp.text

    added = [a[0][0] for a in session.add.call_args_list]
    assistant_messages = [a for a in added if getattr(a, "role", None) == "assistant"]
    completion_events = [a for a in added if getattr(a, "event_name", None) == "message_completed"]
    assert len(assistant_messages) == 1
    assert assistant_messages[0].parts[0].content == "A capital is Brasilia."
    assert len(completion_events) == 1
    assert completion_events[0].tokens_used == 42
    assert completion_events[0].status == "succeeded"


def test_send_message_403_ownership(client):
    # Conversation owned by a different user.
    conversation = MagicMock(id=FAKE_CONV_ID, user_id="other-user")
    session = _mock_session(conversation=conversation)
    resp = _post(client, FAKE_CONV_ID, "hello", session)
    assert resp.status_code == 403, resp.text


def test_send_message_404_not_found(client):
    session = _mock_session(conversation=None)  # unknown conversation
    resp = _post(client, "does-not-exist", "hello", session)
    assert resp.status_code == 404, resp.text


def test_send_message_id_new_creates_conversation(client, monkeypatch):
    session = _mock_session(conversation=None, messages=[])
    monkeypatch.setattr(
        chat_mod, "llm_stream", _fake_llm_stream(["hi"])
    )
    resp = _post(client, "new", "hello", session)
    assert resp.status_code == 200, resp.text
    # A fresh Conversation was added and flushed (id=new path).
    added_types = [type(a[0][0]).__name__ for a in session.add.call_args_list]
    assert "Conversation" in added_types, added_types
    assert "event: done" in resp.text


def test_get_stream_history_replay(client):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    history = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "Bonjour le monde!"},
    ]
    session = _mock_session(conversation=conversation, messages=history)
    resp = _get_stream(client, FAKE_CONV_ID, session)
    assert resp.status_code == 200, resp.text
    body = resp.text
    assert "event: message\ndata:" in body
    assert "hello" in body
    assert "Bonjour le monde!" in body
    assert "event: done" in body


def test_send_message_stream_error(client, monkeypatch):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation, messages=[])

    async def _failing_stream(state, client=None, **kwargs):
        yield ("partial ", "partial ", None)
        raise RuntimeError("NIM blew up")

    monkeypatch.setattr(chat_mod, "llm_stream", _failing_stream)
    resp = _post(client, FAKE_CONV_ID, "hello", session)
    assert resp.status_code == 200, resp.text
    body = resp.text
    assert "event: token\ndata: partial " in body
    assert "event: error" in body
    # message_completed audited with status failed.
    added = [a[0][0] for a in session.add.call_args_list]
    assert any(
        getattr(a, "event_name", None) == "message_completed"
        and getattr(a, "status", None) == "failed"
        for a in added
    ), added


# ---------------------------------------------------------------------------
# Auto-title trigger (issue #99)
# ---------------------------------------------------------------------------

def test_first_exchange_on_precreated_conversation_schedules_title(client, monkeypatch):
    """UI flow: conversation pre-created via POST /conversations (title None),
    then first message posted to /{id}/message must set the provisional title
    and schedule LLM title generation after the reply (issue #99)."""
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    conversation.title = None
    conversation.title_source = "provisional"
    session = _mock_session(conversation=conversation, messages=[])
    monkeypatch.setattr(
        chat_mod, "llm_stream", _fake_llm_stream(["Resposta completa."])
    )
    scheduled = []
    monkeypatch.setattr(
        chat_mod,
        "schedule_title_after_first_reply",
        lambda **kwargs: scheduled.append(kwargs),
    )
    resp = _post(client, FAKE_CONV_ID, "Explique fotossíntese", session)
    assert resp.status_code == 200, resp.text
    assert "event: done" in resp.text
    # Provisional title applied immediately on the first message.
    assert conversation.title == "Explique fotossíntese"
    assert conversation.title_source == "provisional"
    # LLM title generation scheduled exactly once for this conversation.
    assert len(scheduled) == 1
    assert scheduled[0]["conversation_id"] == FAKE_CONV_ID
    assert scheduled[0]["user_message"] == "Explique fotossíntese"
    assert scheduled[0]["assistant_message"] == "Resposta completa."


def test_second_exchange_does_not_schedule_title(client, monkeypatch):
    """Later turns must not re-trigger title generation (issue #99)."""
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    conversation.title = "Fotossíntese explicada"
    conversation.title_source = "generated"
    history = [
        {"role": "user", "content": "Explique fotossíntese"},
        {"role": "assistant", "content": "Resposta completa."},
        {"role": "user", "content": "E a respiração celular?"},
    ]
    session = _mock_session(conversation=conversation, messages=history)
    monkeypatch.setattr(
        chat_mod, "llm_stream", _fake_llm_stream(["Outra resposta."])
    )
    scheduled = []
    monkeypatch.setattr(
        chat_mod,
        "schedule_title_after_first_reply",
        lambda **kwargs: scheduled.append(kwargs),
    )
    resp = _post(client, FAKE_CONV_ID, "E a respiração celular?", session)
    assert resp.status_code == 200, resp.text
    assert scheduled == []
    # Existing generated title untouched.
    assert conversation.title == "Fotossíntese explicada"
