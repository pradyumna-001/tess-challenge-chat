"""Minimal Redis fixed-window rate limiting (issue #102).

Protects the public demo from abuse of the provider keys behind it:

- login: ``RATE_LIMIT_LOGIN_MAX`` attempts per IP per window
  (default 10/minute);
- signup: ``RATE_LIMIT_SIGNUP_MAX`` registrations per IP per window
  (default 5/hour);
- chat: ``RATE_LIMIT_CHAT_MAX`` turns per user per window
  (default 20/hour).

All limits are env-configurable; a limit (or window) of 0 disables
that check. Counters live in Redis (already in the stack) as a fixed
window started by the first hit: ``INCR`` + ``EXPIRE``. Identifiers
(IPs, user ids) are SHA-256 hashed into the key, so no raw IP is
stored in Redis or in the audit trail.

Failure policy: **fail-open**. If Redis is unreachable the request is
allowed and a warning is logged — demo availability wins over the
limiter, and the credit cap (ledger reserve gate) still bounds spend
while Redis is down. Blocked requests answer 429 with a readable
message, a ``Retry-After`` header, and a ``rate_limit_exceeded``
audit event (scope/limit only, never the IP or email).
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass

from fastapi import HTTPException, Request, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import AuditEvent

logger = logging.getLogger(__name__)

_client: Redis | None = None


@dataclass(frozen=True)
class RateLimitResult:
    """Outcome of one rate-limit check."""

    allowed: bool
    count: int
    limit: int
    retry_after_seconds: int


def _get_redis_client() -> Redis:
    """Process-wide async Redis client (tests monkeypatch this)."""
    global _client
    if _client is None:
        _client = Redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=2.0,
            socket_timeout=2.0,
        )
    return _client


def client_ip(request: Request) -> str:
    """Best-effort client IP behind the Railway proxy.

    ``X-Forwarded-For``'s first entry is the original client when a
    proxy appends hops; fall back to ``X-Real-IP`` and then to the
    socket peer. Without the forwarded header every visitor would
    share the proxy's IP and one abuser would lock out the demo.
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded.strip():
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"


def _key(scope: str, identifier: str) -> str:
    digest = hashlib.sha256(identifier.encode("utf-8")).hexdigest()[:32]
    return f"ratelimit:{scope}:{digest}"


async def check_rate_limit(
    *,
    scope: str,
    identifier: str,
    limit: int,
    window_seconds: int,
    client: Redis | None = None,
) -> RateLimitResult:
    """Count one hit in the fixed window; fail-open on Redis errors."""
    if limit <= 0 or window_seconds <= 0:
        return RateLimitResult(
            allowed=True, count=0, limit=limit, retry_after_seconds=0
        )
    key = _key(scope, identifier)
    try:
        redis_client = client if client is not None else _get_redis_client()
        count = int(await redis_client.incr(key))
        if count == 1:
            await redis_client.expire(key, window_seconds)
        ttl = int(await redis_client.ttl(key))
        if ttl < 0:
            # Key without expiry (lost EXPIRE race): re-arm the window
            # instead of counting forever.
            await redis_client.expire(key, window_seconds)
            ttl = window_seconds
    except Exception:  # noqa: BLE001 — fail-open by design, see module docstring
        logger.warning(
            "rate limit check failed for scope=%s; allowing request (fail-open)",
            scope,
            exc_info=True,
        )
        return RateLimitResult(
            allowed=True, count=0, limit=limit, retry_after_seconds=0
        )
    allowed = count <= limit
    return RateLimitResult(
        allowed=allowed,
        count=count,
        limit=limit,
        retry_after_seconds=0 if allowed else max(1, ttl),
    )


async def enforce_rate_limit(
    request: Request,
    db: AsyncSession,
    *,
    scope: str,
    identifier: str,
    limit: int,
    window_seconds: int,
    user_id: str | None = None,
    conversation_id: str | None = None,
) -> RateLimitResult:
    """Raise a readable 429 (audited) when the window is exhausted."""
    result = await check_rate_limit(
        scope=scope,
        identifier=identifier,
        limit=limit,
        window_seconds=window_seconds,
    )
    if result.allowed:
        return result

    retry_after = max(1, result.retry_after_seconds)
    try:
        db.add(
            AuditEvent(
                event_name="rate_limit_exceeded",
                user_id=user_id,
                conversation_id=conversation_id,
                correlation_id=getattr(request.state, "correlation_id", None),
                status="failed",
                error_message="rate limit exceeded",
                error_code="rate_limit_exceeded",
                event_metadata={
                    "scope": scope,
                    "limit": limit,
                    "window_seconds": window_seconds,
                    "retry_after_seconds": retry_after,
                },
            )
        )
        await db.commit()
    except Exception:  # noqa: BLE001 — audit failure must not mask the 429
        logger.warning("rate limit audit write failed", exc_info=True)
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001, S110 — nothing else to do
            pass

    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=(
            "Muitas tentativas em pouco tempo. "
            f"Aguarde {retry_after} segundos e tente novamente."
        ),
        headers={"Retry-After": str(retry_after)},
    )
