"""Conversation sharing: read-only revocable links (issue #11, ADR 015).

A share token is 256 bits of ``secrets`` randomness; only its SHA-256
hash is stored, so a database leak does not leak usable links. The raw
token is returned once at creation. Revocation and expiration are
checked on every view, so revoking denies access immediately.

Every action is audited in the append-only audit ledger:
``share_created``, ``share_viewed``, ``share_revoked``. The visitor is
ephemeral (no user id on ``share_viewed``) and can only read — the
share routes expose no write path, so a visitor cannot create
messages, tool calls, or credit entries.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent, Share


def hash_share_token(token: str) -> str:
    """SHA-256 hex digest used as the stored lookup key."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _audit(
    db: AsyncSession,
    event_name: str,
    *,
    user_id: str | None,
    conversation_id: str,
    correlation_id: str | None,
    share_id: str,
    status: str = "succeeded",
    error_message: str | None = None,
    extra_metadata: dict | None = None,
) -> None:
    db.add(
        AuditEvent(
            event_name=event_name,
            user_id=user_id,
            conversation_id=conversation_id,
            correlation_id=correlation_id or "",
            status=status,
            error_message=error_message,
            event_metadata={"share_id": share_id, **(extra_metadata or {})},
        )
    )


async def create_share(
    db: AsyncSession,
    *,
    conversation_id: str,
    owner_user_id: str,
    expires_in_days: int | None = None,
    correlation_id: str | None = None,
) -> tuple[Share, str]:
    """Create a share link; returns the row and the one-time raw token."""
    token = secrets.token_urlsafe(32)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=expires_in_days)
        if expires_in_days is not None
        else None
    )
    share = Share(
        conversation_id=conversation_id,
        owner_user_id=owner_user_id,
        token_hash=hash_share_token(token),
        expires_at=expires_at,
    )
    db.add(share)
    await db.flush()
    _audit(
        db,
        "share_created",
        user_id=owner_user_id,
        conversation_id=conversation_id,
        correlation_id=correlation_id,
        share_id=str(share.id),
        extra_metadata={
            "expires_at": expires_at.isoformat() if expires_at else None
        },
    )
    await db.commit()
    await db.refresh(share)
    return share, token


async def get_share_by_token(db: AsyncSession, token: str) -> Share | None:
    """Look a share up by raw token (hashed before the query)."""
    result = await db.execute(
        select(Share).where(Share.token_hash == hash_share_token(token))
    )
    return result.scalar_one_or_none()


def share_denial_reason(share: Share) -> str | None:
    """Why a share cannot be viewed right now, or None when viewable."""
    if share.is_revoked:
        return "revoked"
    if share.expires_at is not None:
        expires_at = share.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) >= expires_at:
            return "expired"
    return None


async def record_share_view(
    db: AsyncSession,
    share: Share,
    *,
    correlation_id: str | None = None,
    denied_reason: str | None = None,
) -> None:
    """Audit an anonymous view attempt (visitor has no user id).

    Denied views of a known link (revoked/expired) are audited as
    failed ``share_viewed`` events so the owner can see post-revoke
    access attempts; unknown tokens map to no conversation and are
    not audited.
    """
    _audit(
        db,
        "share_viewed",
        user_id=None,
        conversation_id=str(share.conversation_id),
        correlation_id=correlation_id,
        share_id=str(share.id),
        status="failed" if denied_reason else "succeeded",
        error_message=(
            f"share link {denied_reason}" if denied_reason else None
        ),
        extra_metadata={"denied": denied_reason} if denied_reason else None,
    )
    await db.commit()


async def revoke_share(
    db: AsyncSession,
    share: Share,
    *,
    owner_user_id: str,
    correlation_id: str | None = None,
) -> bool:
    """Revoke a share immediately. Returns False if already revoked."""
    if share.is_revoked:
        return False
    share.is_revoked = True
    share.revoked_at = datetime.now(timezone.utc)
    _audit(
        db,
        "share_revoked",
        user_id=owner_user_id,
        conversation_id=str(share.conversation_id),
        correlation_id=correlation_id,
        share_id=str(share.id),
    )
    await db.commit()
    return True


async def list_shares(
    db: AsyncSession, *, conversation_id: str, owner_user_id: str
) -> list[Share]:
    """The owner's shares for one conversation, newest first."""
    result = await db.execute(
        select(Share)
        .where(
            Share.conversation_id == conversation_id,
            Share.owner_user_id == owner_user_id,
        )
        .order_by(Share.created_at.desc())
    )
    return list(result.scalars().all())
