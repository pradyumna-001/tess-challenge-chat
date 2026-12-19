"""Integration tests for auto-compaction (issue #12, ADR 005/016).

Real PostgreSQL with a lowered trigger (settings monkeypatched): a
long conversation compacts into a snapshot with provenance, the
original messages survive, both audit events fire with counts, and a
probe question about an early fact is answered from the preserved
facts. The summarizer and chat LLM are faked — no provider calls.
"""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

import app.api.routes.chat as chat_mod
from app.core.config import settings
from app.core.security import create_access_token
from app.db.models import AuditEvent, CompactionSnapshot, Conversation, Message, MessagePart
from app.db.session import get_db
from app.main import app
from app.services import compaction as compaction_mod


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


def _msg(conversation_id, role, order, text):
    message = Message(
        conversation_id=str(conversation_id), role=role, order_number=order
    )
    message.parts = [MessagePart(type="text", content=text, order_index=0)]
    return message


async def _seed_long_conversation(db_session, test_user):
    conv = Conversation(user_id=str(test_user.id), title="Conversa longa")
    db_session.add(conv)
    await db_session.flush()
    messages = [
        _msg(
            conv.id,
            "user",
            1,
            "Meu código de projeto é TRILHA-777 e a fonte oficial é "
            "https://example.com/fonte-oficial. Guarde isso.",
        ),
        _msg(conv.id, "assistant", 2, "Guardado: código TRILHA-777."),
    ]
    filler = " ".join(["contexto"] * 60)
    for i in range(3, 15):
        role = "user" if i % 2 else "assistant"
        messages.append(_msg(conv.id, role, i, f"Mensagem {i}: {filler}"))
    db_session.add_all(messages)
    await db_session.flush()
    return conv, messages


@pytest.fixture
def low_trigger(monkeypatch):
    monkeypatch.setattr(settings, "COMPACTION_CONTEXT_WINDOW_TOKENS", 200)
    monkeypatch.setattr(settings, "COMPACTION_TRIGGER_RATIO", 0.8)
    monkeypatch.setattr(settings, "COMPACTION_KEEP_RECENT_MESSAGES", 4)


@pytest.mark.asyncio
async def test_compaction_fires_preserves_facts_and_probe_answers(
    async_client, db_session, test_user, auth_headers, monkeypatch, low_trigger
):
    conv, seeded = await _seed_long_conversation(db_session, test_user)
    original_count = len(seeded)

    async def _fake_summarize(rendered, client=None):
        assert "TRILHA-777" in rendered
        return (
            ["Código de projeto: TRILHA-777"],
            "O usuário definiu o código TRILHA-777 e trocou mensagens de contexto.",
            321,
        )

    monkeypatch.setattr(compaction_mod, "_summarize", _fake_summarize)

    seen = {}

    async def _fake_stream(state, client=None, **kwargs):
        seen["messages"] = list(state.get("messages") or [])
        context_text = " ".join(
            str(m.get("content", "")) for m in seen["messages"]
        )
        answer = (
            "Seu código é TRILHA-777."
            if "TRILHA-777" in context_text
            else "Não sei."
        )
        yield (answer, answer, None)

    monkeypatch.setattr(chat_mod, "llm_stream", _fake_stream)

    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "Qual é o meu código de projeto?"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert "TRILHA-777" in resp.text

    # Snapshot with provenance; originals untouched.
    result = await db_session.execute(
        select(CompactionSnapshot).where(
            CompactionSnapshot.conversation_id == str(conv.id)
        )
    )
    snapshot = result.scalar_one()
    assert snapshot.snapshot_number == 1
    assert snapshot.interval_start_message_id == str(seeded[0].id)
    assert snapshot.interval_end_message_id is not None
    facts = snapshot.preserved_facts["facts"]
    assert any("TRILHA-777" in f for f in facts)
    assert "https://example.com/fonte-oficial" in snapshot.preserved_facts["urls"]
    assert snapshot.tokens_after < snapshot.tokens_before
    assert snapshot.messages_after < snapshot.messages_before

    count = await db_session.execute(
        select(func.count(Message.id)).where(
            Message.conversation_id == str(conv.id)
        )
    )
    # Originals preserved + the probe question and its reply.
    assert count.scalar_one() == original_count + 2

    # Context: snapshot block present, early raw messages gone, tail kept.
    context_text = " ".join(str(m.get("content", "")) for m in seen["messages"])
    assert "Contexto compactado" in context_text
    assert "Guarde isso" not in context_text
    assert "Mensagem 14" in context_text

    # Audit: started + completed with counts; compaction tokens settled.
    for name in ("compaction_started", "compaction_completed"):
        result = await db_session.execute(
            select(AuditEvent).where(
                AuditEvent.conversation_id == str(conv.id),
                AuditEvent.event_name == name,
            )
        )
        events = result.scalars().all()
        assert len(events) == 1, (name, events)
    completed = (
        await db_session.execute(
            select(AuditEvent).where(
                AuditEvent.conversation_id == str(conv.id),
                AuditEvent.event_name == "compaction_completed",
            )
        )
    ).scalar_one()
    assert completed.status == "succeeded"
    assert completed.tokens_used == 321
    assert completed.event_metadata["tokens_after"] < completed.event_metadata["tokens_before"]


@pytest.mark.asyncio
async def test_below_trigger_no_compaction(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    # Production threshold (1M window): a short conversation never fires.
    conv = Conversation(user_id=str(test_user.id), title="Curta")
    db_session.add(conv)
    await db_session.flush()
    db_session.add(_msg(conv.id, "user", 1, "oi"))
    await db_session.flush()

    async def _fake_stream(state, client=None, **kwargs):
        yield ("olá", "olá", None)

    monkeypatch.setattr(chat_mod, "llm_stream", _fake_stream)
    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "tudo bem?"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text

    result = await db_session.execute(
        select(CompactionSnapshot).where(
            CompactionSnapshot.conversation_id == str(conv.id)
        )
    )
    assert result.scalars().all() == []
    result = await db_session.execute(
        select(AuditEvent).where(
            AuditEvent.conversation_id == str(conv.id),
            AuditEvent.event_name.in_(
                ["compaction_started", "compaction_completed"]
            ),
        )
    )
    assert result.scalars().all() == []


@pytest.mark.asyncio
async def test_summarizer_failure_falls_back_without_breaking_turn(
    async_client, db_session, test_user, auth_headers, monkeypatch, low_trigger
):
    conv, _ = await _seed_long_conversation(db_session, test_user)

    async def _failing_summarize(rendered, client=None):
        raise RuntimeError("provider down")

    monkeypatch.setattr(compaction_mod, "_summarize", _failing_summarize)

    async def _fake_stream(state, client=None, **kwargs):
        yield ("resposta", "resposta", None)

    monkeypatch.setattr(chat_mod, "llm_stream", _fake_stream)
    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "continua?"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert "resposta" in resp.text

    result = await db_session.execute(
        select(CompactionSnapshot).where(
            CompactionSnapshot.conversation_id == str(conv.id)
        )
    )
    assert result.scalars().all() == []
    completed = (
        await db_session.execute(
            select(AuditEvent).where(
                AuditEvent.conversation_id == str(conv.id),
                AuditEvent.event_name == "compaction_completed",
            )
        )
    ).scalar_one()
    assert completed.status == "failed"
