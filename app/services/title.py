"""Conversation auto-titling service (issue #67, M5-15).

Generates short titles (3-6 words) for conversations from the first
exchange, using the cheapest capable NIM model. Title generation is
async and never blocks or delays the first assistant reply.

Per the issue:
- Provisional title: first ~40 chars of the user message, word-boundary
  truncated, set immediately when the conversation is created.
- Generated title: LLM-generated from the first exchange, 3-6 words,
  same language as the conversation, arrives after the first reply.
- Manual rename: user can set a title; it is never overwritten by
  generation.
- Cost: recorded in the credit ledger like any inference.
- Failure: if generation fails or times out, the provisional title
  stands; no conversation with messages stays "sem título".

Generation robustness (issue #99 follow-ups): both the title model
and the primary model are Nemotron reasoning models. Their raw
output is not always a bare 3-6 word title (it may wrap the title in
markdown/quotes, add a "Título:" prefix, emit a <think> block, or
run long), so raw output is cleaned and truncated to the word limit
instead of being rejected. Reasoning also spends output tokens
before any answer token exists: with a small max_tokens cap the
budget can be consumed entirely by reasoning, returning empty
content on every attempt (observed live 2026-12-17:
title_empty_response from both models). The title call therefore
asks the endpoint to suppress thinking, budgets enough tokens for
reasoning to finish if it runs anyway, escalates the budget once
when a response still ends at finish_reason="length", and salvages
a title from reasoning text only when the final answer is empty.
Every attempt (model, reason, finish_reason, content/reasoning
sizes) is recorded in the audit event so a failure is diagnosable
from the audit panel alone. If the title model call fails,
generation retries once on the primary model, which is proven in
production by the chat path.

Audit events:
- conversation_titled: conversation_id, source, model, tokens, correlation_id
- conversation_renamed: conversation_id, actor_user_id, correlation_id

Sources:
- Issue #67 (M5-15): auto-title conversations from the first message
- Issue #99: scheduling fix (PR #106) + generation robustness follow-up
- AI Engineering cap. 9: cost/latency as quality criteria
- DDIA cap. 7: credit ledger transactional invariants
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Optional

from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import (
    AuditEvent,
    Conversation,
    CreditAccount,
    CreditLedgerEntry,
)
from app.db.session import get_db

logger = logging.getLogger(__name__)

_TITLE_MODEL = settings.NVIDIA_TITLE_MODEL
_PRIMARY_MODEL = settings.NVIDIA_MODEL
# Both title-path models are reasoning models: they spend output
# tokens on reasoning before any answer token exists. A 160-token cap
# was consumed entirely by reasoning, returning empty content from
# BOTH models (live evidence 2026-12-17, issue #99 third layer). The
# chat path sets no max_tokens at all and works; the title path now
# budgets 1024 tokens — still a hard bound, and the ledger cost is a
# fixed 1 cent regardless — and escalates once to 2048 when a
# response still ends at finish_reason="length" with no title.
_TITLE_MAX_TOKENS = 1024
_TITLE_ESCALATED_MAX_TOKENS = 2048
_TITLE_MAX_WORDS = 6
_TITLE_TEMPERATURE = 0.3
# Reasoning generation is slower than a bare title; title generation
# is fire-and-forget after the first reply, so 30s is acceptable.
_TITLE_TIMEOUT_SECONDS = 30.0
# Ask the endpoint to skip thinking for this tiny task. NIM accepts
# chat_template_kwargs on Nemotron templates; if a deployment rejects
# the kwarg (HTTP 400), the attempt retries once without it and the
# token budget above still leaves room for reasoning to finish.
_TITLE_EXTRA_BODY = {"chat_template_kwargs": {"enable_thinking": False}}

# Specific generation outcomes recorded in the audit event. "generated"
# is the only success reason; the rest keep the provisional title.
TITLE_REASON_GENERATED = "generated"
TITLE_REASON_CALL_FAILED = "title_call_failed"
TITLE_REASON_CALL_TIMEOUT = "title_call_timeout"
TITLE_REASON_EMPTY_RESPONSE = "title_empty_response"
TITLE_REASON_INVALID_OUTPUT = "title_invalid_output"

# Words a truncated title must not end on (dangling connector).
_TRAILING_STOPWORDS = {
    "a", "ao", "aos", "as", "com", "da", "das", "de", "do", "dos", "e",
    "em", "na", "nas", "no", "nos", "o", "os", "para", "por", "um", "uma",
    "and", "of", "the", "to",
}

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_THINK_UNCLOSED_RE = re.compile(r"<think>.*$", re.DOTALL | re.IGNORECASE)
_FENCE_LINE_RE = re.compile(r"^\s*```.*$", re.MULTILINE)
_TITLE_PREFIX_RE = re.compile(r"^(t[íi]tulo|title)\s*[:\-–—]\s*", re.IGNORECASE)
_LEADING_MARKER_RE = re.compile(r"^\s*(#{1,6}\s+|[-*•]\s+|\d+[.)]\s+)")
_WHITESPACE_RE = re.compile(r"\s+")
_QUOTE_CHARS = "\"'“”‘’«»"


@dataclass(frozen=True)
class TitleOutcome:
    """Result of one title-generation attempt chain.

    ``title`` is the cleaned, ready-to-persist title on success and
    ``None`` on failure. ``reason`` is TITLE_REASON_GENERATED on
    success, otherwise the specific failure reason recorded in the
    audit event. Diagnostics (raw word count, error type, finish
    reason, content/reasoning sizes, where the title text came from,
    and the per-attempt summaries) make the next failure diagnosable
    from the audit panel without server logs.
    """

    title: str | None
    reason: str
    model: str | None = None
    raw_word_count: int | None = None
    truncated: bool = False
    error_type: str | None = None
    finish_reason: str | None = None
    content_chars: int | None = None
    reasoning_chars: int | None = None
    content_source: str | None = None
    attempts: tuple[dict, ...] = ()

    def attempt_summary(self) -> dict:
        """Compact per-attempt diagnostics for the audit event."""
        return {
            "model": self.model,
            "reason": self.reason,
            "finish_reason": self.finish_reason,
            "content_chars": self.content_chars,
            "reasoning_chars": self.reasoning_chars,
            "content_source": self.content_source,
            "error_type": self.error_type,
        }


def provisional_title(user_message: str, max_chars: int = 40) -> str:
    """Build a provisional title from the first user message.

    Truncates at a word boundary within ``max_chars`` characters so the
    title never ends mid-word. Returns the original message if it is
    already short enough.
    """
    text = (user_message or "").strip()
    if not text:
        return "Conversa sem título"
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 1]
    last_space = cut.rfind(" ")
    if last_space <= 0:
        return cut
    return text[:last_space]


def clean_generated_title(raw: str | None) -> tuple[str | None, int, bool]:
    """Clean raw model output into a persistable title.

    Returns ``(title, raw_word_count, truncated)`` where ``title`` is
    ``None`` when nothing usable remains. Realistic model output is
    normalized instead of rejected: <think> blocks and code fences are
    removed, only the first non-empty line is kept, markdown emphasis
    and surrounding quotes are stripped, a leading "Título:" prefix is
    dropped, and titles longer than the word limit are truncated (never
    ending on a dangling connector). ``raw_word_count`` counts words
    after that cleanup but before truncation, for audit diagnostics.
    """
    if not raw:
        return None, 0, False
    text = _THINK_BLOCK_RE.sub("", raw)
    text = _THINK_UNCLOSED_RE.sub("", text)
    text = _FENCE_LINE_RE.sub("", text)

    line = ""
    for candidate in text.splitlines():
        if candidate.strip():
            line = candidate.strip()
            break
    if not line:
        return None, 0, False

    # Normalize repeatedly until stable so wrapper orderings such as
    # 'Título: "Capital da França."' (prefix, then quotes, then the
    # full stop) all come off: markdown emphasis/code wrappers,
    # surrounding quotes, a leading "Título:" prefix, list/heading
    # markers, and a single trailing full stop (a title is not a
    # sentence).
    previous = None
    while previous != line:
        previous = line
        line = line.strip()
        for marker in ("**", "__", "*", "_", "`"):
            if line.startswith(marker) and line.endswith(marker) and len(line) > 2 * len(marker):
                line = line[len(marker):-len(marker)]
        line = line.strip(_QUOTE_CHARS).strip()
        line = _TITLE_PREFIX_RE.sub("", line)
        line = _LEADING_MARKER_RE.sub("", line)
        line = _WHITESPACE_RE.sub(" ", line).strip()
        if line.endswith(".") and not line.endswith("..."):
            line = line[:-1].strip()

    words = [w for w in line.split() if w]
    raw_word_count = len(words)
    if not words or not any(ch.isalnum() for ch in line):
        return None, raw_word_count, False

    truncated = False
    if len(words) > _TITLE_MAX_WORDS:
        truncated = True
        words = words[:_TITLE_MAX_WORDS]
        while len(words) > 2 and words[-1].strip(".,;:!?").lower() in _TRAILING_STOPWORDS:
            words.pop()
        words[-1] = words[-1].rstrip(".,;:!?")

    return " ".join(words), raw_word_count, truncated


def _title_from_reasoning_text(reasoning: str | None) -> tuple[str | None, int, bool]:
    """Salvage a title from reasoning text when the answer is empty.

    Reasoning models sometimes finish their thinking with the answer
    itself (often the last line, sometimes behind a "Título:" prefix)
    while the final-answer field stays empty. Only the last
    non-empty line is considered, and only when it cleans to a
    plausible title: 2-6 words, not ending in ":" or "?" (mid-thought
    markers). Anything else is treated as no title — a wrong title
    from mid-reasoning text is worse than the provisional title.
    """
    if not reasoning:
        return None, 0, False
    lines = [line.strip() for line in reasoning.splitlines() if line.strip()]
    if not lines:
        return None, 0, False
    last = lines[-1]
    if last.endswith((":", "?")):
        return None, 0, False
    title, raw_word_count, truncated = clean_generated_title(last)
    if title is None or raw_word_count < 2:
        return None, raw_word_count, False
    return title, raw_word_count, truncated


def _extract_title(message) -> tuple[str | None, int, bool, str | None, int, int]:
    """Extract a title from a chat-completion message.

    Returns ``(title, raw_word_count, truncated, content_source,
    content_chars, reasoning_chars)``. The final answer
    (``message.content``) is tried first. When it yields no title,
    reasoning text is tried as a salvage path: the provider's
    ``reasoning_content`` field, then reasoning left inline in an
    unclosed ``<think>`` block inside content (the shape a
    length-truncated reasoning response takes when reasoning is not
    separated). ``content_source`` records which field produced the
    title ("content" or "reasoning").
    """
    content = getattr(message, "content", None) if message else None
    if not isinstance(content, str):
        content = None
    reasoning = getattr(message, "reasoning_content", None) if message else None
    if not isinstance(reasoning, str):
        reasoning = None
    content_chars = len(content or "")
    reasoning_chars = len(reasoning or "")

    title, raw_word_count, truncated = clean_generated_title(content)
    if title:
        return title, raw_word_count, truncated, "content", content_chars, reasoning_chars

    title, raw_word_count, truncated = _title_from_reasoning_text(reasoning)
    if title:
        return title, raw_word_count, truncated, "reasoning", content_chars, reasoning_chars

    if content:
        think_open = None
        for match in re.finditer(r"<think>", content, re.IGNORECASE):
            think_open = match
        if think_open is not None:
            title, raw_word_count, truncated = _title_from_reasoning_text(
                content[think_open.end():]
            )
            if title:
                return (
                    title,
                    raw_word_count,
                    truncated,
                    "reasoning",
                    content_chars,
                    reasoning_chars,
                )

    # Nothing usable. raw_word_count reflects the content field so
    # the empty-vs-invalid classification stays about the answer.
    _, raw_word_count, _ = clean_generated_title(content)
    return None, raw_word_count, False, None, content_chars, reasoning_chars


def _is_bad_request(exc: Exception) -> bool:
    """True when the provider rejected the request shape (HTTP 400)."""
    return getattr(exc, "status_code", None) == 400 or (
        type(exc).__name__ == "BadRequestError"
    )


_SYSTEM_PROMPT = (
    "Gere um título curto (3 a 6 palavras) para esta conversa, "
    "no mesmo idioma da troca de mensagens abaixo. "
    "Responda apenas com o título, sem aspas, sem markdown, "
    "sem ponto final e sem explicação."
)

_USER_PROMPT_TEMPLATE = (
    "Primeira troca de mensagens:\n"
    "Usuário: {user_message}\n"
    "Assistente: {assistant_message}\n\n"
    "Título (3-6 palavras):"
)


async def _create_title_completion(
    client: AsyncOpenAI,
    model: str,
    user_message: str,
    assistant_message: str,
    max_tokens: int,
    extra_body: dict | None,
):
    """One chat-completions call for titling. Raises on provider errors."""
    kwargs: dict = {}
    if extra_body:
        kwargs["extra_body"] = extra_body
    return await asyncio.wait_for(
        client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": _USER_PROMPT_TEMPLATE.format(
                        user_message=user_message,
                        assistant_message=assistant_message,
                    ),
                },
            ],
            temperature=_TITLE_TEMPERATURE,
            max_tokens=max_tokens,
            stream=False,
            **kwargs,
        ),
        timeout=_TITLE_TIMEOUT_SECONDS,
    )


async def _attempt_title_model(
    model: str,
    user_message: str,
    assistant_message: str,
    client: AsyncOpenAI,
    max_tokens: int,
    extra_body: dict | None,
) -> TitleOutcome:
    """One title attempt at one token budget. Never raises.

    When the provider rejects the thinking-suppression kwarg
    (HTTP 400), the attempt retries once without it — suppression is
    an optimization, never a hard dependency.
    """
    try:
        try:
            completion = await _create_title_completion(
                client, model, user_message, assistant_message,
                max_tokens, extra_body,
            )
        except Exception as exc:
            if extra_body and _is_bad_request(exc):
                logger.warning(
                    "title_generation_extra_body_rejected model=%s "
                    "error_type=%s; retrying without it",
                    model, type(exc).__name__,
                )
                completion = await _create_title_completion(
                    client, model, user_message, assistant_message,
                    max_tokens, None,
                )
            else:
                raise
    except (TimeoutError, asyncio.TimeoutError):
        logger.warning("title_generation_timeout model=%s", model)
        return TitleOutcome(
            title=None,
            reason=TITLE_REASON_CALL_TIMEOUT,
            model=model,
            error_type="TimeoutError",
        )
    except Exception as exc:  # noqa: BLE001 — classified, never raised
        logger.warning(
            "title_generation_call_failed model=%s error_type=%s error=%s",
            model,
            type(exc).__name__,
            str(exc)[:200],
        )
        return TitleOutcome(
            title=None,
            reason=TITLE_REASON_CALL_FAILED,
            model=model,
            error_type=type(exc).__name__,
        )

    choices = getattr(completion, "choices", None) or []
    choice = choices[0] if choices else None
    finish_reason = getattr(choice, "finish_reason", None) if choice else None
    message = getattr(choice, "message", None) if choice else None
    (
        title,
        raw_word_count,
        truncated,
        content_source,
        content_chars,
        reasoning_chars,
    ) = _extract_title(message)

    if title:
        return TitleOutcome(
            title=title,
            reason=TITLE_REASON_GENERATED,
            model=model,
            raw_word_count=raw_word_count,
            truncated=truncated,
            finish_reason=finish_reason,
            content_chars=content_chars,
            reasoning_chars=reasoning_chars,
            content_source=content_source,
        )
    # Nothing usable: distinguish an empty final answer (e.g. the
    # reasoning budget ran out, finish_reason="length") from output
    # that arrived but is not a title (punctuation/markup only).
    reason = (
        TITLE_REASON_EMPTY_RESPONSE
        if raw_word_count == 0
        else TITLE_REASON_INVALID_OUTPUT
    )
    logger.warning(
        "title_generation_unusable model=%s reason=%s finish_reason=%s "
        "raw_word_count=%s content_chars=%s reasoning_chars=%s",
        model,
        reason,
        finish_reason,
        raw_word_count,
        content_chars,
        reasoning_chars,
    )
    return TitleOutcome(
        title=None,
        reason=reason,
        model=model,
        raw_word_count=raw_word_count,
        finish_reason=finish_reason,
        content_chars=content_chars,
        reasoning_chars=reasoning_chars,
    )


async def _call_title_model(
    model: str,
    user_message: str,
    assistant_message: str,
    client: AsyncOpenAI,
) -> TitleOutcome:
    """Title attempts on one model. Never raises.

    First attempt: thinking suppressed, standard budget. When the
    response still ends at finish_reason="length" with no usable
    title — reasoning consumed the budget — one escalation attempt
    runs at the larger budget without suppression. The returned
    outcome carries every attempt's summary for the audit event.
    """
    from dataclasses import replace

    outcome = await _attempt_title_model(
        model, user_message, assistant_message, client,
        _TITLE_MAX_TOKENS, _TITLE_EXTRA_BODY,
    )
    attempts = [outcome.attempt_summary()]
    if outcome.title:
        return replace(outcome, attempts=tuple(attempts))
    if outcome.finish_reason == "length":
        escalated = await _attempt_title_model(
            model, user_message, assistant_message, client,
            _TITLE_ESCALATED_MAX_TOKENS, None,
        )
        attempts.append(escalated.attempt_summary())
        return replace(escalated, attempts=tuple(attempts))
    return replace(outcome, attempts=tuple(attempts))


async def generate_title_outcome(
    user_message: str,
    assistant_message: str,
    client: AsyncOpenAI | None = None,
) -> TitleOutcome:
    """Generate a title, retrying once on the primary model on failure.

    The title model is tried first (cheap, per ADR 043). Any failure —
    call error, timeout, empty or invalid output — retries once on the
    primary model, which the chat path proves in production, so a
    title-model-specific failure cannot silently disable titling.
    Never raises; the returned outcome carries the specific reason.
    """
    openai_client = client or AsyncOpenAI(
        api_key=settings.NVIDIA_API_KEY,
        base_url=settings.NVIDIA_BASE_URL,
    )
    models = [_TITLE_MODEL]
    if _PRIMARY_MODEL and _PRIMARY_MODEL != _TITLE_MODEL:
        models.append(_PRIMARY_MODEL)

    from dataclasses import replace

    outcome = TitleOutcome(title=None, reason=TITLE_REASON_CALL_FAILED)
    all_attempts: list[dict] = []
    for model in models:
        outcome = await _call_title_model(
            model, user_message, assistant_message, openai_client
        )
        all_attempts.extend(outcome.attempts)
        if outcome.title:
            return replace(outcome, attempts=tuple(all_attempts))
    return replace(outcome, attempts=tuple(all_attempts))


async def generate_llm_title(
    user_message: str,
    assistant_message: str,
    client: AsyncOpenAI | None = None,
) -> str | None:
    """Generate a short title from the first exchange using NIM.

    Returns the cleaned title, or ``None`` on any failure so the
    caller can fall back to the provisional title. Never raises.
    Kept as the simple seam over generate_title_outcome().
    """
    outcome = await generate_title_outcome(user_message, assistant_message, client=client)
    return outcome.title


def _word_count(title: str) -> int:
    return len([w for w in title.split() if w])


async def apply_title_after_first_reply(
    *,
    conversation_id: str,
    user_id: str,
    user_message: str,
    assistant_message: str,
    correlation_id: str,
    db: Optional[AsyncSession] = None,
) -> None:
    """Asynchronously generate and persist a title after the first assistant reply.

    This is fire-and-forget: it does not block the chat response. On any
    failure the provisional title remains and no error is surfaced to
    the user.

    If ``db`` is provided it is used directly (useful for testing);
    otherwise a fresh session is opened via ``get_db()``,
    which resolves the current ``DATABASE_URL`` (important when settings are
    patched after module import, e.g. in tests).

    Steps:
    1. Load the conversation row (must exist and belong to user_id).
    2. Skip if the title was already set manually (title_source == 'manual').
    3. Generate an LLM title from the first exchange.
    4. If generation yields a usable title, update title +
       title_source='generated', record credit cost and audit event.
    5. If generation fails, keep the provisional title and audit the
       failure with its specific reason.
    """
    _owns_session = db is None
    if _owns_session:
        # Obtain a session through get_db() so it always connects to the
        # currently-configured DATABASE_URL (settings may be patched after
        # module import, e.g. in tests). Never bind to an import-time engine,
        # which can point at a stale/placeholder URL.
        async for session in get_db():
            await _run_title_flow(session, conversation_id, user_id, user_message,
                                  assistant_message, correlation_id)
            break
    else:
        await _run_title_flow(db, conversation_id, user_id, user_message,
                              assistant_message, correlation_id)


_pending_title_tasks: set[asyncio.Task] = set()


def schedule_title_after_first_reply(**kwargs) -> asyncio.Task:
    """Schedule title generation as a fire-and-forget asyncio task.

    Keeps a strong reference to the task until it completes so it cannot
    be garbage-collected mid-execution. Used by the chat route from inside
    the streaming generator, where Starlette BackgroundTasks added after
    the response has been returned may never run (issue #99).
    """
    task = asyncio.create_task(apply_title_after_first_reply(**kwargs))
    _pending_title_tasks.add(task)
    task.add_done_callback(_pending_title_tasks.discard)
    return task


async def _run_title_flow(
    db: AsyncSession,
    conversation_id: str,
    user_id: str,
    user_message: str,
    assistant_message: str,
    correlation_id: str,
) -> None:
    """Shared logic for apply_title_after_first_reply."""
    try:
        # The chat route schedules this task from inside the
        # streaming generator, before the turn's final commit: on a
        # brand-new conversation the row may not be visible to this
        # session yet. Returning here lost the generated title
        # permanently (CI failure on main after #137 changed turn
        # timing: test_first_reply_generates_title). Retry briefly
        # until the conversation commits.
        conv = None
        for _attempt in range(6):
            result = await db.execute(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.user_id == user_id,
                )
            )
            conv = result.scalar_one_or_none()
            if conv is not None:
                break
            # Release the pooled connection while waiting: leaked
            # fire-and-forget tasks retrying on conversations that
            # never commit (rolled-back test transactions) otherwise
            # hold connections for the whole retry window and starve
            # the pool (full-suite CI failure, 1 failed/353 passed).
            await db.close()
            await asyncio.sleep(0.5)
        if conv is None:
            return

        # Manual titles are never overwritten, and a generated title is
        # final: later turns must not regenerate it (issue #99).
        if conv.title_source in ("manual", "generated"):
            return

        outcome = await generate_title_outcome(user_message, assistant_message)

        if outcome.title:
            model_used = outcome.model or _TITLE_MODEL
            # Record credit cost (small but never free/invisible).
            await _record_title_credit(
                db, conv, user_id, conversation_id, outcome.title,
                correlation_id, model=model_used,
            )
            conv.title = outcome.title
            conv.title_source = "generated"
            conv.title_model = model_used

            # All state changes (title, credit ledger, credit_settled audit,
            # conversation_titled audit) committed atomically in one transaction
            # (DDIA cap. 7: no partial credit state, no lost audit).
            db.add(
                AuditEvent(
                    event_name="conversation_titled",
                    user_id=user_id,
                    conversation_id=conversation_id,
                    correlation_id=correlation_id,
                    status="succeeded",
                    model=model_used,
                    event_metadata={
                        "source": "generated",
                        "word_count": _word_count(outcome.title),
                        "raw_word_count": outcome.raw_word_count,
                        "truncated": outcome.truncated,
                        "fallback_used": model_used != _TITLE_MODEL,
                        "finish_reason": outcome.finish_reason,
                        "content_source": outcome.content_source,
                        "attempts": [dict(a) for a in outcome.attempts],
                    },
                )
            )
            await db.commit()
        else:
            # Generation failed — keep the provisional title and audit
            # the attempt with the specific reason so the failure is
            # diagnosable from the audit panel alone (issue #99).
            metadata = {
                "source": "provisional",
                "reason": outcome.reason,
                "raw_word_count": outcome.raw_word_count,
                "error_type": outcome.error_type,
                "finish_reason": outcome.finish_reason,
                "model_attempted": outcome.model,
                "content_chars": outcome.content_chars,
                "reasoning_chars": outcome.reasoning_chars,
                "attempts": [dict(a) for a in outcome.attempts] or None,
            }
            db.add(
                AuditEvent(
                    event_name="conversation_titled",
                    user_id=user_id,
                    conversation_id=conversation_id,
                    correlation_id=correlation_id,
                    status="failed",
                    model=outcome.model or _TITLE_MODEL,
                    error_message=outcome.reason,
                    event_metadata={k: v for k, v in metadata.items() if v is not None},
                )
            )
            await db.commit()
    except Exception:
        # Never let title generation break the conversation, but
        # never swallow it silently either (CI main-red diagnosis).
        logger.exception("title_generation_flow_failed")
        try:
            await db.rollback()
        except Exception:  # noqa: S110 — rollback failure is non-fatal
            pass


async def _record_title_credit(
    db: AsyncSession,
    conv: Conversation,
    user_id: str,
    conversation_id: str,
    title: str,
    correlation_id: str,
    model: str = _TITLE_MODEL,
) -> None:
    """Record title generation cost in the credit ledger.

    Creates a CreditAccount if one does not exist (lazy creation), then
    reserves and settles the small title-generation cost atomically.
    ``model`` is the model that actually produced the title (the title
    model, or the primary model when the fallback path was used).
    """
    from sqlalchemy import select

    # Ensure a credit account exists for the user.
    result = await db.execute(
        select(CreditAccount).where(CreditAccount.user_id == user_id)
    )
    account = result.scalar_one_or_none()
    if account is None:
        account = CreditAccount(
            user_id=user_id,
            balance_cents=0,
            cap_cents=settings.CREDIT_DEFAULT_CAP_CENTS,
        )
        db.add(account)
        await db.flush()

    # Small fixed cost for title generation (a few tokens on the cheap model).
    # Always deduct and record — title generation is never free/invisible,
    # but we don't block on it (unlike chat turns which enforce the cap).
    cost_cents = 1  # ~0.01 USD — small, never zero/invisible

    import uuid

    idempotency_key = f"title:{conversation_id}:{uuid.uuid4().hex}"
    account.balance_cents -= cost_cents
    db.add(
        CreditLedgerEntry(
            account_id=str(account.id),
            user_id=user_id,
            conversation_id=conversation_id,
            amount_cents=-cost_cents,
            balance_after_cents=account.balance_cents,
            idempotency_key=idempotency_key,
            description="conversation title generation",
            entry_metadata={
                "task": "title_generation",
                "model": model,
                "title": title,
            },
        )
    )
    db.add(
        AuditEvent(
            event_name="credit_settled",
            user_id=user_id,
            conversation_id=conversation_id,
            correlation_id=correlation_id,
            status="succeeded",
            cost_cents=cost_cents,
            model=model,
            event_metadata={"task": "title_generation"},
        )
    )
