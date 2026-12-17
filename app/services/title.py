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

Audit events:
- conversation_titled: conversation_id, source, model, tokens, correlation_id
- conversation_renamed: conversation_id, actor_user_id, correlation_id

Sources:
- Issue #67 (M5-15): auto-title conversations from the first message
- AI Engineering cap. 9: cost/latency as quality criteria
- DDIA cap. 7: credit ledger transactional invariants
"""

from __future__ import annotations

import asyncio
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

_TITLE_MODEL = settings.NVIDIA_TITLE_MODEL
_TITLE_MAX_TOKENS = 40  # hard cap on title generation tokens
_TITLE_TEMPERATURE = 0.3
_TITLE_TIMEOUT_SECONDS = 15.0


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


_SYSTEM_PROMPT = (
    "Gere um título curto (3 a 6 palavras) para esta conversa, "
    "no mesmo idioma da troca de mensagens abaixo. "
    "Responda apenas com o título, sem aspas, sem explicação."
)

_USER_PROMPT_TEMPLATE = (
    "Primeira troca de mensagens:\n"
    "Usuário: {user_message}\n"
    "Assistente: {assistant_message}\n\n"
    "Título (3-6 palavras):"
)


async def generate_llm_title(
    user_message: str,
    assistant_message: str,
    client: AsyncOpenAI | None = None,
) -> str | None:
    """Generate a 3-6 word title from the first exchange using NIM.

    Returns ``None`` on any failure (timeout, error, empty result) so
    the caller can fall back to the provisional title.

    Never raises — failures are swallowed and surfaced as ``None``.
    """
    openai_client = client or AsyncOpenAI(
        api_key=settings.NVIDIA_API_KEY,
        base_url=settings.NVIDIA_BASE_URL,
    )
    try:
        completion = await asyncio.wait_for(
            openai_client.chat.completions.create(
                model=_TITLE_MODEL,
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
                max_tokens=_TITLE_MAX_TOKENS,
                stream=False,
            ),
            timeout=_TITLE_TIMEOUT_SECONDS,
        )
        content = (completion.choices[0].message.content or "").strip()
        # Remove surrounding quotes if present
        content = content.strip('"').strip("'").strip()
        return content or None
    except Exception:
        return None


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
    4. If generation succeeds and yields 3-6 words, update title +
       title_source='generated', record credit cost and audit event.
    5. If generation fails, keep the provisional title and audit the
       failure as a titled event with source='provisional'.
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
        result = await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )
        conv = result.scalar_one_or_none()
        if conv is None:
            return

        # Manual titles are never overwritten, and a generated title is
        # final: later turns must not regenerate it (issue #99).
        if conv.title_source in ("manual", "generated"):
            return

        generated = await generate_llm_title(user_message, assistant_message)

        if generated and 3 <= _word_count(generated) <= 6:
            # Record credit cost (small but never free/invisible).
            await _record_title_credit(
                db, conv, user_id, conversation_id, generated, correlation_id
            )
            conv.title = generated
            conv.title_source = "generated"
            conv.title_model = _TITLE_MODEL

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
                    model=_TITLE_MODEL,
                    event_metadata={
                        "source": "generated",
                        "word_count": _word_count(generated),
                    },
                )
            )
            await db.commit()
        else:
            # Generation failed or produced invalid length — keep
            # provisional title. Audit the attempt as failed.
            db.add(
                AuditEvent(
                    event_name="conversation_titled",
                    user_id=user_id,
                    conversation_id=conversation_id,
                    correlation_id=correlation_id,
                    status="failed",
                    model=_TITLE_MODEL,
                    error_message="title_generation_failed_or_invalid",
                    event_metadata={"source": "provisional"},
                )
            )
            await db.commit()
    except Exception:
        # Never let title generation break the conversation.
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
) -> None:
    """Record title generation cost in the credit ledger.

    Creates a CreditAccount if one does not exist (lazy creation), then
    reserves and settles the small title-generation cost atomically.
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
            cap_cents=10000,  # 100.00 USD default cap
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
                "model": _TITLE_MODEL,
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
            model=_TITLE_MODEL,
            event_metadata={"task": "title_generation"},
        )
    )
