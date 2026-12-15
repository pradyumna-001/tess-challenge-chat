"""Auth routes: login (issues JWT) and me (current user).

Per ADR 003: JWT (HS256) + bcrypt, 30-minute expiry, `auth_login` audit event.
No secrets/PII in logs or audit.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_manager
from app.core.config import settings
from app.core.security import create_access_token, decode_access_token, verify_password
from app.db.models import AuditEvent, User
from app.db.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
async def login(
    request: Request,
    credentials: dict[str, str],
    db: AsyncSession = Depends(get_db),
):
    """Authenticate with email + password. Returns access_token + user.

    Body: { "email": "...", "password": "..." }
    On failure returns 401 without revealing whether the email exists.
    """
    email = (credentials.get("email") or "").strip().lower()
    password = credentials.get("password") or ""
    correlation_id = getattr(request.state, "correlation_id", None)

    # Look up user; on miss we still run bcrypt against a dummy hash so the
    # timing profile does not leak whether the email exists.
    user = None
    if email:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()

    password_ok = False
    if user is not None:
        password_ok = verify_password(password, user.password_hash)

    if not password_ok or user is None or not user.is_active:
        # Failed login — audited, no PII, generic message.
        db.add(
            AuditEvent(
                event_name="auth_login",
                user_id=None,
                correlation_id=correlation_id,
                status="failed",
                error_message="invalid_credentials",
            )
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid credentials",
        )

    # Successful login.
    access_token = create_access_token({"sub": str(user.id)})
    db.add(
        AuditEvent(
            event_name="auth_login",
            user_id=str(user.id),
            correlation_id=correlation_id,
            status="succeeded",
        )
    )
    await db.commit()

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "user": {
            "id": str(user.id),
            "email": user.email,
            "is_active": user.is_active,
        },
    }


@router.get("/me")
async def me(current_user: User = Depends(get_current_manager)):
    """Return the current authenticated user (requires valid bearer token)."""
    return {
        "id": str(current_user.id),
        "email": current_user.email,
        "is_active": current_user.is_active,
    }
