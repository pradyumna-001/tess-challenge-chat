"""Eval test for credits/token cap (CLAUDE.md §7, ADR 008/013, issue #13).

Proves the #13 acceptance criteria end to end through the chat route:

- cap blocks new calls when exhausted, BEFORE any provider call
  (the fake ``llm_stream`` records zero invocations);
- ``credit_cap_reached`` audit event is emitted on the block;
- real provider usage is priced and settled in the ledger
  (reserve → settle, balance reflects the actual charge);
- settle is idempotent per turn (retry never double-charges);
- a stream error releases the reserve instead of charging for nothing.

``llm_stream`` is monkeypatched, so no real NVIDIA NIM call is made.
Conversations are pre-seeded with a prior exchange so the first-exchange
title scheduler (which would add its own 1-cent ledger entry) stays out
of these assertions.
"""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import app.api.routes.chat as chat_mod
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.db.models import (
    AuditEvent,
    Conversation,
    CreditAccount,
    CreditLedgerEntry,
    Message,
    MessagePart,
    User,
)
from app.db.session import get_db
from app.main import app
from app.services import credits


class _FakeLLMStream:
    """Scripted llm_stream replacement recording invocations."""

    def __init__(self, *, tokens_used: int | None = 2000, raises: bool = False):
        self.calls = 0
        self.tokens_used = tokens_used
        self.raises = raises

    async def __call__(self, state, client=None, tools=None, model=None, system_prompt=None):
        self.calls += 1
        if self.raises:
            raise RuntimeError("provider exploded")
        state["tokens_used"] = self.tokens_used
        yield "Paris", "Paris", []


async def _seed_user_with_history(db_session, *, cap_cents: int):
    """User + credit account + conversation with one prior exchange."""
    user = User(
        email=f"eval-credits-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("x"),
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)

    account = CreditAccount(user_id=str(user.id), balance_cents=0, cap_cents=cap_cents)
    db_session.add(account)

    conv = Conversation(user_id=str(user.id), title="eval credits")
    db_session.add(conv)
    await db_session.flush()
    for order_number, role, content in (
        (1, "user", "oi"),
        (2, "assistant", "olá"),
    ):
        message = Message(
            conversation_id=str(conv.id),
            role=role,
            order_number=order_number,
        )
        db_session.add(message)
        await db_session.flush()
        db_session.add(
            MessagePart(
                message_id=message.id,
                type="text",
                content=content,
                order_index=0,
            )
        )
    await db_session.flush()
    return user, account, conv


async def _post_message(db_session, user, conv, *, correlation_id=None):
    token = create_access_token({"sub": str(user.id)})
    transport = ASGITransport(app=app)

    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"}
            if correlation_id is not None:
                headers["X-Correlation-ID"] = correlation_id
            resp = await client.post(
                f"/api/chat/{conv.id}/message",
                json={"content": "Qual é a capital da França?"},
                headers=headers,
            )
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert resp.status_code == 200, resp.text
    return resp.text


async def _events(db_session, conv):
    result = await db_session.execute(
        select(AuditEvent).where(AuditEvent.conversation_id == str(conv.id))
    )
    return result.scalars().all()


async def _ledger(db_session, user):
    result = await db_session.execute(
        select(CreditLedgerEntry).where(CreditLedgerEntry.user_id == str(user.id))
    )
    return result.scalars().all()


@pytest.mark.asyncio
async def test_cap_blocks_before_provider_call(db_session, monkeypatch):
    """Exhausted cap → SSE error, zero provider calls, cap event audited."""
    # Reserve is 5 cents; a 3-cent cap can never start a turn.
    user, account, conv = await _seed_user_with_history(db_session, cap_cents=3)
    fake = _FakeLLMStream()
    monkeypatch.setattr(chat_mod, "llm_stream", fake)

    body = await _post_message(db_session, user, conv)

    assert fake.calls == 0, "provider must not be called when the cap blocks"
    assert "event: error" in body
    payload = json.loads(
        next(line[6:] for line in body.splitlines() if line.startswith("data: "))
    )
    assert "Limite de créditos" in payload["message"]
    assert "event: done" not in body

    names = [e.event_name for e in await _events(db_session, conv)]
    assert "credit_cap_reached" in names
    assert "credit_reserved" not in names

    await db_session.refresh(account)
    assert account.balance_cents == 0
    assert await _ledger(db_session, user) == []


@pytest.mark.asyncio
async def test_reserve_settle_records_real_usage(db_session, monkeypatch):
    """Sufficient cap → reserve, real usage priced, settle refunds the rest."""
    user, account, conv = await _seed_user_with_history(db_session, cap_cents=10000)
    fake = _FakeLLMStream(tokens_used=2000)
    monkeypatch.setattr(chat_mod, "llm_stream", fake)

    body = await _post_message(db_session, user, conv)

    assert fake.calls == 1
    assert "event: done" in body

    entries = await _ledger(db_session, user)
    by_phase = {
        (e.entry_metadata or {}).get("phase"): e for e in entries
    }
    assert by_phase["reserve"].amount_cents == -5
    # 2000 tokens at 0.05 cents/1k → 1 cent actual; 4 refunded.
    assert by_phase["settle"].amount_cents == 4
    assert by_phase["settle"].entry_metadata["actual_cents"] == 1
    assert by_phase["settle"].entry_metadata["tokens_used"] == 2000

    await db_session.refresh(account)
    assert account.balance_cents == -1

    events = await _events(db_session, conv)
    names = [e.event_name for e in events]
    assert "credit_reserved" in names
    settled = [e for e in events if e.event_name == "credit_settled"]
    assert settled and settled[0].tokens_used == 2000
    assert settled[0].cost_cents == 1


