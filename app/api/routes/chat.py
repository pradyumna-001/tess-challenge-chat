"""Chat routes: streaming conversation endpoints.

``POST /chat/{conversation_id}/message``  — send a message, receive a
streaming SSE response (``token`` / ``done`` / ``error``).
``GET  /chat/{conversation_id}/stream``  — SSE replay of a conversation's
persisted messages (history), so a client can reconnect after a restart.

Requires authentication (M2-03). ``conversation_id`` may be ``new`` to
create a fresh conversation for the current user.

The agent graph (``llm_reason`` -> ``tool_execute`` -> ``respond``) runs once
per turn; the assistant response is then delivered chunk-by-chunk over SSE.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_manager
from app.db.models import AuditEvent, Conversation, Message
from app.db.session import get_db
from app.graph.checkpointer import build_state, checkpointer, thread_config
from app.graph.nodes import llm_reason, respond, tool_execute
from app.graph.state import AgentState

try:
    from langgraph.graph import StateGraph
except ImportError:  # pragma: no cover
    StateGraph = None  # type: ignore[assignment]

router = APIRouter(prefix="/chat", tags=["chat"])

_graph = None


def _get_graph():
    """Build (once) and compile the LangGraph state graph."""
    global _graph
    if _graph is not None:
        return _graph
    if StateGraph is None:  # pragma: no cover
        raise RuntimeError("langgraph is not installed")
    builder = StateGraph(AgentState)  # type: ignore[arg-type]
    builder.add_node("llm_reason", llm_reason)
    builder.add_node("tool_execute", tool_execute)
    builder.add_node("respond", respond)
    builder.set_entry_point("llm_reason")
    builder.add_conditional_edges(
        "llm_reason",
        lambda s: s.get("next") or "respond",
        {"tool_execute": "tool_execute", "respond": "respond"},
    )
    builder.add_edge("tool_execute", "respond")
    builder.set_finish_point("respond")
    _graph = builder.compile(checkpointer=checkpointer)
    return _graph


class MessageIn(BaseModel):
    content: str


class ConversationOut(BaseModel):
    id: str
    title: str | None = None


async def _ensure_conversation(
    db: AsyncSession, user_id: str, conversation_id: str
) -> str:
    """Return an existing conversation id, or create one when ``new``."""
    if conversation_id == "new":
        conv = Conversation(user_id=user_id, title=None)
        db.add(conv)
        await db.flush()
        return str(conv.id)
    result = await db.execute(
        select(Conversation).where(Conversation.id == conversation_id)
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
    return str(conv.id)


async def _next_order(db: AsyncSession, conversation_id: str) -> int:
    result = await db.execute(
        select(func.count(Message.id)).where(
            Message.conversation_id == conversation_id
        )
    )
    return int(result.scalar_one() or 0) + 1


async def _save_message(
    db: AsyncSession, conversation_id: str, role: str, content: str
) -> Message:
    order = await _next_order(db, conversation_id)
    msg = Message(
        conversation_id=conversation_id,
        role=role,
        order_number=order,
        content=content,
    )
    db.add(msg)
    await db.flush()
    return msg


async def _load_messages(
    db: AsyncSession, conversation_id: str
) -> list[dict[str, Any]]:
    result = await db.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.order_number)
    )
    return [
        {"role": m.role, "content": m.content or ""}
        for m in result.scalars().all()
    ]


def _sse(event: str, data: Any) -> str:
    payload = data if isinstance(data, str) else json.dumps(data)
    return f"event: {event}\ndata: {payload}\n\n"


async def _audit(
    db: AsyncSession,
    event_name: str,
    conversation_id: str | None,
    user_id: str,
    correlation_id: str | None,
    status: str = "succeeded",
    error_message: str | None = None,
):
    """Append an audit event (append-only ledger, M2-04 taxonomy)."""
    db.add(
        AuditEvent(
            event_name=event_name,
            user_id=user_id,
            conversation_id=conversation_id,
            correlation_id=correlation_id or "",
            status=status,
            error_message=error_message,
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
    """Send a message and receive a streaming SSE response."""
    correlation_id = getattr(request.state, "correlation_id", None)
    user_id = str(current_user.id)
    is_new = conversation_id == "new"
    conv_id = await _ensure_conversation(db, user_id, conversation_id)

    # Persist the user's message.
    await _save_message(db, conv_id, "user", body.content)

    # Audit: new conversation + user message sent.
    if is_new:
        await _audit(db, "conversation_created", conv_id, user_id, correlation_id)
    await _audit(db, "message_sent", conv_id, user_id, correlation_id)
    await db.commit()

    # Load history and build graph state.
    history = await _load_messages(db, conv_id)
    state: AgentState = build_state(
        conversation_id=conv_id,
        user_id=user_id,
        correlation_id=correlation_id or "",
        messages=history,
        user_message=body.content,
    )

    graph = _get_graph()
    config = thread_config(conv_id)

    async def event_stream():
        start = time.perf_counter()
        error: str | None = None
        try:
            final_state = await graph.ainvoke(state, config)
            response = final_state.get("response") or ""
            error = final_state.get("error")
        except Exception as exc:  # noqa: BLE001
            error = f"stream failed: {exc}"
            response = ""

        # Persist the assistant message + audit completion before streaming
        # so the turn is durable even if the client disconnects mid-stream.
        if response:
            await _save_message(db, conv_id, "assistant", response)
        await _audit(
            db,
            "message_completed",
            conv_id,
            user_id,
            correlation_id,
            status="failed" if error else "succeeded",
            error_message=error,
        )
        await db.commit()

        try:
            if error:
                yield _sse("error", {"message": error})
                return
            # Deliver the response as SSE token events.
            chunk = 40
            for i in range(0, len(response), chunk):
                yield _sse("token", response[i : i + chunk])
                await asyncio.sleep(0)
            yield _sse("done", {"latency_ms": int((time.perf_counter() - start) * 1000)})
        except Exception as exc:  # noqa: BLE001
            yield _sse("error", {"message": f"stream failed: {exc}"})

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/{conversation_id}/stream")
async def stream_conversation(
    conversation_id: str,
    current_user = Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
):
    """SSE replay of a conversation's persisted messages (history)."""
    conv_id = await _ensure_conversation(db, str(current_user.id), conversation_id)
    messages = await _load_messages(db, conv_id)

    async def event_stream():
        for msg in messages:
            yield _sse("message", msg)
            await asyncio.sleep(0)
        yield _sse("done", {})

    return StreamingResponse(event_stream(), media_type="text/event-stream")
