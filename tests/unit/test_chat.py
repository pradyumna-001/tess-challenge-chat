"""Route-level tests for app.api.routes.chat (M2-04 streaming chat).

Uses FastAPI TestClient with dependency overrides for the database session and
the current user, so no live PostgreSQL or NVIDIA NIM is required. ``llm_stream``
is monkeypatched to return controlled deltas, proving real-time SSE streaming.

Covers: 200 + SSE ``token``/``done``, 403 ownership, 404 not found, ``id=new``
conversation creation, GET ``/stream`` history replay, and audit-event
persistence. Mirrors the mocked-session pattern established in
``tests/test_auth.py``.
"""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import fitz
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

import app.api.routes.chat as chat_mod
from app.graph.nodes import ProviderTimeoutError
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
    # The background finalize (issue #10) checks for an existing
    # message_completed by turn_key; no prior completion exists here.
    audit_event_result = MagicMock()
    audit_event_result.scalar_one_or_none.return_value = None

    async def _execute(statement, *args, **kwargs):
        descriptions = getattr(statement, "column_descriptions", [])
        entity = descriptions[0].get("entity") if descriptions else None
        entity_name = getattr(entity, "__name__", None)
        if entity_name == "CreditAccount":
            return credit_account_result
        if entity_name == "CreditLedgerEntry":
            return ledger_entry_result
        if entity_name == "AuditEvent":
            return audit_event_result
        if entity_name == "CompactionSnapshot":
            return audit_event_result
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
    assert "event: token\ndata: \"Bonjour \"" in body
    assert "event: token\ndata: \"le monde!\"" in body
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
    assert "event: token\ndata: \"A capital \"" in resp.text
    assert "event: token\ndata: \"is Brasilia.\"" in resp.text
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
    assert "event: token\ndata: \"partial \"" in body
    assert "event: error" in body
    # message_completed audited with status failed.
    added = [a[0][0] for a in session.add.call_args_list]
    assert any(
        getattr(a, "event_name", None) == "message_completed"
        and getattr(a, "status", None) == "failed"
        for a in added
    ), added


# ---------------------------------------------------------------------------
# Stream hang hardening (issue #10): SSE heartbeats, timeout completion,
# and the exactly-one message_completed guarantee on disconnect.
# ---------------------------------------------------------------------------


def _completion_events(session):
    added = [a[0][0] for a in session.add.call_args_list]
    return [
        a for a in added if getattr(a, "event_name", None) == "message_completed"
    ]


def test_heartbeat_emitted_during_slow_stream(client, monkeypatch):
    """A slow generation must write SSE keepalives, not idle-drop."""
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation, messages=[])
    monkeypatch.setattr(chat_mod, "_SSE_HEARTBEAT_SECONDS", 0.05)

    async def _slow_stream(state, client=None, **kwargs):
        await asyncio.sleep(0.22)
        yield ("devagar", "devagar", None)

    monkeypatch.setattr(chat_mod, "llm_stream", _slow_stream)
    resp = _post(client, FAKE_CONV_ID, "hello", session)

    assert resp.status_code == 200, resp.text
    assert ": keepalive" in resp.text
    assert "event: token\ndata: \"devagar\"" in resp.text
    assert "event: done" in resp.text
    completions = _completion_events(session)
    assert len(completions) == 1
    assert completions[0].status == "succeeded"


def test_provider_timeout_records_failed_completion_and_settles(
    client, monkeypatch
):
    """A bounded-attempt timeout ends the turn legibly, exactly once."""
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation, messages=[])

    async def _timing_out_stream(state, client=None, **kwargs):
        raise ProviderTimeoutError(
            "provider timed out after 120s waiting for the first token "
            "(model fallback-vision-model)"
        )
        yield  # pragma: no cover - unreachable

    monkeypatch.setattr(chat_mod, "llm_stream", _timing_out_stream)
    resp = _post(client, FAKE_CONV_ID, "hello", session)

    assert resp.status_code == 200, resp.text
    assert "event: error" in resp.text
    assert "timed out" in resp.text
    completions = _completion_events(session)
    assert len(completions) == 1
    assert completions[0].status == "failed"
    assert "timed out" in completions[0].error_message
    # The reserve was settled (released on stream error), not leaked.
    added = [a[0][0] for a in session.add.call_args_list]
    assert any(
        getattr(a, "event_name", None) == "credit_settled" for a in added
    ), added


