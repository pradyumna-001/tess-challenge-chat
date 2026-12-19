"""Integration tests for cancel + edit-and-regenerate (issue #65).

Real PostgreSQL (testcontainers): proves the persisted semantics the
mocked unit tests cannot — the partial reply survives with
``interrupted=True``, the superseded reply leaves the visible thread
and the LLM history, and the audit trail carries generation_cancelled
/ message_edited / message_completed exactly once per turn.
"""

import asyncio

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import selectinload

import app.api.routes.chat as chat_mod
from app.core.security import create_access_token
from app.db.models import AuditEvent, Conversation, Message
from app.db.session import get_db
from app.main import app


@pytest.fixture
async def async_client(db_session):
    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.pop(get_db, None)
    chat_mod._ACTIVE_GENERATIONS.clear()


@pytest.fixture
async def auth_headers(test_user):
    token = create_access_token({"sub": str(test_user.id)})
    return {"Authorization": f"Bearer {token}"}


async def _make_conversation(db_session, test_user):
    conv = Conversation(user_id=str(test_user.id), title="Cancel test")
    db_session.add(conv)
    await db_session.flush()
    return conv


async def _messages(db_session, conversation_id):
    result = await db_session.execute(
        select(Message)
        .where(Message.conversation_id == str(conversation_id))
        .order_by(Message.order_number)
        .options(selectinload(Message.parts))
    )
    return list(result.scalars().all())


async def _events(db_session, conversation_id, name):
    result = await db_session.execute(
        select(AuditEvent).where(
            AuditEvent.conversation_id == str(conversation_id),
            AuditEvent.event_name == name,
        )
    )
    return list(result.scalars().all())


@pytest.mark.asyncio
async def test_cancel_persists_partial_interrupted_and_audits(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    conv = await _make_conversation(db_session, test_user)

    token_sent = asyncio.Event()

    async def _hanging_stream(state, client=None, **kwargs):
        yield ("parcial ", "parcial ", None)
        token_sent.set()
        await asyncio.sleep(30)
        yield ("nunca", "parcial nunca", None)  # pragma: no cover

    monkeypatch.setattr(chat_mod, "llm_stream", _hanging_stream)

    async def _cancel_when_streaming():
        # Signal the registry directly: the cancel endpoint itself is
        # covered by the unit tests, and a second HTTP request here
        # would share the test's single DB session concurrently. Wait
        # for the first token so the cancel lands mid-stream.
        await asyncio.wait_for(token_sent.wait(), timeout=10)
        await asyncio.sleep(0.05)
        assert chat_mod._request_generation_cancel(str(conv.id))

    cancel_task = asyncio.create_task(_cancel_when_streaming())
    async with async_client.stream(
        "POST",
        f"/api/chat/{conv.id}/message",
        json={"content": "conte uma história longa"},
        headers=auth_headers,
    ) as resp:
        assert resp.status_code == 200
        body = ""
        async for chunk in resp.aiter_text():
            body += chunk
    await cancel_task

    assert "parcial" in body
    assert "event: done" in body

    messages = await _messages(db_session, conv.id)
    assistant = [m for m in messages if m.role == "assistant"]
    assert len(assistant) == 1
    assert assistant[0].interrupted is True
    assert assistant[0].parts[0].content == "parcial "

    cancelled = await _events(db_session, conv.id, "generation_cancelled")
    assert len(cancelled) == 1
    completions = await _events(db_session, conv.id, "message_completed")
    assert len(completions) == 1
    assert completions[0].status == "succeeded"
    assert completions[0].event_metadata.get("cancelled") is True
    settled = await _events(db_session, conv.id, "credit_settled")
    assert settled


@pytest.mark.asyncio
async def test_edit_and_regenerate_supersedes_old_reply(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    conv = await _make_conversation(db_session, test_user)

    async def _first_stream(state, client=None, **kwargs):
        yield ("resposta antiga", "resposta antiga", None)

    monkeypatch.setattr(chat_mod, "llm_stream", _first_stream)
    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "pergunta original"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text

    resp = await async_client.post(
        f"/api/chat/{conv.id}/edit-last",
        json={"content": "pergunta editada"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["edited"] is True

    seen_history = {}

    async def _second_stream(state, client=None, **kwargs):
        seen_history["messages"] = list(state.get("messages") or [])
        yield ("resposta nova", "resposta nova", None)

    monkeypatch.setattr(chat_mod, "llm_stream", _second_stream)
    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "pergunta editada", "regenerate": True},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert "resposta nova" in resp.text

    messages = await _messages(db_session, conv.id)
    user_messages = [m for m in messages if m.role == "user"]
    assert len(user_messages) == 1  # regenerate did not duplicate
    assert user_messages[0].parts[0].content == "pergunta editada"
    superseded = [m for m in messages if m.superseded]
    assert len(superseded) == 1
    assert superseded[0].parts[0].content == "resposta antiga"

    # The LLM history for the regenerated turn excludes the old reply.
    history_text = " ".join(
        str(m.get("content", "")) for m in seen_history["messages"]
    )
    assert "resposta antiga" not in history_text
    assert "pergunta editada" in history_text

    # The visible thread excludes the superseded reply too.
    resp = await async_client.get(
        f"/api/chat/{conv.id}/stream", headers=auth_headers
    )
    assert resp.status_code == 200
    assert "resposta antiga" not in resp.text
    assert "resposta nova" in resp.text

    edited = await _events(db_session, conv.id, "message_edited")
    assert len(edited) == 1
    assert edited[0].event_metadata.get("previous_text_hash")
