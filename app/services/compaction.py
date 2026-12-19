"""Auto-compaction: hybrid preserve+summarize (issue #12, ADR 005/016).

When the estimated context reaches the configured trigger (80% of
the model window by default), older messages are folded into a
snapshot: critical facts preserved verbatim (decisions, names,
numbers, constraints, sources, pending items, preferences) plus a
rolling summary. Original messages are never deleted — the snapshot
is a derived layer with provenance (interval + preserved facts), and
the LLM context becomes snapshot + messages after the interval.

The summarizer is asked for two sections (FATOS PRESERVADOS / RESUMO);
URLs are also extracted deterministically from the source messages
and unioned into the preserved facts, so sources survive verbatim
even if the model drops them.

Every run is audited: ``compaction_started`` before the summarizer
call and ``compaction_completed`` after it (status failed on error,
with the turn continuing on the uncompacted context). Summarization
tokens are returned to the caller so the turn settles them like any
other inference cost.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from dataclasses import dataclass

from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.db.models import AuditEvent, CompactionSnapshot, Message

logger = logging.getLogger(__name__)

_IMAGE_TOKEN_ESTIMATE = 1024
_PER_MESSAGE_CHAR_CAP = 4000
_TOTAL_INPUT_CHAR_CAP = 400_000
_SUMMARY_MAX_TOKENS = 4096
_SUMMARY_TIMEOUT_SECONDS = 120.0

_URL_RE = re.compile(r"https?://[^\s)>\]\"']+")
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_THINK_UNCLOSED_RE = re.compile(r"<think>.*$", re.DOTALL | re.IGNORECASE)

_SYSTEM_PROMPT = (
    "Você compacta o histórico de uma conversa para liberar contexto, "
    "sem perder informações críticas. Responda exatamente neste formato:\n\n"
    "FATOS PRESERVADOS:\n"
    "- <um fato por linha, copiado literalmente da conversa: decisões, "
    "nomes, números, restrições, fontes/URLs, itens pendentes e "
    "preferências do usuário>\n\n"
    "RESUMO:\n"
    "<resumo contínuo e fiel do restante da conversa, em português, "
    "preservando o fio dos assuntos e o estado atual da conversa>\n\n"
    "Não invente fatos. Se não houver fatos a preservar, escreva "
    "'- nenhum' na seção de fatos."
)


@dataclass(frozen=True)
class CompactionResult:
    """Outcome of a maybe_compact call."""

    messages: list[dict]
    tokens_used: int
    compacted: bool


def estimate_tokens(messages: list[dict]) -> int:
    """Rough context size: ~4 chars/token, fixed cost per image."""
    total = 0
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            total += math.ceil(len(content) / 4)
        elif isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "image_url":
                    total += _IMAGE_TOKEN_ESTIMATE
                elif block.get("type") == "text":
                    total += math.ceil(len(str(block.get("text") or "")) / 4)
    return total


def _row_text(row: Message) -> str:
    return "\n".join(
        part.content
        for part in (row.parts or [])
        if part.type == "text" and part.content
    )


def _row_to_llm(row: Message) -> dict:
    """LLM-shape message, mirroring chat._load_messages conversion."""
    parts = list(row.parts or [])
    text = _row_text(row)
    images = [p.content for p in parts if p.type == "image" and p.content]
    if images:
        blocks: list[dict] = []
        if text:
            blocks.append({"type": "text", "text": text})
        for data_url in images:
            blocks.append({"type": "image_url", "image_url": {"url": data_url}})
        return {"role": row.role, "content": blocks}
    return {"role": row.role, "content": text}


def _context_block(snapshot: CompactionSnapshot) -> dict:
    facts = []
    if isinstance(snapshot.preserved_facts, dict):
        facts = list(snapshot.preserved_facts.get("facts") or [])
    lines = [
        "Contexto compactado da conversa anterior "
        f"(snapshot {snapshot.snapshot_number}). Use estes fatos e o "
        "resumo como memória da conversa; as mensagens originais "
        "continuam existindo fora deste contexto."
    ]
    if facts:
        lines.append("Fatos preservados:")
        lines.extend(f"- {fact}" for fact in facts)
    if snapshot.compacted_summary:
        lines.append("Resumo:")
        lines.append(snapshot.compacted_summary)
    return {"role": "system", "content": "\n".join(lines)}


async def _latest_snapshot(
    db: AsyncSession, conversation_id: str
) -> CompactionSnapshot | None:
    result = await db.execute(
        select(CompactionSnapshot)
        .where(CompactionSnapshot.conversation_id == conversation_id)
        .order_by(CompactionSnapshot.snapshot_number.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _visible_rows(db: AsyncSession, conversation_id: str) -> list[Message]:
    result = await db.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.superseded.is_(False),
        )
        .order_by(Message.order_number)
        .options(selectinload(Message.parts))
    )
    return list(result.scalars().all())


def _tail_rows(
    rows: list[Message], snapshot: CompactionSnapshot | None
) -> list[Message]:
    """Rows after the snapshot interval (all rows when no snapshot)."""
    if snapshot is None or not snapshot.interval_end_message_id:
        return rows
    end_id = str(snapshot.interval_end_message_id)
    for index, row in enumerate(rows):
        if str(row.id) == end_id:
            return rows[index + 1 :]
    # Interval end not visible (e.g. superseded after compaction):
    # fall back to the full history rather than losing context.
    return rows


def _audit(
    db: AsyncSession,
    event_name: str,
    *,
    user_id: str,
    conversation_id: str,
    correlation_id: str | None,
    status: str = "succeeded",
    error_message: str | None = None,
    tokens_used: int | None = None,
    model: str | None = None,
    latency_ms: int | None = None,
    metadata: dict | None = None,
) -> None:
    db.add(
        AuditEvent(
            event_name=event_name,
            user_id=user_id,
            conversation_id=conversation_id,
            correlation_id=correlation_id or "",
            status=status,
            error_message=error_message,
            tokens_used=tokens_used,
            model=model,
            latency_ms=latency_ms,
            event_metadata=metadata,
        )
    )


def _render_for_summary(
    snapshot: CompactionSnapshot | None, rows: list[Message]
) -> str:
    chunks: list[str] = []
    if snapshot is not None:
        chunks.append(
            "Snapshot anterior (incorpore e atualize):\n"
            + _context_block(snapshot)["content"]
        )
    for row in rows:
        text = _row_text(row)
        if any(p.type == "image" for p in (row.parts or [])):
            text = (text + "\n[imagem enviada]").strip()
        if any(p.type == "document" for p in (row.parts or [])):
            doc_names = [
                str(p.content or "documento.pdf")
                for p in (row.parts or [])
                if p.type == "document"
            ]
            text = (text + f"\n[PDF enviado: {', '.join(doc_names)}]").strip()
        if len(text) > _PER_MESSAGE_CHAR_CAP:
            text = text[:_PER_MESSAGE_CHAR_CAP] + "… [truncado]"
        label = "Usuário" if row.role == "user" else "Assistente"
        chunks.append(f"{label}: {text}")
    rendered = "\n\n".join(chunks)
    if len(rendered) > _TOTAL_INPUT_CHAR_CAP:
        rendered = rendered[:_TOTAL_INPUT_CHAR_CAP] + "\n… [truncado]"
    return rendered


def _parse_summary(raw: str) -> tuple[list[str], str]:
    """Split the summarizer output into (facts, summary)."""
    text = _THINK_UNCLOSED_RE.sub("", _THINK_BLOCK_RE.sub("", raw or ""))
    facts: list[str] = []
    summary = text.strip()
    match = re.search(r"RESUMO\s*:", text, re.IGNORECASE)
    if match:
        summary = text[match.end() :].strip()
        facts_section = text[: match.start()]
    else:
        facts_section = ""
    facts_match = re.search(
        r"FATOS PRESERVADOS\s*:(.*)", facts_section, re.IGNORECASE | re.DOTALL
    )
    if facts_match:
        for line in facts_match.group(1).splitlines():
            cleaned = line.strip().lstrip("-*•").strip()
            if cleaned and cleaned.lower() != "nenhum":
                facts.append(cleaned)
    return facts, summary


def _extract_urls(rows: list[Message]) -> list[str]:
    urls: list[str] = []
    for row in rows:
        for url in _URL_RE.findall(_row_text(row)):
            # Sentence punctuation glued to the URL is not part of it.
            url = url.rstrip(".,;:!?")
            if url and url not in urls:
                urls.append(url)
    return urls


async def _summarize(
    rendered: str, client: AsyncOpenAI | None = None
) -> tuple[list[str], str, int]:
    """One summarizer call. Returns (facts, summary, tokens_used)."""
    openai_client = client or AsyncOpenAI(
        api_key=settings.NVIDIA_API_KEY,
        base_url=settings.NVIDIA_BASE_URL,
    )
    completion = await asyncio.wait_for(
        openai_client.chat.completions.create(
            model=settings.NVIDIA_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": rendered},
            ],
            temperature=0.2,
            max_tokens=_SUMMARY_MAX_TOKENS,
            stream=False,
        ),
        timeout=_SUMMARY_TIMEOUT_SECONDS,
    )
    raw = ""
    if completion.choices:
        raw = completion.choices[0].message.content or ""
    facts, summary = _parse_summary(raw)
    usage = getattr(completion, "usage", None)
    tokens = getattr(usage, "total_tokens", None) if usage else None
    if not tokens:
        tokens = estimate_tokens(
            [{"content": rendered}, {"content": raw}]
        )
    return facts, summary, int(tokens)


async def maybe_compact(
    db: AsyncSession,
    *,
    conversation_id: str,
    user_id: str,
    correlation_id: str | None = None,
    client: AsyncOpenAI | None = None,
) -> CompactionResult:
    """Return the LLM context for this turn, compacting if triggered.

    Below the trigger this is a pass-through: snapshot block (when a
    snapshot exists) plus the tail rows. At/above the trigger, the
    oldest tail rows beyond the keep-recent window are folded into a
    new snapshot. Summarizer failures audit a failed completion and
    fall back to the uncompacted context — compaction must never
    break the turn.
    """
    rows = await _visible_rows(db, conversation_id)
    snapshot = await _latest_snapshot(db, conversation_id)
    tail = _tail_rows(rows, snapshot)
    context = ([_context_block(snapshot)] if snapshot else []) + [
        _row_to_llm(row) for row in tail
    ]

    trigger = int(
        settings.COMPACTION_CONTEXT_WINDOW_TOKENS
        * settings.COMPACTION_TRIGGER_RATIO
    )
    keep_recent = max(2, settings.COMPACTION_KEEP_RECENT_MESSAGES)
    tokens_before = estimate_tokens(context)
    if tokens_before < trigger or len(tail) <= keep_recent:
        return CompactionResult(messages=context, tokens_used=0, compacted=False)

    to_compact = tail[:-keep_recent]
    kept = tail[-keep_recent:]
    _audit(
        db,
        "compaction_started",
        user_id=user_id,
        conversation_id=conversation_id,
        correlation_id=correlation_id,
        metadata={
            "tokens_before": tokens_before,
            "messages_before": len(context),
            "trigger_tokens": trigger,
        },
    )
    await db.commit()

    summarize_started = time.perf_counter()
    try:
        rendered = _render_for_summary(snapshot, to_compact)
        facts, summary, tokens_used = await _summarize(rendered, client=client)
        if not summary:
            raise ValueError("summarizer returned an empty summary")
    except asyncio.CancelledError:
        _audit(
            db,
            "compaction_completed",
            user_id=user_id,
            conversation_id=conversation_id,
            correlation_id=correlation_id,
            status="failed",
            error_message="compaction cancelled",
            latency_ms=int((time.perf_counter() - summarize_started) * 1000),
            metadata={"tokens_before": tokens_before},
        )
        await asyncio.shield(db.commit())
        raise
    except Exception as exc:  # compaction must never break the turn
        logger.warning(
            "compaction_failed conversation=%s error_type=%s",
            conversation_id,
            type(exc).__name__,
        )
        _audit(
            db,
            "compaction_completed",
            user_id=user_id,
            conversation_id=conversation_id,
            correlation_id=correlation_id,
            status="failed",
            error_message=f"compaction failed: {type(exc).__name__}",
            latency_ms=int((time.perf_counter() - summarize_started) * 1000),
            metadata={"tokens_before": tokens_before},
        )
        await db.commit()
        return CompactionResult(messages=context, tokens_used=0, compacted=False)

    urls = _extract_urls(to_compact)
    for url in urls:
        if not any(url in fact for fact in facts):
            facts.append(f"Fonte: {url}")

    new_snapshot = CompactionSnapshot(
        conversation_id=conversation_id,
        snapshot_number=(snapshot.snapshot_number + 1) if snapshot else 1,
        compacted_summary=summary,
        preserved_facts={"facts": facts, "urls": urls},
        interval_start_message_id=(
            str(snapshot.interval_start_message_id)
            if snapshot and snapshot.interval_start_message_id
            else str(to_compact[0].id)
        ),
        interval_end_message_id=str(to_compact[-1].id),
        tokens_before=tokens_before,
        tokens_after=0,  # filled below, once the new context is built
        messages_before=len(context),
        messages_after=0,
        trigger_reason=(
            f"estimated context {tokens_before} tokens >= trigger {trigger}"
        ),
    )
    new_context = [_context_block(new_snapshot)] + [
        _row_to_llm(row) for row in kept
    ]
    new_snapshot.tokens_after = estimate_tokens(new_context)
    new_snapshot.messages_after = len(new_context)
    db.add(new_snapshot)
    await db.flush()
    _audit(
        db,
        "compaction_completed",
        user_id=user_id,
        conversation_id=conversation_id,
        correlation_id=correlation_id,
        tokens_used=tokens_used,
        model=settings.NVIDIA_MODEL,
        latency_ms=int((time.perf_counter() - summarize_started) * 1000),
        metadata={
            "snapshot_number": new_snapshot.snapshot_number,
            "snapshot_id": str(new_snapshot.id),
            "interval_start_message_id": new_snapshot.interval_start_message_id,
            "interval_end_message_id": new_snapshot.interval_end_message_id,
            "tokens_before": tokens_before,
            "tokens_after": new_snapshot.tokens_after,
            "messages_before": len(context),
            "messages_after": len(new_context),
            "preserved_facts": len(facts),
        },
    )
    await db.commit()
    return CompactionResult(
        messages=new_context, tokens_used=tokens_used, compacted=True
    )