@pytest.mark.asyncio
async def test_disconnect_records_failed_completion_in_background(monkeypatch):
    """Client disconnect mid-stream still ends the turn exactly once.

    Drives the ASGI app directly so the disconnect is deterministic:
    StreamingResponse polls ``receive`` for ``http.disconnect`` and
    cancels the body iterator when it arrives (TestClient stream
    close does not reliably deliver that cancellation).
    """
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation, messages=[])
    bg_session = _mock_session(conversation=conversation, messages=[])

    @asynccontextmanager
    async def _bg_scope():
        yield bg_session

    monkeypatch.setattr(chat_mod, "session_scope", _bg_scope)

    async def _hanging_stream(state, client=None, **kwargs):
        yield ("parcial", "parcial", None)
        await asyncio.sleep(30)
        yield ("nunca", "parcialnunca", None)  # pragma: no cover

    monkeypatch.setattr(chat_mod, "llm_stream", _hanging_stream)
    app.dependency_overrides[chat_mod.get_db] = _override_get_db(session)
    app.dependency_overrides[
        chat_mod.get_current_manager
    ] = _override_current_user(_fake_user())

    disconnected = asyncio.Event()
    request_sent = False
    sent_bodies = []

    async def _receive():
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {
                "type": "http.request",
                "body": json.dumps({"content": "hello"}).encode(),
                "more_body": False,
            }
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def _send(message):
        if message["type"] == "http.response.body":
            body = message.get("body", b"")
            sent_bodies.append(body)
            if b"event: token" in body:
                disconnected.set()

    path = f"/api/chat/{FAKE_CONV_ID}/message"
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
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
        # The background finalize records the completion on its own
        # session; poll briefly for it.
        completions = []
        for _ in range(100):
            completions = _completion_events(bg_session)
            if completions:
                break
            await asyncio.sleep(0.05)
    finally:
        app.dependency_overrides.clear()

    assert any(b"parcial" in body for body in sent_bodies)
    assert len(completions) == 1
    assert completions[0].status == "failed"
    assert completions[0].error_message == "client disconnected"
    # Settlement also happened in the background finalize.
    bg_added = [a[0][0] for a in bg_session.add.call_args_list]
    assert any(
        getattr(a, "event_name", None) == "credit_settled" for a in bg_added
    ), bg_added
    # The inline path recorded no completion of its own.
    assert _completion_events(session) == []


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


# ---------------------------------------------------------------------------
# Vision turns (issue #9)
# ---------------------------------------------------------------------------

import base64 as _base64

from app.core.config import settings as _settings

_PNG_DATA_URL = "data:image/png;base64," + _base64.b64encode(
    b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
).decode()


def _stub_message(role, text, image_url=None):
    stub = MagicMock()
    stub.role = role
    text_part = MagicMock()
    text_part.type = "text"
    text_part.content = text
    parts = [text_part]
    if image_url:
        image_part = MagicMock()
        image_part.type = "image"
        image_part.content = image_url
        parts.append(image_part)
    stub.parts = parts
    return stub


def _capturing_llm_stream(captured, deltas=("É uma imagem de teste.",), tokens=123):
    async def _gen(state, client=None, **kwargs):
        captured["state"] = state
        captured["kwargs"] = kwargs
        state["tokens_used"] = tokens
        accumulated = ""
        for delta in deltas:
            accumulated += delta
            yield delta, accumulated, None

    return _gen


