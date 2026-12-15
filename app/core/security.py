"""Security utilities: JWT (HS256) access tokens and bcrypt password hashing.

Stateless, minimal auth per ADR 003. No session store; tokens expire after
ACCESS_TOKEN_EXPIRE_MINUTES (default 30). Secrets (SECRET_KEY) are read from
settings/env — never hardcoded, never logged.
"""

from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from jose import JWTError, jwt

from app.core.config import settings


def create_access_token(data: dict[str, Any], expires_delta: timedelta | None = None) -> str:
    """Create a signed JWT access token.

    The `sub` claim is expected to be the user id. Expiry defaults to
    settings.ACCESS_TOKEN_EXPIRE_MINUTES (30 min).
    """
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any] | None:
    """Decode and validate a JWT access token.

    Returns the payload on success, or None if the token is expired /
    malformed / signed with a different key. Callers treat None as 401.
    """
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        return None


def hash_password(password: str) -> str:
    """Hash a plaintext password with bcrypt. Returns the stored hash string."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a bcrypt hash. Constant-time compare."""
    return bcrypt.checkpw(
        plain_password.encode("utf-8"), hashed_password.encode("utf-8")
    )
