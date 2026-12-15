"""Conversation list routes.

``GET /conversations`` — list the current user's conversations,
most recent first. Mounted under ``/api`` in ``app/main.py``.

Requires authentication (JWT bearer, ``get_current_manager``).
A user only ever sees their own conversations.
"""

from __future__ import annotations

from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_manager
from app.db.models import AuditEvent, Conversation
from app.db.session import get_db

router = APIRouter(prefix="/conversations", tags=["conversations"])


class ConversationOut(BaseModel):
    id: str
    title: str | None = None
    updated_at: datetime


class ConversationIn(BaseModel):
    title: str | None = None


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: ConversationIn,
    request: Request,
    current_user = Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
):
    """Create a new empty conversation owned by the current user.

    Returns ``201`` with ``{id, title, created_at}``. Emits
    ``conversation_created`` audit event in the same transaction so the
    share link and history are auditable from creation. ``user_id`` is
    taken from the JWT ``sub`` (never the request body), so one user
    cannot create a conversation that leaks into another user's list.
    """
    correlation_id = getattr(request.state, "correlation_id", None)
    conv = Conversation(user_id=str(current_user.id), title=body.title)
    db.add(conv)
    await db.flush()
    await db.refresh(conv)

    db.add(
        AuditEvent(
            event_name="conversation_created",
            user_id=str(current_user.id),
            conversation_id=str(conv.id),
            correlation_id=correlation_id or "",
            status="succeeded",
        )
    )
    await db.commit()

    return {
        "id": str(conv.id),
        "title": conv.title,
        "created_at": conv.created_at,
    }


@router.get("", response_model=List[ConversationOut])
async def list_conversations(
    current_user = Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
):
    """List the current user's conversations, most recent first.

    Returns ``200`` with a list of ``{id, title, updated_at}``.
    Returns ``401`` when no valid bearer token is present
    (handled by ``get_current_manager``).
    Returns an empty list when the user has no conversations.
    """
    user_id = str(current_user.id)
    result = await db.execute(
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .where(Conversation.is_archived == False)  # noqa: E712 — SQLAlchemy boolean comparison
        .order_by(Conversation.updated_at.desc())
    )
    conversations = result.scalars().all()
    return [
        ConversationOut(
            id=str(conv.id),
            title=conv.title,
            updated_at=conv.updated_at,
        )
        for conv in conversations
    ]