def _post_image(client, conversation_id, payload, session, user=None):
    app.dependency_overrides[chat_mod.get_db] = _override_get_db(session)
    app.dependency_overrides[
        chat_mod.get_current_manager
    ] = _override_current_user(user or _fake_user())
    try:
        return client.post(f"/api/chat/{conversation_id}/message", json=payload)
    finally:
        app.dependency_overrides.clear()


def test_image_turn_uses_vision_model_and_audits_image_analyzed(client, monkeypatch):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    history = [_stub_message("user", "O que é isso?", image_url=_PNG_DATA_URL)]
    session = _mock_session(conversation=conversation, messages=history)
    captured: dict = {}
    monkeypatch.setattr(chat_mod, "llm_stream", _capturing_llm_stream(captured))

    resp = _post_image(
        client,
        FAKE_CONV_ID,
        {
            "content": "O que é isso?",
            "image": {"data_url": _PNG_DATA_URL, "filename": "foto.png"},
        },
        session,
    )
    assert resp.status_code == 200, resp.text
    assert "event: token" in resp.text

    # Vision wiring: VLM, no tools, injection-defense prompt.
    assert captured["kwargs"]["model"] == _settings.NVIDIA_VISION_MODEL
    assert captured["kwargs"]["tools"] is None
    assert "dado não confiável" in captured["kwargs"]["system_prompt"]

    # The model receives the image as an image_url content block.
    user_contents = [
        m["content"]
        for m in captured["state"]["messages"]
        if m["role"] == "user"
    ]
    blocks = user_contents[-1]
    assert isinstance(blocks, list)
    assert {"type": "text", "text": "O que é isso?"} in blocks
    assert {
        "type": "image_url",
        "image_url": {"url": _PNG_DATA_URL},
    } in blocks

    added = [a[0][0] for a in session.add.call_args_list]
    analyzed = [
        a for a in added if getattr(a, "event_name", None) == "image_analyzed"
    ]
    assert len(analyzed) == 1
    assert analyzed[0].status == "succeeded"
    assert analyzed[0].tokens_used == 123
    assert analyzed[0].cost_cents == 1
    assert analyzed[0].model == _settings.NVIDIA_VISION_MODEL
    assert analyzed[0].event_metadata["content_type"] == "image/png"

    # The persisted user message carries text + image parts.
    user_messages = [a for a in added if getattr(a, "role", None) == "user"]
    assert len(user_messages) == 1
    assert [p.type for p in user_messages[0].parts] == ["text", "image"]
    assert user_messages[0].parts[1].content == _PNG_DATA_URL
    assert user_messages[0].parts[1].content_json["filename"] == "foto.png"


def test_image_only_message_uses_default_prompt(client, monkeypatch):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    history = [
        _stub_message(
            "user", chat_mod.DEFAULT_IMAGE_PROMPT, image_url=_PNG_DATA_URL
        )
    ]
    session = _mock_session(conversation=conversation, messages=history)
    captured: dict = {}
    monkeypatch.setattr(chat_mod, "llm_stream", _capturing_llm_stream(captured))

    resp = _post_image(
        client,
        FAKE_CONV_ID,
        {"content": "", "image": {"data_url": _PNG_DATA_URL}},
        session,
    )
    assert resp.status_code == 200, resp.text
    added = [a[0][0] for a in session.add.call_args_list]
    user_messages = [a for a in added if getattr(a, "role", None) == "user"]
    assert user_messages[0].parts[0].content == chat_mod.DEFAULT_IMAGE_PROMPT


def test_invalid_image_fails_legibly_and_audits(client, monkeypatch):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation, messages=[])
    captured: dict = {}
    monkeypatch.setattr(chat_mod, "llm_stream", _capturing_llm_stream(captured))

    fake_png = "data:image/png;base64," + _base64.b64encode(b"hello").decode()
    resp = _post_image(
        client,
        FAKE_CONV_ID,
        {"content": "olha", "image": {"data_url": fake_png}},
        session,
    )
    assert resp.status_code == 400, resp.text
    assert "não é uma imagem válida" in resp.json()["detail"]
    assert captured == {}  # the model was never called

    added = [a[0][0] for a in session.add.call_args_list]
    analyzed = [
        a for a in added if getattr(a, "event_name", None) == "image_analyzed"
    ]
    assert len(analyzed) == 1
    assert analyzed[0].status == "failed"


