"""Auth routes: register, login (issues JWT) and me (current user).

Per ADR 003: JWT (HS256) + bcrypt, 30-minute expiry, `auth_login` audit event.
Self-registration is minimal (issue #48, option C): email + password only —
no email verification, OAuth, or password reset. No secrets/PII in logs
or audit.
"""

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_manager
from app.core.config import settings
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import AuditEvent, User
from app.db.session import get_db
from app.services.rate_limit import client_ip, enforce_rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginCredentials(BaseModel):
    email: str
    password: str


class RegisterCredentials(BaseModel):
    # Fields default to "" at the schema layer so missing values produce
    # the 400 (invalid input) the register contract promises instead of
    # FastAPI's default 422.
    email: str = ""
    password: str = ""


def _is_valid_email(email: str) -> bool:
    """Minimal shape check: one @, non-empty local/domain, dot in domain."""
    if not email or len(email) > 255 or " " in email:
        return False
    local, sep, domain = email.partition("@")
    return bool(sep and local and domain and "." in domain)


# Fixed dummy bcrypt hash so bcrypt always runs (~100 ms) regardless of
# whether the email exists, preventing user-enumeration timing side channels.
# Generated once at import; never matches a real user's password.
_DUMMY_PASSWORD_HASH = bcrypt.hashpw(
    b"__trilha_dummy_password__", bcrypt.gensalt()
).decode("utf-8")


@router.post("/login")
async def login(
    request: Request,
    credentials: LoginCredentials,
    db: AsyncSession = Depends(get_db),
):
    """Authenticate with email + password. Returns access_token + user.

    Body: { "email": "...", "password": "..." }
    On failure returns 401 without revealing whether the email exists.
    """
    email = (credentials.email or "").strip().lower()
    password = credentials.password or ""
    correlation_id = getattr(request.state, "correlation_id", None)

    # Abuse guard (issue #102): count every attempt per IP before
    # touching bcrypt/DB, so credential stuffing gets a 429.
    await enforce_rate_limit(
        request,
        db,
        scope="login",
        identifier=client_ip(request),
        limit=settings.RATE_LIMIT_LOGIN_MAX,
        window_seconds=settings.RATE_LIMIT_LOGIN_WINDOW_SECONDS,
    )

    # Look up user.
    result = (
        await db.execute(select(User).where(User.email == email))
        if email
        else None
    )
    user = result.scalar_one_or_none() if result is not None else None

    # Always run bcrypt (~100 ms) so timing does not leak whether the email
    # exists: real hash when the user exists, fixed dummy hash when missing.
    if user is not None:
        password_ok = verify_password(password, user.password_hash)
    else:
        password_ok = verify_password(password, _DUMMY_PASSWORD_HASH)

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


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    request: Request,
    credentials: RegisterCredentials,
    db: AsyncSession = Depends(get_db),
):
    """Create an account with email + password only (issue #48, option C).

    Body: { "email": "...", "password": "..." }
    Returns 201 + user; 400 on missing/invalid fields; 409 when the email
    is already registered. The new user can log in immediately — the
    credit account is created lazily on the first billable action (see
    ``credits._get_account``), so registration stays a single User row.
    """
    email = (credentials.email or "").strip().lower()
    password = credentials.password or ""
    correlation_id = getattr(request.state, "correlation_id", None)

    # Abuse guard (issue #102): cap account creation per IP so
    # signup cannot mint unlimited credit-capped accounts.
    await enforce_rate_limit(
        request,
        db,
        scope="signup",
        identifier=client_ip(request),
        limit=settings.RATE_LIMIT_SIGNUP_MAX,
        window_seconds=settings.RATE_LIMIT_SIGNUP_WINDOW_SECONDS,
    )

    if not _is_valid_email(email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid email",
        )
    if not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="password required",
        )
    if len(password.encode("utf-8")) > 72:
        # bcrypt only uses the first 72 bytes; reject instead of silently
        # truncating so the stored hash matches what the user typed.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="password too long",
        )

    result = await db.execute(select(User).where(User.email == email))
    if result.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="email already registered",
        )

    user = User(email=email, password_hash=hash_password(password), is_active=True)
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        # Lost a race against a concurrent registration of the same email.
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="email already registered",
        )

    db.add(
        AuditEvent(
            event_name="auth_login",
            user_id=str(user.id),
            correlation_id=correlation_id,
            status="succeeded",
            event_metadata={"task": "register"},
        )
    )
    await db.commit()

    return {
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
