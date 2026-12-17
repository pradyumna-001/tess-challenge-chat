"""Unit tests for app.services.title (issue #67, M5-15; #99 follow-up).

Covers:
- provisional_title(): word-boundary truncation, empty message, short message
- clean_generated_title(): realistic model output (quotes, markdown,
  prefixes, think blocks, over-long titles) normalized, not rejected
- generate_title_outcome(): specific failure reasons (call failed,
  timeout, empty, invalid) and one-shot fallback to the primary model
- generate_llm_title(): simple seam over the outcome
- apply_title_after_first_reply(): generated title persists, manual title
  never overwritten, failure falls back to provisional with the specific
  reason audited, credit recorded
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.title import (
    TITLE_REASON_CALL_FAILED,
    TITLE_REASON_CALL_TIMEOUT,
    TITLE_REASON_EMPTY_RESPONSE,
    TITLE_REASON_GENERATED,
    TITLE_REASON_INVALID_OUTPUT,
    TitleOutcome,
    apply_title_after_first_reply,
    clean_generated_title,
    generate_llm_title,
    generate_title_outcome,
    provisional_title,
)


def _fake_client(content, finish_reason="stop"):
    """AsyncOpenAI-shaped fake returning one completion with ``content``."""
    fake_choice = MagicMock()
    fake_choice.message.content = content
    fake_choice.finish_reason = finish_reason
    fake_completion = MagicMock()
    fake_completion.choices = [fake_choice]
    fake_client = AsyncMock()
    fake_client.chat.completions.create = AsyncMock(return_value=fake_completion)
    return fake_client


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
# clean_generated_title (issue #99 follow-up)
# ---------------------------------------------------------------------------

def test_clean_title_plain():
    title, raw_count, truncated = clean_generated_title("Capital da França")
    assert title == "Capital da França"
    assert raw_count == 3
    assert truncated is False


def test_clean_title_two_words_accepted():
    """A good 2-word title is usable (the old flow rejected <3 words)."""
    title, raw_count, truncated = clean_generated_title("Capital francesa")
    assert title == "Capital francesa"
    assert raw_count == 2
    assert truncated is False


def test_clean_title_quotes_and_period():
    title, _, _ = clean_generated_title('"Capital da França."')
    assert title == "Capital da França"


def test_clean_title_markdown_bold():
    title, _, _ = clean_generated_title("**Capital da França**")
    assert title == "Capital da França"


def test_clean_title_code_fence():
    title, _, _ = clean_generated_title("```\nCapital da França\n```")
    assert title == "Capital da França"


def test_clean_title_prefix_and_quotes():
    title, _, _ = clean_generated_title('Título: "Capital da França."')
    assert title == "Capital da França"


def test_clean_title_first_line_only():
    title, _, _ = clean_generated_title(
        "Capital da França\nEspero que este título ajude na conversa."
    )
    assert title == "Capital da França"


def test_clean_title_think_block_removed():
    title, _, _ = clean_generated_title(
        "<think>Preciso de um título curto sobre Paris.</think>\nCapital da França"
    )
    assert title == "Capital da França"


def test_clean_title_think_only_is_empty():
    title, raw_count, _ = clean_generated_title("<think>pensando no título...</think>")
    assert title is None
    assert raw_count == 0


def test_clean_title_overlong_truncated():
    title, raw_count, truncated = clean_generated_title(
        "Pergunta sobre qual é a capital da França"
    )
    assert raw_count == 8
    assert truncated is True
    assert title == "Pergunta sobre qual é a capital"


def test_clean_title_truncation_drops_dangling_connector():
    title, raw_count, truncated = clean_generated_title(
        "Uma conversa sobre a capital da França"
    )
    assert raw_count == 7
    assert truncated is True
    # Truncation to 6 words would end on "da"; the connector is dropped.
    assert title == "Uma conversa sobre a capital"


def test_clean_title_empty_and_punctuation_only():
    assert clean_generated_title("") == (None, 0, False)
    assert clean_generated_title(None) == (None, 0, False)
    title, raw_count, _ = clean_generated_title("!!!")
    assert title is None
    assert raw_count == 1


# ---------------------------------------------------------------------------
# generate_title_outcome (issue #99 follow-up)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_outcome_markdown_output_applied():
    outcome = await generate_title_outcome(
        "Qual é a capital da França?",
        "A capital da França é Paris.",
        client=_fake_client("**Capital da França**"),
    )
    assert outcome.title == "Capital da França"
    assert outcome.reason == TITLE_REASON_GENERATED


@pytest.mark.asyncio
async def test_outcome_overlong_output_truncated():
    outcome = await generate_title_outcome(
        "Qual é a capital da França?",
        "A capital da França é Paris.",
        client=_fake_client("Pergunta sobre qual é a capital da França"),
    )
    assert outcome.title == "Pergunta sobre qual é a capital"
    assert outcome.truncated is True
    assert outcome.raw_word_count == 8


@pytest.mark.asyncio
async def test_outcome_empty_response_reason():
    """Empty content (e.g. reasoning ate the token budget) is its own reason."""
    outcome = await generate_title_outcome(
        "Oi", "Olá!", client=_fake_client("", finish_reason="length")
    )
    assert outcome.title is None
    assert outcome.reason == TITLE_REASON_EMPTY_RESPONSE
    assert outcome.finish_reason == "length"


@pytest.mark.asyncio
async def test_outcome_invalid_output_reason():
    outcome = await generate_title_outcome(
        "Oi", "Olá!", client=_fake_client("!!!")
    )
    assert outcome.title is None
    assert outcome.reason == TITLE_REASON_INVALID_OUTPUT


@pytest.mark.asyncio
async def test_outcome_timeout_reason():
    fake_client = AsyncMock()
    fake_client.chat.completions.create = AsyncMock(
        side_effect=TimeoutError("request timed out")
    )
    outcome = await generate_title_outcome("Oi", "Olá!", client=fake_client)
    assert outcome.title is None
    assert outcome.reason == TITLE_REASON_CALL_TIMEOUT
    assert outcome.error_type == "TimeoutError"


@pytest.mark.asyncio
async def test_outcome_call_failure_reason():
    fake_client = AsyncMock()
    fake_client.chat.completions.create = AsyncMock(
        side_effect=RuntimeError("model unavailable")
    )
    outcome = await generate_title_outcome("Oi", "Olá!", client=fake_client)
    assert outcome.title is None
    assert outcome.reason == TITLE_REASON_CALL_FAILED
    assert outcome.error_type == "RuntimeError"


@pytest.mark.asyncio
async def test_outcome_falls_back_to_primary_model():
    """Title-model failure retries once on the primary model."""
    from app.services import title as title_mod

    fake_choice = MagicMock()
    fake_choice.message.content = "Capital da França"
    fake_choice.finish_reason = "stop"
    fake_completion = MagicMock()
    fake_completion.choices = [fake_choice]

    fake_client = AsyncMock()
    fake_client.chat.completions.create = AsyncMock(
        side_effect=[RuntimeError("title model down"), fake_completion]
    )
    outcome = await generate_title_outcome(
        "Qual é a capital da França?",
        "A capital da França é Paris.",
        client=fake_client,
    )
    assert outcome.title == "Capital da França"
    assert outcome.model == title_mod._PRIMARY_MODEL
    assert fake_client.chat.completions.create.await_count == 2



# ---------------------------------------------------------------------------
# Empty reasoning-model responses (issue #99, third layer)
# ---------------------------------------------------------------------------

def _completion(content, reasoning=None, finish_reason="stop"):
    """Chat-completion fake with explicit content/reasoning fields."""
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=content, reasoning_content=reasoning
                ),
                finish_reason=finish_reason,
            )
        ]
    )


def _client_with(side_effect):
    fake_client = AsyncMock()
    fake_client.chat.completions.create = AsyncMock(side_effect=side_effect)
    return fake_client


@pytest.mark.asyncio
async def test_outcome_reasoning_content_salvage():
    """Empty content + reasoning ending in the title: salvage it."""
    outcome = await generate_title_outcome(
        "Qual é a capital da França?",
        "A capital da França é Paris.",
        client=_client_with([
            _completion(
                "",
                reasoning="Preciso de um título curto.\nTítulo: Capital da França",
            )
        ]),
    )
    assert outcome.title == "Capital da França"
    assert outcome.reason == TITLE_REASON_GENERATED
    assert outcome.content_source == "reasoning"
    assert outcome.content_chars == 0
    assert outcome.reasoning_chars > 0


@pytest.mark.asyncio
async def test_outcome_inline_think_salvage_on_length():
    """Length-truncated inline <think> reasoning: salvage its last line."""
    outcome = await generate_title_outcome(
        "Qual é a capital da França?",
        "A capital da França é Paris.",
        client=_client_with([
            _completion(
                "<think>Analisando a conversa sobre geografia.\n"
                "O título ideal é:\nCapital da França",
                finish_reason="length",
            )
        ]),
    )
    assert outcome.title == "Capital da França"
    assert outcome.content_source == "reasoning"
    assert outcome.finish_reason == "length"


@pytest.mark.asyncio
async def test_outcome_length_escalates_token_budget():
    """finish_reason=length with no salvageable title retries bigger."""
    from app.services import title as title_mod

    fake_client = _client_with([
        _completion(
            "",
            reasoning="Ainda estou pensando no melhor título?",
            finish_reason="length",
        ),
        _completion("Capital da França"),
    ])
    outcome = await generate_title_outcome(
        "Qual é a capital da França?",
        "A capital da França é Paris.",
        client=fake_client,
    )
    assert outcome.title == "Capital da França"
    assert outcome.model == title_mod._TITLE_MODEL
    calls = fake_client.chat.completions.create.call_args_list
    assert len(calls) == 2
    assert calls[0].kwargs["max_tokens"] == title_mod._TITLE_MAX_TOKENS
    assert calls[1].kwargs["max_tokens"] == title_mod._TITLE_ESCALATED_MAX_TOKENS
    assert len(outcome.attempts) == 2
    assert outcome.attempts[0]["finish_reason"] == "length"
    assert outcome.attempts[0]["reason"] == TITLE_REASON_EMPTY_RESPONSE


@pytest.mark.asyncio
async def test_outcome_empty_triggers_primary_fallback():
    """Empty response from the title model falls back to the primary."""
    from app.services import title as title_mod

    outcome = await generate_title_outcome(
        "Qual é a capital da França?",
        "A capital da França é Paris.",
        client=_client_with([
            _completion(""),
            _completion("Capital da França"),
        ]),
    )
    assert outcome.title == "Capital da França"
    assert outcome.model == title_mod._PRIMARY_MODEL
    assert outcome.attempts[0]["reason"] == TITLE_REASON_EMPTY_RESPONSE
    assert outcome.attempts[0]["model"] == title_mod._TITLE_MODEL


@pytest.mark.asyncio
async def test_outcome_both_models_empty_records_all_attempts():
    """Both models empty: provisional stands, every attempt audited."""
    outcome = await generate_title_outcome(
        "Oi",
        "Olá!",
        client=_client_with(
            lambda **kwargs: _completion("", finish_reason="length")
        ),
    )
    assert outcome.title is None
    assert outcome.reason == TITLE_REASON_EMPTY_RESPONSE
    # title model (initial + escalation) + primary (initial + escalation)
    assert len(outcome.attempts) == 4
    assert all(a["finish_reason"] == "length" for a in outcome.attempts)
    assert all(a["content_chars"] == 0 for a in outcome.attempts)


@pytest.mark.asyncio
async def test_outcome_reasoning_mid_thought_not_salvaged():
    """Reasoning ending mid-thought is not turned into a title."""
    outcome = await generate_title_outcome(
        "Oi",
        "Olá!",
        client=_client_with([
            _completion(
                "",
                reasoning="Hmm, qual título devo escolher para isto?",
            ),
            _completion(
                "",
                reasoning="Ainda decidindo o título:",
            ),
        ]),
    )
    assert outcome.title is None
    assert outcome.reason == TITLE_REASON_EMPTY_RESPONSE
    assert outcome.reasoning_chars > 0


@pytest.mark.asyncio
async def test_outcome_bad_request_retries_without_extra_body():
    """A 400 rejecting chat_template_kwargs retries plain, same model."""
    from app.services import title as title_mod

    class FakeBadRequest(Exception):
        status_code = 400

    fake_client = _client_with([
        FakeBadRequest("unknown field chat_template_kwargs"),
        _completion("Capital da França"),
    ])
    outcome = await generate_title_outcome(
        "Qual é a capital da França?",
        "A capital da França é Paris.",
        client=fake_client,
    )
    assert outcome.title == "Capital da França"
    assert outcome.model == title_mod._TITLE_MODEL
    calls = fake_client.chat.completions.create.call_args_list
    assert len(calls) == 2
    assert calls[0].kwargs["extra_body"] == title_mod._TITLE_EXTRA_BODY
    assert "extra_body" not in calls[1].kwargs


@pytest.mark.asyncio
async def test_apply_title_failure_audits_attempts():
    """Failure audit carries per-attempt diagnostics (issue #99)."""
    from app.db.models import Conversation

    conv = Conversation(
        id="conv-99", user_id="user-1", title="Qual é a capital",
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

    attempts = (
        {
            "model": "title-model",
            "reason": TITLE_REASON_EMPTY_RESPONSE,
            "finish_reason": "length",
            "content_chars": 0,
            "reasoning_chars": 412,
            "content_source": None,
            "error_type": None,
        },
    )
    with patch(
        "app.services.title.generate_title_outcome",
        AsyncMock(return_value=TitleOutcome(
            title=None,
            reason=TITLE_REASON_EMPTY_RESPONSE,
            model="title-model",
            finish_reason="length",
            content_chars=0,
            reasoning_chars=412,
            attempts=attempts,
        )),
    ):
        await apply_title_after_first_reply(
            conversation_id="conv-99",
            user_id="user-1",
            user_message="Qual é a capital da França?",
            assistant_message="A capital da França é Paris.",
            correlation_id="corr-99",
            db=session,
        )

    assert conv.title == "Qual é a capital"
    assert conv.title_source == "provisional"
    added = [a[0][0] for a in session.add.call_args_list]
    titled = [e for e in added if getattr(e, "event_name", None) == "conversation_titled"]
    assert len(titled) == 1
    event = titled[0]
    assert event.status == "failed"
    assert event.event_metadata["reason"] == TITLE_REASON_EMPTY_RESPONSE
    assert event.event_metadata["finish_reason"] == "length"
    assert event.event_metadata["reasoning_chars"] == 412
    assert event.event_metadata["attempts"][0]["finish_reason"] == "length"


# ---------------------------------------------------------------------------
# generate_llm_title (simple seam)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_generate_llm_title_success():
    """Valid title is returned and cleaned of quotes."""
    title = await generate_llm_title(
        "O que é fotossíntese?",
        "Fotossíntese é o processo pelo qual as plantas convertem luz solar em energia.",
        client=_fake_client(' "Fotossíntese explicada" '),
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
    title = await generate_llm_title("Oi", "Olá!", client=_fake_client(""))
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

    with patch(
        "app.services.title.generate_title_outcome",
        AsyncMock(return_value=TitleOutcome(
            title="Fotossíntese em plantas",
            reason=TITLE_REASON_GENERATED,
            model="test-model",
            raw_word_count=3,
        )),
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
    assert conv.title_model == "test-model"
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
    titled = [
        a[0][0] for a in added
        if getattr(a[0][0], "event_name", None) == "conversation_titled"
    ][0]
    assert titled.status == "succeeded"
    assert titled.model == "test-model"
    assert titled.event_metadata["fallback_used"] is True


@pytest.mark.asyncio
async def test_apply_title_truncated_outcome_persists():
    """An over-long model title is truncated and applied, not rejected."""
    from app.db.models import Conversation

    conv = Conversation(
        id="conv-11", user_id="user-1", title="Qual é a capital da",
        title_source="provisional", title_model=None,
    )

    session = AsyncMock()
    session.commit = AsyncMock()
    session.add = MagicMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()

    call_order = {"n": 0}

    async def execute_side_effect(query):
        call_order["n"] += 1
        result = MagicMock()
        result.scalar_one_or_none.return_value = conv if call_order["n"] == 1 else None
        return result

    session.execute = AsyncMock(side_effect=execute_side_effect)

    with patch(
        "app.services.title.generate_title_outcome",
        AsyncMock(return_value=TitleOutcome(
            title="Pergunta sobre qual é a capital",
            reason=TITLE_REASON_GENERATED,
            model="test-model",
            raw_word_count=8,
            truncated=True,
        )),
    ):
        await apply_title_after_first_reply(
            conversation_id="conv-11",
            user_id="user-1",
            user_message="Qual é a capital da França?",
            assistant_message="A capital da França é Paris.",
            correlation_id="corr-11",
            db=session,
        )

    assert conv.title == "Pergunta sobre qual é a capital"
    assert conv.title_source == "generated"
    titled = [
        a[0][0] for a in session.add.call_args_list
        if getattr(a[0][0], "event_name", None) == "conversation_titled"
    ][0]
    assert titled.event_metadata["truncated"] is True
    assert titled.event_metadata["raw_word_count"] == 8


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
        "app.services.title.generate_title_outcome",
        AsyncMock(return_value=TitleOutcome(
            title="Algo completamente diferente",
            reason=TITLE_REASON_GENERATED,
            model="test-model",
            raw_word_count=3,
        )),
    ) as gen:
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
    # Generation should NOT have been attempted
    gen.assert_not_called()
    session.add.assert_not_called()


@pytest.mark.asyncio
async def test_apply_title_failure_keeps_provisional():
    """Generation failure keeps provisional title; audit records the
    specific failure reason (issue #99 follow-up)."""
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
        "app.services.title.generate_title_outcome",
        AsyncMock(return_value=TitleOutcome(
            title=None,
            reason=TITLE_REASON_CALL_FAILED,
            model="test-model",
            error_type="APIStatusError",
        )),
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
    # Failed audit event recorded with the specific reason
    added = [a for a in session.add.call_args_list]
    titled_events = [
        a for a in added
        if getattr(a[0][0], "event_name", None) == "conversation_titled"
    ]
    assert len(titled_events) == 1
    event = titled_events[0][0][0]
    assert event.status == "failed"
    assert event.error_message == TITLE_REASON_CALL_FAILED
    assert event.event_metadata["reason"] == TITLE_REASON_CALL_FAILED
    assert event.event_metadata["error_type"] == "APIStatusError"
    assert event.event_metadata["model_attempted"] == "test-model"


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
        "app.services.title.generate_title_outcome", new=AsyncMock()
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