def test_history_replay_includes_image(client):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    history = [
        _stub_message("user", "olha isso", image_url=_PNG_DATA_URL),
        _stub_message("assistant", "Vejo uma imagem de teste."),
    ]
    session = _mock_session(conversation=conversation, messages=history)
    resp = _get_stream(client, FAKE_CONV_ID, session)
    assert resp.status_code == 200, resp.text
    assert '"image": "data:image/png;base64,' in resp.text
    assert "olha isso" in resp.text


# --- PDF in chat (issue #10) -------------------------------------------------


def _pdf_data_url(pages):
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text)
    payload = doc.tobytes()
    doc.close()
    return "data:application/pdf;base64," + _base64.b64encode(payload).decode()


def _post_document(client, conversation_id, payload, session, user=None):
    app.dependency_overrides[chat_mod.get_db] = _override_get_db(session)
    app.dependency_overrides[
        chat_mod.get_current_manager
    ] = _override_current_user(user or _fake_user())
    try:
        return client.post(f"/api/chat/{conversation_id}/message", json=payload)
    finally:
        app.dependency_overrides.clear()


def test_pdf_turn_ingests_cites_page_and_audits(client, monkeypatch):
    from app.services.documents import rank_chunks

    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation, messages=[])
    captured = {}
    monkeypatch.setattr(
        chat_mod,
        "llm_stream",
        _capturing_llm_stream(
            captured, deltas=("O código é TRILHA-310 (p. 3).",), tokens=321
        ),
    )

    async def _fake_load_context(db, conv_id, question, *, current_document_id=None):
        ranked = rank_chunks(
            [
                ("contrato.pdf", 1, "Introdução geral do documento."),
                (
                    "contrato.pdf",
                    3,
                    "O código de verificação é TRILHA-310 e o prazo final é 42 dias.",
                ),
            ],
            question,
        )
        return ranked, [], True

    monkeypatch.setattr(chat_mod, "_load_document_context", _fake_load_context)

    resp = _post_document(
        client,
        FAKE_CONV_ID,
        {
            "content": "Qual é o código de verificação?",
            "document": {
                "data_url": _pdf_data_url(
                    [
                        "Pagina um sobre introducao geral do documento.",
                        "Pagina dois sobre prazos secundarios e anexos.",
                        "Pagina tres: o codigo de verificacao e TRILHA-310 e o prazo final e 42 dias.",
                    ]
                ),
                "filename": "contrato.pdf",
            },
        },
        session,
    )

    assert resp.status_code == 200, resp.text
    assert "Fontes do documento:" in resp.text
    assert "contrato.pdf, p. 3" in resp.text
    assert "TRILHA-310" in resp.text

    assert captured["kwargs"]["tools"] is None
    assert captured["kwargs"]["system_prompt"] == chat_mod.DOCUMENT_SYSTEM_PROMPT
    state_messages = captured["state"]["messages"]
    context_messages = [
        m for m in state_messages if "Contexto documental" in str(m.get("content"))
    ]
    assert context_messages
    assert "[contrato.pdf, p. 3]" in context_messages[0]["content"]

    added = [a[0][0] for a in session.add.call_args_list]
    documents = [a for a in added if a.__class__.__name__ == "Document"]
    chunks = [a for a in added if a.__class__.__name__ == "DocumentChunk"]
    assert len(documents) == 1
    assert documents[0].filename == "contrato.pdf"
    assert documents[0].page_count == 3
    assert {c.page_number for c in chunks} == {1, 2, 3}
    ingested_events = [
        a for a in added if getattr(a, "event_name", None) == "document_ingested"
    ]
    assert len(ingested_events) == 1
    assert ingested_events[0].status == "succeeded"
    assert ingested_events[0].event_metadata["page_count"] == 3

    user_messages = [a for a in added if getattr(a, "role", None) == "user"]
    assert [p.type for p in user_messages[0].parts] == ["text", "document"]


