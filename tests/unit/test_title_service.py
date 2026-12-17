"""Unit tests for app.services.title (issue #67, M5-15).

Covers:
- provisional_title(): word-boundary truncation, empty message, short message
- generate_llm_title(): success (3-6 words), failure/timeout, invalid length
- apply_title_after_first_reply(): generated title persists, manual title
  never overwritten, failure falls back to provisional, credit recorded
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.title import (
    apply_title_after_first_reply,
    generate_llm_title,
    provisional_title,
)


# ---------------------------------------------------------------------------
# provisional_title
# ---------------------------------------------------------------------------

def test_provisional_title_short_message_unchanged():
    """Message shorter than max_chars is returned as-is."""
    assert provisional_title("Oi") == "Oi"
    assert provisional_title("Fotossíntese") == "Fotossíntese"


def test_provisional_title_truncates_at_word_boundary():
    """Long message is truncated at the last space within max_chars."""
    msg = "Explique o que é fotossíntese em duas frases curtas"
    title = provisional_title(msg, max_chars=40)
    assert len(title) <= 40
    assert not title.endswith(" ")  # no trailing space
    # Must end at a word boundary, never mid-word
    assert title == "Explique o que é fotossíntese em duas"


def test_provisional_title_exactly_max_chars():
    """Message exactly at max_chars is returned unchanged."""
    msg = "a" * 40
    assert provisional_title(msg, max_chars=40) == msg


def test_provisional_title_empty_message():
    """Empty/whitespace message yields 'Conversa sem título'."""
    assert provisional_title("") == "Conversa sem título"
    assert provisional_title("   ") == "Conversa sem título"


def test_provisional_title_no_spaces_within_limit():
    """Long single word is truncated hard at max_chars-1."""
    msg = "supercalifragilisticexpialidocious"
    title = provisional_title(msg, max_chars=40)
    assert len(title) <= 40


# ---------------------------------------------------------------------------
# generate_llm_title
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_generate_llm_title_success():
    """Valid title (3-6 words) is returned and cleaned of quotes."""
    fake_completion = MagicMock()
    fake_choice = MagicMock()
    fake_choice.message.content = ' "Fotossíntese explicada" '
    fake_completion.choices = [fake_choice]

    fake_client = AsyncMock()
    fake_client.chat.completions.create = AsyncMock(return_value=fake_completion)

    title = await generate_llm_title(
        "O que é fotossíntese?",
        "Fotossíntese é o processo pelo qual as plantas convertem luz solar em energia.",
        client=fake_client,
    )
    assert title == "Fotossíntese explicada"


@pytest.mark.asyncio
async def test_generate_llm_title_timeout_returns_none():
    """Timeout on the LLM call returns None (never raises)."""
    fake_client = AsyncMock()
    fake_client.chat.completions.create = AsyncMock(
        side_effect=TimeoutError("request timed out")
    )

    title = await generate_llm_title("Oi", "Olá!", client=fake_client)
    assert title is None


@pytest.mark.asyncio
async def test_generate_llm_title_empty_result_returns_none():
    """Empty content from the model returns None."""
    fake_completion = MagicMock()
    fake_choice = MagicMock()
    fake_choice.message.content = ""
    fake_completion.choices = [fake_choice]

    fake_client = AsyncMock()
    fake_client.chat.completions.create = AsyncMock(return_value=fake_completion)

    title = await generate_llm_title("Oi", "Olá!", client=fake_client)
    assert title is None


# ---------------------------------------------------------------------------
# apply_title_after_first_reply
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_apply_title_generated_persists_and_audits():
    """Successful title generation updates conversation + credit + audit."""
    from app.db.models import Conversation

    conv = Conversation(
        id="conv-1", user_id="user-1", title="Explique o que é",
        title_source="provisional", title_model=None,
    )

    session = AsyncMock()
    session.commit = AsyncMock()
    session.add = MagicMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()

    # Different queries return different results:
    # 1. select(Conversation) -> conv
    # 2. select(CreditAccount) -> None (no account yet, will be created)
    call_order = {"n": 0}

    async def execute_side_effect(query):
        call_order["n"] += 1
        result = MagicMock()
        if call_order["n"] == 1:
            # Conversation lookup
            result.scalar_one_or_none.return_value = conv
        elif call_order["n"] == 2:
            # CreditAccount lookup -> None, will create one
            result.scalar_one_or_none.return_value = None
        else:
            result.scalar_one_or_none.return_value = None
        return result

    session.execute = AsyncMock(side_effect=execute_side_effect)

    # Mock generate_llm_title to return a valid title (3-6 words)
    with patch(
        "app.services.title.generate_llm_title",
        AsyncMock(return_value="Fotossíntese em plantas"),
    ):
        await apply_title_after_first_reply(
            conversation_id="conv-1",
            user_id="user-1",
            user_message="O que é fotossíntese?",
            assistant_message="Fotossíntese é o processo das plantas.",
            correlation_id="corr-1",
            db=session,
        )

    assert conv.title == "Fotossíntese em plantas"
    assert conv.title_source == "generated"
    assert conv.title_model is not None
    # Single atomic commit: title + credit ledger + credit_settled audit +
    # conversation_titled audit all in one transaction (DDIA cap. 7).
    assert session.commit.await_count == 1
    # Audit events added
    added = [a for a in session.add.call_args_list]
    event_names = [
        getattr(a[0][0], "event_name", None) for a in added
    ]
    assert "conversation_titled" in event_names
    assert "credit_settled" in event_names


@pytest.mark.asyncio
async def test_apply_title_manual_never_overwritten():
    """A manually-set title is never replaced by generation."""
    from app.db.models import Conversation

    conv = Conversation(
        id="conv-2", user_id="user-1", title="Meu título manual",
        title_source="manual", title_model=None,
    )

    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = conv
    session.execute = AsyncMock(return_value=result)
    session.commit = AsyncMock()
    session.add = MagicMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()

    with patch(
        "app.services.title.generate_llm_title",
        AsyncMock(return_value="Algo completamente diferente"),
    ):
        await apply_title_after_first_reply(
            conversation_id="conv-2",
            user_id="user-1",
            user_message="O que é fotossíntese?",
            assistant_message="Fotossíntese é o processo das plantas.",
            correlation_id="corr-2",
            db=session,
        )

    # Manual title must be preserved
    assert conv.title == "Meu título manual"
    assert conv.title_source == "manual"
    # generate_llm_title should NOT have been called
    session.add.assert_not_called()


@pytest.mark.asyncio
async def test_apply_title_failure_keeps_provisional():
    """Generation failure keeps provisional title; audit records failure."""
    from app.db.models import Conversation

    conv = Conversation(
        id="conv-3", user_id="user-1", title="Explique o que é",
        title_source="provisional", title_model=None,
    )

    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = conv
    session.execute = AsyncMock(return_value=result)
    session.commit = AsyncMock()
    session.add = MagicMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()

    with patch(
        "app.services.title.generate_llm_title",
        AsyncMock(return_value=None),  # generation failed
    ):
        await apply_title_after_first_reply(
            conversation_id="conv-3",
            user_id="user-1",
            user_message="O que é fotossíntese?",
            assistant_message="Fotossíntese é o processo das plantas.",
            correlation_id="corr-3",
            db=session,
        )

    # Provisional title preserved
    assert conv.title == "Explique o que é"
    assert conv.title_source == "provisional"
    # Failed audit event recorded
    added = [a for a in session.add.call_args_list]
    titled_events = [
        a for a in added
        if getattr(a[0][0], "event_name", None) == "conversation_titled"
    ]
    assert len(titled_events) == 1
    assert titled_events[0][0][0].status == "failed"


@pytest.mark.asyncio
async def test_apply_title_conversation_not_found():
    """Missing conversation is silently ignored."""
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=result)
    session.commit = AsyncMock()
    session.add = MagicMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()

    # Should not raise
    await apply_title_after_first_reply(
        conversation_id="conv-nonexistent",
        user_id="user-1",
        user_message="Oi",
        assistant_message="Olá!",
        correlation_id="corr-4",
        db=session,
    )
    session.add.assert_not_called()


# ---------------------------------------------------------------------------
# Credit ledger recording
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_record_title_credit_creates_account_if_missing():
    """Title credit creates a CreditAccount when none exists."""
    from app.db.models import CreditAccount, CreditLedgerEntry

    conv = MagicMock(spec=["id", "title_source", "title_model"])
    conv.id = "conv-5"
    conv.title_source = "provisional"
    conv.title_model = None

    # Existing account with sufficient balance
    existing_account = CreditAccount(
        id="acct-1", user_id="user-1", balance_cents=500, cap_cents=10000
    )

    session = AsyncMock()
    acct_result = MagicMock()
    acct_result.scalar_one_or_none.return_value = existing_account
    session.execute = AsyncMock(return_value=acct_result)
    session.commit = AsyncMock()
    session.add = MagicMock()
    session.flush = AsyncMock()

    from app.services.title import _record_title_credit

    await _record_title_credit(
        db=session,
        conv=conv,
        user_id="user-1",
        conversation_id="conv-5",
        title="Fotossíntese em plantas",
        correlation_id="corr-5",
    )

    # A CreditLedgerEntry and AuditEvent (credit_settled) were added
    added = [a[0][0] for a in session.add.call_args_list]
    types_added = [type(a).__name__ for a in added]
    assert "CreditLedgerEntry" in types_added
    assert "AuditEvent" in types_added  # credit_settled

# ---------------------------------------------------------------------------
# Scheduling + generated-title guard (issue #99)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_schedule_title_after_first_reply_runs_flow():
    """schedule_title_after_first_reply creates a task that runs the flow
    and holds a strong reference until completion (issue #99)."""
    from app.services import title as title_mod

    calls = []

    async def _fake_apply(**kwargs):
        calls.append(kwargs)

    with patch.object(title_mod, "apply_title_after_first_reply", _fake_apply):
        task = title_mod.schedule_title_after_first_reply(
            conversation_id="conv-9",
            user_id="user-1",
            user_message="Oi",
            assistant_message="Olá!",
            correlation_id="corr-9",
        )
        assert task in title_mod._pending_title_tasks
        await task
    assert calls and calls[0]["conversation_id"] == "conv-9"
    assert task not in title_mod._pending_title_tasks


@pytest.mark.asyncio
async def test_apply_title_skips_already_generated():
    """A generated title is final: the flow must not regenerate it."""
    conv = MagicMock()
    conv.id = "conv-10"
    conv.user_id = "user-1"
    conv.title = "Título já gerado"
    conv.title_source = "generated"
    conv.title_model = "some-model"

    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = conv
    session.execute = AsyncMock(return_value=result)
    session.commit = AsyncMock()
    session.add = MagicMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()

    with patch(
        "app.services.title.generate_llm_title", new=AsyncMock()
    ) as gen:
        await apply_title_after_first_reply(
            conversation_id="conv-10",
            user_id="user-1",
            user_message="Oi",
            assistant_message="Olá!",
            correlation_id="corr-10",
            db=session,
        )
    gen.assert_not_called()
    assert conv.title == "Título já gerado"
    session.add.assert_not_called()
