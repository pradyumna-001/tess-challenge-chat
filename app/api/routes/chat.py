"""Chat routes: streaming conversation endpoints.

``POST /chat/{conversation_id}/message``  — send a message, receive a
**real-time** SSE stream (``token`` deltas as they arrive from the LLM, then
``done``, or ``error`` on failure).
``GET  /chat/{conversation_id}/stream``  — SSE replay of a conversation's
persisted messages (history), so a client can reconnect after a restart.

Requires authentication (M2-03). ``conversation_id`` may be ``new`` to
create a fresh conversation for the current user.

The assistant response is generated with NVIDIA NIM ``stream=True`` and each
delta is yielded to the client immediately (time-to-first-token << full
generation time). The full response is persisted **before** yielding ``done``,
so a turn is durable even if the client disconnects mid-stream.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_manager
from app.core.config import settings
from app.db.models import (
    AuditEvent,
    Conversation,
    Message,
    MessagePart,
    ToolCall,
)
from app.db.session import get_db
from app.graph.checkpointer import build_state
from app.graph.nodes import TOOLS, VISION_SYSTEM_PROMPT, llm_stream, tool_execute
from app.graph.state import AgentState
from app.services import credits
from app.services.images import (
    ImageValidationError,
    ValidatedImage,
    validate_image_data_url,
)
from app.services.title import provisional_title, schedule_title_after_first_reply

router = APIRouter(prefix="/chat", tags=["chat"])

# SSE chunk header / cache controls so proxies do not buffer the stream.
_SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
}


class ImageIn(BaseModel):
    data_url: str
    filename: str | None = None


class MessageIn(BaseModel):
    # content stays a required field (it may be "" for an image-only
    # message; the route rejects empty text with no image).
    content: str
    image: ImageIn | None = None


# Sent as the text of an image-only message so the turn (and its history
# replay) always carries a legible request next to the image.
DEFAULT_IMAGE_PROMPT = "Descreva o que é visível nesta imagem."


class ConversationOut(BaseModel):
    id: str
    title: str | None = None


async def _ensure_conversation(
    db: AsyncSession, user_id: str, conversation_id: str, provisional_title: str | None = None
) -> str:
    """Return an existing conversation id, or create one when ``new``.

    When creating, sets a provisional title derived from the first user
    message so the list never shows "Conversa sem título" after the first
    exchange (issue #67, M5-15).

    Locks the conversation row (``FOR UPDATE``) for the duration of the
    transaction so concurrent messages to the same conversation serialize and
    each gets a unique, monotonic ``order_number`` (no race on the unique
    ``(conversation_id, order_number)`` constraint).
    """
    if conversation_id == "new":
        conv = Conversation(
            user_id=user_id,
            title=provisional_title,
            title_source="provisional",
        )
        db.add(conv)
        await db.flush()
        return str(conv.id)
    result = await db.execute(
        select(Conversation)
        .where(Conversation.id == conversation_id)
        .with_for_update()  # serialize concurrent writes to one conversation
    )
    conv = result.scalar_one_or_none()
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="conversation not found"
        )
    if str(conv.user_id) != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="not your conversation"
        )
    # Pre-created conversations (POST /conversations, the UI flow) arrive
    # here with title=None. Set the provisional title on the first message
    # so the list never shows "Conversa sem título" (issue #99). Manual
    # titles are never touched.
    if provisional_title and conv.title is None and conv.title_source != "manual":
        conv.title = provisional_title
        conv.title_source = "provisional"
    return str(conv.id)


async def _next_order(db: AsyncSession, conversation_id: str) -> int:
    result = await db.execute(
        select(func.coalesce(func.max(Message.order_number), 0) + 1).where(
            Message.conversation_id == conversation_id
        )
    )
    return int(result.scalar_one() or 1)


async def _save_message(
    db: AsyncSession,
    conversation_id: str,
    role: str,
    content: str,
    image: ValidatedImage | None = None,
) -> Message:
    order = await _next_order(db, conversation_id)
    msg = Message(
        conversation_id=conversation_id,
        role=role,
        order_number=order,
    )
    # Content lives in MessagePart (text part), not on Message itself
    # (see app/db/models.py). Cascade saves the parts with the message.
    # An image turn adds an "image" part holding the validated data URL,
    # so history replay can render it and follow-up turns can re-send it
    # to the vision model.
    parts = [MessagePart(type="text", content=content, order_index=0)]
    if image is not None:
        parts.append(
            MessagePart(
                type="image",
                content=image.data_url,
                content_json={
                    "content_type": image.content_type,
                    "size_bytes": image.size_bytes,
                    "filename": image.filename,
                },
                order_index=1,
            )
        )
    msg.parts = parts
    db.add(msg)
    await db.flush()
    return msg


async def _save_tool_call(
    db: AsyncSession,
    conversation_id: str,
    tool_result: dict[str, Any],
    message_id: str | None = None,
) -> None:
    """Persist a tool call + result for audit reconstruction (ADR 014)."""
    db.add(
        ToolCall(
            conversation_id=conversation_id,
            message_id=message_id,
            tool_name=tool_result.get("tool_name", "unknown"),
            arguments={},
            result={
                "content": tool_result.get("content"),
                "source_url": tool_result.get("source_url"),
                "title": tool_result.get("title"),
            },
            status="failed" if tool_result.get("error") else "succeeded",
            error_message=tool_result.get("error"),
        )
    )


async def _load_messages(
    db: AsyncSession, conversation_id: str, *, for_replay: bool = False
) -> list[dict[str, Any]]:
    """Load persisted messages for the LLM or for the history replay.

    LLM shape: ``content`` is a string for text-only messages and an
    OpenAI content-block list (text + ``image_url``) when the message
    carries an image part, so vision turns see the image again.
    Replay shape: ``{role, content, image}`` with the first image data
    URL (or None), which is what the frontend renders.
    """
    result = await db.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.order_number)
        .options(selectinload(Message.parts))
    )
    messages = []
    for m in result.scalars().all():
        parts = list(m.parts or [])
        # Content lives in MessagePart parts; join text parts for replay.
        text = "\n".join(
            p.content for p in parts if p.type == "text" and p.content
        )
        images = [p.content for p in parts if p.type == "image" and p.content]
        if for_replay:
            messages.append(
                {
                    "role": m.role,
                    "content": text,
                    "image": images[0] if images else None,
                }
            )
        elif images:
            blocks: list[dict[str, Any]] = []
            if text:
                blocks.append({"type": "text", "text": text})
            for data_url in images:
                blocks.append(
                    {"type": "image_url", "image_url": {"url": data_url}}
                )
            messages.append({"role": m.role, "content": blocks})
        else:
            messages.append({"role": m.role, "content": text})
    return messages


def _sse(event: str, data: Any) -> str:
    payload = data if isinstance(data, str) else json.dumps(data)
    return f"event: {event}\ndata: {payload}\n\n"


async def _audit(
    db: AsyncSession,
    event_name: str,
    conversation_id: str | None,
    user_id: str,
    correlation_id: str | None,
    status_value: str = "succeeded",
    error_message: str | None = None,
    tokens_used: int | None = None,
    tool_name: str | None = None,
    cost_cents: int | None = None,
    model: str | None = None,
    event_metadata: dict[str, Any] | None = None,
):
    """Append an audit event (append-only ledger, M2-04 taxonomy)."""
    db.add(
        AuditEvent(
            event_name=event_name,
            user_id=user_id,
            conversation_id=conversation_id,
            correlation_id=correlation_id or "",
            status=status_value,
            error_message=error_message,
            tokens_used=tokens_used,
            tool_name=tool_name,
            cost_cents=cost_cents,
            model=model,
            event_metadata=event_metadata,
        )
    )


@router.post("/{conversation_id}/message")
async def send_message(
    conversation_id: str,
    body: MessageIn,
    request: Request,
    current_user = Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
):
    """Send a message and receive a real-time streaming SSE response."""
    correlation_id = getattr(request.state, "correlation_id", None)
    # Server-generated per-turn key for credit reserve/settle idempotency
    # (ADR 013). The correlation ID is client-suppliable via header, so it
    # must never double as the idempotency key: replaying it would reuse
    # a prior turn's settlement and make the new turn free.
    turn_key = uuid.uuid4().hex
    user_id = str(current_user.id)
    is_new = conversation_id == "new"

    # Validate the attached image before touching the conversation, so a
    # rejected image fails legibly (400) without persisting a broken turn.
    # The rejection is still audited as a failed image_analyzed.
    image: ValidatedImage | None = None
    if body.image is not None:
        try:
            image = validate_image_data_url(
                body.image.data_url, filename=body.image.filename
            )
        except ImageValidationError as exc:
            await _audit(
                db,
                "image_analyzed",
                None if is_new else conversation_id,
                user_id,
                correlation_id,
                status_value="failed",
                error_message=str(exc),
            )
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc

    # Named message_content, not content: the nested event_stream uses
    # its own local `content` for tool results, and a same-named outer
    # variable would be shadowed into an UnboundLocalError there.
    message_content = body.content.strip()
    if not message_content and image is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Mensagem vazia. Escreva algo ou anexe uma imagem.",
        )
    if not message_content:
        message_content = DEFAULT_IMAGE_PROMPT

    # Provisional title derived from the user message, set immediately so
    # the list never shows "Conversa sem título" (issue #67, M5-15).
    # Computed for every send: _ensure_conversation applies it only when
    # the conversation still has no title, which covers conversations
    # pre-created via POST /conversations (the UI flow, issue #99).
    prov_title = provisional_title(message_content)

    conv_id = await _ensure_conversation(db, user_id, conversation_id, prov_title)

    # Persist the user's message before generation (never lost on failure).
    await _save_message(db, conv_id, "user", message_content, image=image)

    # Audit: new conversation + user message sent.
    if is_new:
        await _audit(db, "conversation_created", conv_id, user_id, correlation_id)
    await _audit(db, "message_sent", conv_id, user_id, correlation_id)
    await db.commit()

    # Load history and build graph state.
    history = await _load_messages(db, conv_id)

    # First exchange = history holds at most the user message just saved.
    # This (not conversation_id == "new") is the titling trigger: the UI
    # pre-creates conversations, so the "new" path never happens in
    # practice and auto-title never fired (issue #99).
    is_first_exchange = len(history) <= 1
    # A turn is a vision turn when it carries an image now or the history
    # already holds one (follow-ups about the image must reach a VLM too).
    has_image = image is not None or any(
        isinstance(m.get("content"), list) for m in history
    )
    turn_model = settings.NVIDIA_VISION_MODEL if has_image else settings.NVIDIA_MODEL

    state: AgentState = build_state(
        conversation_id=conv_id,
        user_id=user_id,
        correlation_id=correlation_id or "",
        messages=history,
        # On vision turns the persisted history already carries the text +
        # image blocks; appending the text again would duplicate it.
        user_message=None if has_image else message_content,
    )

    async def event_stream() -> AsyncGenerator[str, None]:
        start = time.perf_counter()
        full_response = ""
        error: str | None = None
        total_tokens = 0

        # Credit cap gate (ADR 013): reserve before any provider call.
        # A refused reserve blocks the turn with a legible SSE error and
        # a credit_cap_reached audit event; the user message stays saved.
        reserve = await credits.reserve_for_turn(
            db,
            user_id=user_id,
            conversation_id=conv_id,
            correlation_id=correlation_id or turn_key,
            turn_key=turn_key,
        )
        if not reserve.ok:
            await _audit(
                db,
                "message_completed",
                conv_id,
                user_id,
                correlation_id,
                status_value="failed",
                error_message="credit_cap_reached",
            )
            if has_image:
                await _audit(
                    db,
                    "image_analyzed",
                    conv_id,
                    user_id,
                    correlation_id,
                    status_value="failed",
                    error_message="credit_cap_reached",
                    model=turn_model,
                )
            await db.commit()
            yield _sse(
                "error",
                {
                    "message": (
                        "Limite de créditos atingido para esta conta. "
                        "Sua mensagem foi registrada, mas a geração foi "
                        "bloqueada antes de chamar o modelo."
                    )
                },
            )
            return

        try:
            # First LLM pass: stream tokens and collect any tool_calls the
            # LLM requests (M3 tool loop).
            tool_calls: list[dict[str, Any]] = []
            # Vision turns run on the VLM with the vision prompt and no
            # tools: the image is the subject of the turn, and mixing
            # tool calls into an image analysis would blur its audit.
            async for delta, accumulated, calls in llm_stream(
                state,
                tools=None if has_image else TOOLS,
                model=turn_model,
                system_prompt=VISION_SYSTEM_PROMPT if has_image else None,
            ):
                full_response = accumulated
                tool_calls = calls or []
                yield _sse("token", delta)
                await asyncio.sleep(0)
            total_tokens += state.get("tokens_used") or 0
            state["tokens_used"] = None

            # If the LLM requested tools, execute them and feed results back
            # for a final answer pass (single tool round-trip in M3).
            if tool_calls and not error:
                state["tool_calls"] = tool_calls

                # Audit: tool_call_started for each requested tool before
                # execution, so the lifecycle (started → succeeded/failed) is
                # fully reconstructed from audit events.
                for tr in state["tool_calls"]:
                    await _audit(
                        db,
                        "tool_call_started",
                        conv_id,
                        user_id,
                        correlation_id,
                        status_value="succeeded",
                        tool_name=tr.get("function", {}).get("name", "unknown"),
                    )
                await db.commit()

                executed = await tool_execute(state)
                tool_results = executed.get("tool_results") or []

                # Persist tool call + result records for audit reconstruction.
                for tr in tool_results:
                    await _save_tool_call(db, conv_id, tr)
                    await _audit(
                        db,
                        "tool_call_succeeded" if not tr.get("error") else "tool_call_failed",
                        conv_id,
                        user_id,
                        correlation_id,
                        status_value="failed" if tr.get("error") else "succeeded",
                        error_message=tr.get("error"),
                        tool_name=tr.get("tool_name"),
                    )
                await db.commit()

                # OpenAI tool-calling contract: the assistant message that
                # requested the tools (carrying the tool_calls collected in
                # the first pass), then one tool message per result, each
                # with tool_call_id matching the call it answers. A tool
                # error goes in as the content of its own tool message,
                # never as a loose message.
                state["messages"].append(
                    {
                        "role": "assistant",
                        "content": full_response or None,
                        "tool_calls": [
                            {
                                "id": tc.get("id"),
                                "type": "function",
                                "function": {
                                    "name": (tc.get("function") or {}).get(
                                        "name", "unknown"
                                    ),
                                    "arguments": (tc.get("function") or {}).get(
                                        "arguments", "{}"
                                    ),
                                },
                            }
                            for tc in tool_calls
                        ],
                    }
                )
                for tr in tool_results:
                    content = tr.get("content") or ""
                    if tr.get("error"):
                        content = f"[tool error: {tr['error']}]"
                    state["messages"].append(
                        {
                            "role": "tool",
                            "tool_call_id": tr.get("tool_call_id"),
                            "content": content,
                        }
                    )
                state["user_message"] = None

                # Second LLM pass: incorporate tool results into the final
                # answer, streaming tokens as they arrive. No tools here — the
                # model must answer with text (citing the sources), not request
                # another tool call.
                async for delta, accumulated, _calls in llm_stream(state):
                    full_response = accumulated
                    yield _sse("token", delta)
                    await asyncio.sleep(0)
                total_tokens += state.get("tokens_used") or 0
        except Exception as exc:  # surface as SSE error
            error = f"stream failed: {exc}"

        # Persist the assistant message + audit completion before `done` so
        # the turn is durable even if the client disconnects mid-stream.
        if full_response and not error:
            await _save_message(db, conv_id, "assistant", full_response)

            # After the FIRST assistant reply, schedule title generation so
            # it never blocks or delays the reply. The scheduler keeps a
            # strong reference to the task (issue #67, M5-15). Scheduling
            # via BackgroundTasks from inside this streaming generator was
            # unreliable: the task was added after the StreamingResponse
            # had already been returned (issue #99).
            if is_first_exchange:
                schedule_title_after_first_reply(
                    conversation_id=conv_id,
                    user_id=user_id,
                    user_message=message_content,
                    assistant_message=full_response,
                    correlation_id=correlation_id or "",
                )
        state["tokens_used"] = total_tokens or None

        # Settle the reserve against real provider usage (ADR 013).
        # Idempotent per turn; a settle failure is audited, never hidden,
        # and does not lose the persisted reply above.
        try:
            await credits.settle_turn(
                db,
                user_id=user_id,
                conversation_id=conv_id,
                correlation_id=correlation_id or turn_key,
                turn_key=turn_key,
                tokens_used=total_tokens or None,
                model=turn_model,
                tool_names=[
                    tr.get("tool_name")
                    for tr in (state.get("tool_results") or [])
                    if tr.get("tool_name")
                ],
                stream_error=bool(error),
            )
        except Exception as exc:  # noqa: BLE001 - audited below
            await db.rollback()
            await _audit(
                db,
                "credit_settled",
                conv_id,
                user_id,
                correlation_id,
                status_value="failed",
                error_message=f"settle failed: {exc}",
                tokens_used=total_tokens or None,
            )
            await db.commit()

        if has_image:
            await _audit(
                db,
                "image_analyzed",
                conv_id,
                user_id,
                correlation_id,
                status_value="failed" if error else "succeeded",
                error_message=error,
                tokens_used=total_tokens or None,
                cost_cents=credits.actual_cost_cents(total_tokens or None),
                model=turn_model,
                event_metadata=(
                    {
                        "content_type": image.content_type,
                        "size_bytes": image.size_bytes,
                        "filename": image.filename,
                    }
                    if image is not None
                    else {"source": "history"}
                ),
            )

        await _audit(
            db,
            "message_completed",
            conv_id,
            user_id,
            correlation_id,
            status_value="failed" if error else "succeeded",
            error_message=error,
            tokens_used=total_tokens or None,
        )
        await db.commit()

        if error:
            yield _sse("error", {"message": error})
            return
        yield _sse("done", {"latency_ms": int((time.perf_counter() - start) * 1000)})

    return StreamingResponse(
        event_stream(), media_type="text/event-stream", headers=_SSE_HEADERS
    )


@router.get("/{conversation_id}/stream")
async def stream_conversation(
    conversation_id: str,
    current_user = Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
):
    """SSE replay of a conversation's persisted messages (history)."""
    conv_id = await _ensure_conversation(db, str(current_user.id), conversation_id)
    messages = await _load_messages(db, conv_id, for_replay=True)

    async def event_stream() -> AsyncGenerator[str, None]:
        for msg in messages:
            yield _sse("message", msg)
            await asyncio.sleep(0)
        yield _sse("done", {})

    return StreamingResponse(
        event_stream(), media_type="text/event-stream", headers=_SSE_HEADERS
    )