def test_scanned_pdf_turn_uses_vision_model_and_page_image(client, monkeypatch):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation, messages=[])
    captured = {}
    monkeypatch.setattr(
        chat_mod,
        "llm_stream",
        _capturing_llm_stream(captured, deltas=("Vejo um círculo azul.",), tokens=222),
    )

    async def _fake_load_context(db, conv_id, question, *, current_document_id=None):
        return (
            [],
            [
                {
                    "filename": "scan.pdf",
                    "page_number": 1,
                    "data_url": _PNG_DATA_URL,
                }
            ],
            True,
        )

    monkeypatch.setattr(chat_mod, "_load_document_context", _fake_load_context)

    doc = fitz.open()
    page = doc.new_page()
    page.draw_circle(fitz.Point(160, 160), 60, color=(0, 0, 1), fill=(0, 0, 1))
    payload = doc.tobytes()
    doc.close()
    data_url = "data:application/pdf;base64," + _base64.b64encode(payload).decode()

    resp = _post_document(
        client,
        FAKE_CONV_ID,
        {
            "content": "O que aparece na página escaneada?",
            "document": {"data_url": data_url, "filename": "scan.pdf"},
        },
        session,
    )

    assert resp.status_code == 200, resp.text
    assert "scan.pdf, p. 1 — imagem da página" in resp.text
    assert captured["kwargs"]["model"] == chat_mod.settings.NVIDIA_VISION_MODEL
    assert captured["kwargs"]["system_prompt"] == chat_mod.DOCUMENT_VISION_SYSTEM_PROMPT
    context_blocks = [
        m["content"]
        for m in captured["state"]["messages"]
        if isinstance(m.get("content"), list)
    ]
    assert any(
        {"type": "image_url", "image_url": {"url": _PNG_DATA_URL}} in blocks
        for blocks in context_blocks
    )


def test_invalid_pdf_fails_legibly_and_audits(client, monkeypatch):
    conversation = MagicMock(id=FAKE_CONV_ID, user_id=FAKE_USER_ID)
    session = _mock_session(conversation=conversation, messages=[])
    captured = {}
    monkeypatch.setattr(chat_mod, "llm_stream", _capturing_llm_stream(captured))

    bad_pdf = "data:application/pdf;base64," + _base64.b64encode(
        b"%PDF-1.4 garbage"
    ).decode()
    resp = _post_document(
        client,
        FAKE_CONV_ID,
        {
            "content": "Leia este PDF",
            "document": {"data_url": bad_pdf, "filename": "quebrado.pdf"},
        },
        session,
    )

    assert resp.status_code == 400, resp.text
    assert "PDF" in resp.json()["detail"]
    added = [a[0][0] for a in session.add.call_args_list]
    failed = [
        a
        for a in added
        if getattr(a, "event_name", None) == "document_ingested"
        and getattr(a, "status", None) == "failed"
    ]
    assert failed
    assert captured == {}


def test_load_document_context_ranks_chunks_and_visual_pages():
    import asyncio

    from app.db.models import Document as DocumentModel
    from app.db.models import MessagePart as MessagePartModel

    document = SimpleNamespace(
        id="doc-1",
        filename="contrato.pdf",
        chunks=[
            SimpleNamespace(page_number=1, text_content="Introdução geral."),
            SimpleNamespace(
                page_number=3,
                text_content="O código de verificação é TRILHA-310.",
            ),
        ],
    )
    part = SimpleNamespace(
        type="document",
        content="scan.pdf",
        content_json={
            "document_id": "doc-2",
            "filename": "scan.pdf",
            "visual_pages": [{"page_number": 1, "data_url": _PNG_DATA_URL}],
        },
    )

    session = AsyncMock()

    async def _execute(statement, *args, **kwargs):
        descriptions = getattr(statement, "column_descriptions", [])
        entity = descriptions[0].get("entity") if descriptions else None
        result = MagicMock()
        if entity is DocumentModel:
            result.scalars.return_value.all.return_value = [document]
        elif entity is MessagePartModel:
            result.scalars.return_value.all.return_value = [part]
        else:
            result.scalars.return_value.all.return_value = []
        return result

    session.execute = AsyncMock(side_effect=_execute)

    ranked, visual_pages, has_documents = asyncio.run(
        chat_mod._load_document_context(
            session, FAKE_CONV_ID, "Qual é o código de verificação?"
        )
    )

    assert has_documents is True
    assert ranked[0].page_number == 3
    assert visual_pages == [
        {"filename": "scan.pdf", "page_number": 1, "data_url": _PNG_DATA_URL}
    ]


