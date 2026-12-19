"""Conversation sharing routes (issue #11, ADR 015).

- ``POST /shares`` — owner creates a read-only share link (auth). The
  raw token is returned once; only its hash is stored.
- ``GET /shares?conversation_id=`` — owner lists a conversation's
  shares (auth; never returns tokens).
- ``POST /shares/{share_id}/revoke`` — owner revokes immediately
  (auth).
- ``GET /share/{token}`` — anonymous read-only view. Unknown tokens
  get 404; revoked or expired links get 410. The visitor can only
  read: this module exposes no write path for visitors, so no
  messages, tool calls, or credit entries can be created through a
  share link.

All actions are audited (share_created / share_viewed /
share_revoked) via ``app.services.sharing``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_manager
from app.api.routes.chat import _load_messages
from app.db.models import Conversation, Share
from app.db.session import get_db
from app.services import sharing

router = APIRouter(tags=["shares"])


class ShareCreateIn(BaseModel):
    conversation_id: str
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


class ShareCreatedOut(BaseModel):
    id: str
    token: str
    share_path: str
    conversation_id: str
    expires_at: datetime | None = None
    created_at: datetime


class ShareOut(BaseModel):
    id: str
    conversation_id: str
    created_at: datetime
    expires_at: datetime | None = None
    is_revoked: bool
    revoked_at: datetime | None = None


class SharedConversationOut(BaseModel):
    title: str | None = None
    messages: list[dict[str, Any]]
    shared_at: datetime


def _share_out(share: Share) -> ShareOut:
    return ShareOut(
        id=str(share.id),
        conversation_id=str(share.conversation_id),
        created_at=share.created_at,
        expires_at=share.expires_at,
        is_revoked=bool(share.is_revoked),
        revoked_at=share.revoked_at,
    )


async def _owned_conversation(
    db: AsyncSession, conversation_id: str, user_id: str
) -> Conversation:
    """The conversation when it belongs to the user, else 404.

    404 (not 403) for other users' conversations, matching the
    conversations routes: existence is not leaked.
    """
    result = await db.execute(
        select(Conversation).where(Conversation.id == conversation_id)
    )
    conversation = result.scalar_one_or_none()
    if conversation is None or str(conversation.user_id) != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversa não encontrada.",
        )
    return conversation


@router.post(
    "/shares", response_model=ShareCreatedOut, status_code=status.HTTP_201_CREATED
)
async def create_share(
    body: ShareCreateIn,
    request: Request,
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> ShareCreatedOut:
    user_id = str(current_user.id)
    conversation = await _owned_conversation(db, body.conversation_id, user_id)
    share, token = await sharing.create_share(
        db,
        conversation_id=str(conversation.id),
        owner_user_id=user_id,
        expires_in_days=body.expires_in_days,
        correlation_id=getattr(request.state, "correlation_id", None),
    )
    return ShareCreatedOut(
        id=str(share.id),
        token=token,
        share_path=f"/share/{token}",
        conversation_id=str(share.conversation_id),
        expires_at=share.expires_at,
        created_at=share.created_at,
    )


@router.get("/shares", response_model=list[ShareOut])
async def list_shares(
    conversation_id: str,
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> list[ShareOut]:
    user_id = str(current_user.id)
    await _owned_conversation(db, conversation_id, user_id)
    shares = await sharing.list_shares(
        db, conversation_id=conversation_id, owner_user_id=user_id
    )
    return [_share_out(share) for share in shares]


@router.post("/shares/{share_id}/revoke", response_model=ShareOut)
async def revoke_share(
    share_id: str,
    request: Request,
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> ShareOut:
    user_id = str(current_user.id)
    result = await db.execute(select(Share).where(Share.id == share_id))
    share = result.scalar_one_or_none()
    if share is None or str(share.owner_user_id) != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Link de compartilhamento não encontrado.",
        )
    await sharing.revoke_share(
        db,
        share,
        owner_user_id=user_id,
        correlation_id=getattr(request.state, "correlation_id", None),
    )
    return _share_out(share)


@router.get("/share/{token}", response_model=SharedConversationOut)
async def view_share(
    token: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> SharedConversationOut:
    """Anonymous read-only view of a shared conversation."""
    share = await sharing.get_share_by_token(db, token)
    if share is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Link de compartilhamento não encontrado.",
        )
    denial = sharing.share_denial_reason(share)
    if denial is not None:
        await sharing.record_share_view(
            db,
            share,
            correlation_id=getattr(request.state, "correlation_id", None),
            denied_reason=denial,
        )
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=(
                "Este link de compartilhamento foi revogado."
                if denial == "revoked"
                else "Este link de compartilhamento expirou."
            ),
        )
    result = await db.execute(
        select(Conversation).where(Conversation.id == share.conversation_id)
    )
    conversation = result.scalar_one_or_none()
    if conversation is None:
        # The share cascades on conversation delete, so this is only
        # reachable mid-delete; treat it as gone, not as a 500.
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Esta conversa não está mais disponível.",
        )
    messages = await _load_messages(
        db, str(share.conversation_id), for_replay=True
    )
    await sharing.record_share_view(
        db,
        share,
        correlation_id=getattr(request.state, "correlation_id", None),
    )
    return SharedConversationOut(
        title=conversation.title,
        messages=messages,
        shared_at=share.created_at,
    )