@pytest.mark.asyncio
async def test_settle_retry_never_double_charges(db_session, monkeypatch):
    """Settling the same turn twice charges once (idempotency key)."""
    user, account, conv = await _seed_user_with_history(db_session, cap_cents=10000)
    monkeypatch.setattr(chat_mod, "llm_stream", _FakeLLMStream(tokens_used=2000))

    await _post_message(db_session, user, conv)
    await db_session.refresh(account)
    balance_after_turn = account.balance_cents

    entries = await _ledger(db_session, user)
    settle_entry = [
        e for e in entries if (e.entry_metadata or {}).get("phase") == "settle"
    ][0]
    turn_key = settle_entry.idempotency_key.split(":")[1]

    charged_again = await credits.settle_turn(
        db_session,
        user_id=str(user.id),
        conversation_id=str(conv.id),
        correlation_id="retry",
        turn_key=turn_key,
        tokens_used=2000,
        model="test-model",
    )

    assert charged_again == 1
    await db_session.refresh(account)
    assert account.balance_cents == balance_after_turn
    entries_after = await _ledger(db_session, user)
    assert len(entries_after) == len(entries)


@pytest.mark.asyncio
async def test_stream_error_releases_reserve(db_session, monkeypatch):
    """Provider failure → reserve fully released, no charge for nothing."""
    user, account, conv = await _seed_user_with_history(db_session, cap_cents=10000)
    monkeypatch.setattr(chat_mod, "llm_stream", _FakeLLMStream(raises=True))

    body = await _post_message(db_session, user, conv)

    assert "event: error" in body
    await db_session.refresh(account)
    assert account.balance_cents == 0

    entries = await _ledger(db_session, user)
    by_phase = {(e.entry_metadata or {}).get("phase"): e for e in entries}
    assert by_phase["reserve"].amount_cents == -5
    assert by_phase["settle"].amount_cents == 5
    assert by_phase["settle"].entry_metadata["actual_cents"] == 0

    events = await _events(db_session, conv)
    settled = [e for e in events if e.event_name == "credit_settled"]
    assert settled and settled[0].cost_cents == 0


@pytest.mark.asyncio
async def test_reserve_retry_with_exact_cap_is_idempotent(db_session):
    """Retrying a reserve that consumed the last cents stays covered."""
    user, account, conv = await _seed_user_with_history(db_session, cap_cents=5)
    turn_key = f"reserve-retry-{uuid.uuid4().hex}"

    first = await credits.reserve_for_turn(
        db_session,
        user_id=str(user.id),
        conversation_id=str(conv.id),
        correlation_id="reserve-retry",
        turn_key=turn_key,
    )
    second = await credits.reserve_for_turn(
        db_session,
        user_id=str(user.id),
        conversation_id=str(conv.id),
        correlation_id="reserve-retry",
        turn_key=turn_key,
    )

    assert first.ok and second.ok
    await db_session.refresh(account)
    assert account.balance_cents == -5
    entries = await _ledger(db_session, user)
    assert len(entries) == 1
    assert entries[0].amount_cents == -5

    names = [e.event_name for e in await _events(db_session, conv)]
    assert names.count("credit_reserved") == 1
    assert "credit_cap_reached" not in names


@pytest.mark.asyncio
async def test_replayed_correlation_id_does_not_reuse_turn_charge(
    db_session, monkeypatch
):
    """A client-replayed X-Correlation-ID must not make a new turn free."""
    user, account, conv = await _seed_user_with_history(db_session, cap_cents=10000)
    fake = _FakeLLMStream(tokens_used=2000)
    monkeypatch.setattr(chat_mod, "llm_stream", fake)

    await _post_message(
        db_session, user, conv, correlation_id="replayed-correlation"
    )
    await _post_message(
        db_session, user, conv, correlation_id="replayed-correlation"
    )

    assert fake.calls == 2
    await db_session.refresh(account)
    assert account.balance_cents == -2

    entries = await _ledger(db_session, user)
    settles = [
        e for e in entries if (e.entry_metadata or {}).get("phase") == "settle"
    ]
    assert len(settles) == 2
    assert len({e.idempotency_key for e in settles}) == 2


@pytest.mark.asyncio
async def test_first_reserve_creates_credit_account_lazily(db_session):
    """A self-registered user (#48) has no account until first use.

    Registration creates only the User row; the first billable action
    (a chat turn reserve) must create the credit account with the
    default cap instead of failing, and later turns reuse that row.
    """
    user = User(
        email=f"eval-lazy-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("x"),
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    conv = Conversation(user_id=str(user.id), title="eval lazy credits")
    db_session.add(conv)
    await db_session.flush()

    before = await db_session.execute(
        select(CreditAccount).where(CreditAccount.user_id == str(user.id))
    )
    assert before.scalar_one_or_none() is None

    result = await credits.reserve_for_turn(
        db_session,
        user_id=str(user.id),
        conversation_id=str(conv.id),
        correlation_id="lazy-credits",
        turn_key=f"lazy-{uuid.uuid4().hex}",
    )
    assert result.ok

    accounts = (
        await db_session.execute(
            select(CreditAccount).where(CreditAccount.user_id == str(user.id))
        )
    ).scalars().all()
    assert len(accounts) == 1
    assert accounts[0].cap_cents == settings.CREDIT_DEFAULT_CAP_CENTS
    assert accounts[0].balance_cents == -settings.CREDIT_RESERVE_CENTS