# --- Web search citation/fallback (issue #6) ---------------------------------


def test_web_citation_footer_appends_missing_source_url():
    tool_results = [
        {
            "tool_name": "web_search",
            "error": None,
            "sources": [{"title": "Fonte", "url": "https://example.com/fonte"}],
        }
    ]

    footer = chat_mod._web_citation_footer(tool_results, "A resposta é 42.")
    assert "https://example.com/fonte" in footer
    assert "Fonte" in footer

    already_cited = chat_mod._web_citation_footer(
        tool_results, "Segundo https://example.com/fonte, é 42."
    )
    assert already_cited == ""


def test_web_failure_note_only_when_answer_hides_failure():
    tool_results = [
        {
            "tool_name": "web_search",
            "error": "tavily request timed out after 15s",
            "error_type": "tool_timeout",
        }
    ]

    note = chat_mod._web_failure_note(tool_results, "A resposta atual é 42.")
    assert "tempo limite" in note
    assert "não foi fundamentada em fontes atuais" in note

    acknowledged = chat_mod._web_failure_note(
        tool_results, "Não consegui buscar agora; sem fontes atuais, não afirmo."
    )
    assert acknowledged == ""


def test_web_scrape_citation_footer_and_failure_note():
    """Scrape sources feed the Fontes footer; scrape failure is legible (#7)."""
    success = [
        {
            "tool_name": "web_scrape",
            "error": None,
            "sources": [
                {"title": "Página", "url": "https://example.com/pagina"}
            ],
        }
    ]
    footer = chat_mod._web_citation_footer(success, "A página diz 42.")
    assert footer.startswith("\n\nFontes:")
    assert "Página (https://example.com/pagina)" in footer

    failed = [
        {
            "tool_name": "web_scrape",
            "error": "no content extracted for URL: Failed to fetch url",
            "error_type": "tool_no_results",
            "source_url": "https://dead.example/x",
        }
    ]
    note = chat_mod._web_failure_note(failed, "A resposta é 42.")
    assert "não foi possível extrair conteúdo da página" in note
    assert "não foi fundamentada no conteúdo da página" in note

    acknowledged = chat_mod._web_failure_note(
        failed, "Não consegui acessar a página agora, então não afirmo."
    )
    assert acknowledged == ""


def test_failed_scrape_is_never_cited_and_empty_body_gets_failure_sentence():
    """#7 live proof regressions: unread pages are not sources, and an
    empty model body becomes an explicit failure sentence, not a footer."""
    failed = [
        {
            "tool_name": "web_scrape",
            "error": "no content extracted for URL",
            "error_type": "tool_no_results",
            "source_url": "https://example.com/",
            "title": None,
        }
    ]

    assert chat_mod._web_citation_footer(failed, "") == ""
    note = chat_mod._web_failure_note(failed, "")
    assert note.startswith("Não consegui ler a página https://example.com/")
    assert "a extração não retornou conteúdo" in note
    assert "Fontes:" not in note

    mixed = failed + [
        {
            "tool_name": "web_search",
            "error": None,
            "sources": [{"title": "Fonte", "url": "https://example.com/fonte"}],
        }
    ]
    footer = chat_mod._web_citation_footer(mixed, "A resposta é 42.")
    assert "https://example.com/fonte" in footer
    assert "https://example.com/)" not in footer
