"""Route-level tests for auto-title generation (issue #67, M5-15).

Drives POST /chat/{id}/message through the real route + real llm_stream
(mocked) and checks that the background title job:

1. generates a 3-6 word title after the first completed reply (appears in the
   conversation list);
2. never overwrites the title on a second message;
3. on generation failure, keeps the provisional title and records a failed
   ``conversation_titled`` audit event with the specific failure reason.
"""
import asyncio
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import app.api.routes.chat as chat_mod
import app.services.title as title_mod
from app.core.security import create_access_token
from app.db.models import (
    AuditEvent,
    Conversation,
    User,
)
from app.db.session import get_db
from app.main import app
from app.services.title import (
    TITLE_REASON_CALL_FAILED,
    TITLE_REASON_GENERATED,
    TitleOutcome,
)


async def _override_get_db(session):
    async def _gen():
        yield session

    return _gen


async def _make_user(db_session):
    user = User(
        email=f"title-route-{uuid.uuid4().hex[:8]}@example.com",
        password_hash="x",
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


async def _post_async(db_session, user, content, conv_id="new"):
    app.dependency_overrides[get_db] = await _override_get_db(db_session)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                f"/api/chat/{conv_id}/message",
                json={"content": content},
                headers={"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"},
            )
    finally:
        app.dependency_overrides.clear()


async def _plain_stream(state, client=None, tools=None, model=None, system_prompt=None):
    yield "Olá, mundo!", "Olá, mundo!", None


async def _fake_generate_title(user_message, assistant_message, client=None):
    return TitleOutcome(
        title="Título da busca",
        reason=TITLE_REASON_GENERATED,
        model="test-model",
        raw_word_count=3,
    )


async def _fail_generate_title(user_message, assistant_message, client=None):
    # Generation failure -> fallback to provisional, specific reason audited.
    return TitleOutcome(
        title=None,
        reason=TITLE_REASON_CALL_FAILED,
        model="test-model",
        error_type="FakeProviderError",
    )


async def _title_of(db_session, user_id):
    # The title job commits from its own session; populate_existing
    # refreshes the identity-mapped row so polling reads the
    # committed title, not the provisional one loaded earlier.
    result = await db_session.execute(
        select(Conversation)
        .where(Conversation.user_id == str(user_id))
        .execution_options(populate_existing=True)
    )
    return result.scalars().first()


@pytest.mark.asyncio
async def test_first_reply_generates_title(db_session, monkeypatch):
    """First completed reply on a NEW conversation generates a 3-6 word title
    that appears in the DB and in the conversation list."""
    user = await _make_user(db_session)
    monkeypatch.setattr(chat_mod, "llm_stream", _plain_stream)
    monkeypatch.setattr(title_mod, "generate_title_outcome", _fake_generate_title)

    resp = await _post_async(db_session, user, "Diga olá", conv_id="new")
    assert resp.status_code == 200, resp.text

    # Background job updates the conversation title.
    updated = False
    for _ in range(100):
        await asyncio.sleep(0.1)
        conv = await _title_of(db_session, user.id)
        if conv and conv.title == "Título da busca":
            updated = True
            break
    if not updated:
        events = (
            await db_session.execute(
                select(AuditEvent).where(
                    AuditEvent.event_name == "conversation_titled"
                )
            )
        ).scalars().all()
        diag = [
            (e.status, e.error_message, e.event_metadata) for e in events
        ]
        assert updated, (
            f"title not generated, still: {conv.title if conv else None}; "
            f"titled events: {diag}; "
            f"pending title tasks: {len(title_mod._pending_title_tasks)}"
        )

    # Title appears in the conversation list.
    app.dependency_overrides[get_db] = await _override_get_db(db_session)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            list_resp = await client.get(
                "/api/conversations",
                headers={"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"},
            )
    finally:
        app.dependency_overrides.clear()
    assert list_resp.status_code == 200, list_resp.text
    titles = [c["title"] for c in list_resp.json()]
    assert "Título da busca" in titles, titles


@pytest.mark.asyncio
async def test_second_message_does_not_overwrite_title(db_session, monkeypatch):
    """A second message on an existing conversation does not overwrite the
    generated title (no title job runs for is_new=False)."""
    user = await _make_user(db_session)

    # Seed a conversation whose title was already generated.
    conv = Conversation(
        user_id=str(user.id),
        title="Título da busca",
        title_source="generated",
    )
    db_session.add(conv)
    await db_session.flush()
    await db_session.refresh(conv)

    # Second message: a different title generator is in place, but since the
    # conversation already exists no title job runs, so the title is kept.
    async def _other_title(user_message, assistant_message, client=None):
        return TitleOutcome(
            title="Outro título",
            reason=TITLE_REASON_GENERATED,
            model="test-model",
            raw_word_count=2,
        )

    monkeypatch.setattr(title_mod, "generate_title_outcome", _other_title)
    await _post_async(db_session, user, "outra mensagem", conv_id=conv.id)

    conv = await _title_of(db_session, user.id)
    assert conv.title == "Título da busca", conv.title
    assert conv.title_source == "generated"


@pytest.mark.asyncio
async def test_title_generation_failure_keeps_provisional_and_audits(
    db_session, monkeypatch
):
    """Generation failure keeps the provisional title and records a failed
    ``conversation_titled`` audit event with the specific reason."""
    user = await _make_user(db_session)
    monkeypatch.setattr(chat_mod, "llm_stream", _plain_stream)
    monkeypatch.setattr(title_mod, "generate_title_outcome", _fail_generate_title)

    resp = await _post_async(db_session, user, "Diga olá", conv_id="new")
    assert resp.status_code == 200, resp.text

    # Drive the title job synchronously in this test's session (the same logic
    # the background task runs) so the result is deterministic regardless of
    # background-task scheduling under ASGITransport.
    conv = await _title_of(db_session, user.id)
    assert conv is not None
    await title_mod.apply_title_after_first_reply(
        conversation_id=conv.id,
        user_id=str(user.id),
        user_message="Diga olá",
        assistant_message="Olá, mundo!",
        correlation_id="test-title-failure",
        db=db_session,
    )

    # Provisional title kept (first ~40 chars of the user message).
    conv = await _title_of(db_session, user.id)
    assert conv.title == "Diga olá", conv.title
    assert conv.title_source == "provisional", conv.title_source

    # Failed conversation_titled audit event recorded with specific reason.
    result = await db_session.execute(
        select(AuditEvent).where(
            AuditEvent.event_name == "conversation_titled",
            AuditEvent.conversation_id == str(conv.id),
            AuditEvent.status == "failed",
        )
    )
    failed_events = result.scalars().all()
    assert failed_events, "no failed conversation_titled audit event"
    assert any(
        e.error_message == TITLE_REASON_CALL_FAILED for e in failed_events
    ), [e.error_message for e in failed_events]
