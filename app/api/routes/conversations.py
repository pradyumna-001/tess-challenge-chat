"""Conversation list routes.

``GET /conversations`` — list the current user's conversations,
most recent first. Mounted under ``/api`` in ``app/main.py``.

Requires authentication (JWT bearer, ``get_current_manager``).
A user only ever sees their own conversations.
"""

from __future__ import annotations

from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_manager
from app.db.models import Conversation
from app.db.session import get_db

router = APIRouter(prefix="/conversations", tags=["conversations"])


class ConversationOut(BaseModel):
    id: str
    title: str | None = None
    updated_at: datetime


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
