"""External connector: Google Drive read-only via OAuth 2.0 (issue #46).

Permission model: a user must explicitly grant access (OAuth consent)
before any connector call; the grant is per-user, revocable, and every
connector call is audited (tool_call_started/succeeded/failed, plus
auth_login for the OAuth grant itself and share_revoked-style denial on
revocation via tool_call_failed with error_code=connector_revoked).
Tokens are encrypted at rest with a key derived from SECRET_KEY and are
never logged or returned by the API. Failures degrade to a legible
fallback message instead of hanging (15s hard timeout).
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import ConnectorGrant
from app.services.audit import record_audit_event

PROVIDER = "google_drive"
SCOPE = "https://www.googleapis.com/auth/drive.metadata.readonly"
_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - endpoint URL, not a secret
_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
_FILES_URL = "https://www.googleapis.com/drive/v3/files"
_TIMEOUT = 15.0

FALLBACK_NO_GRANT = (
    "O Google Drive não está conectado (ou o acesso foi revogado). "
    "Conecte em Configurações > Conectores para eu listar seus arquivos."
)
FALLBACK_ERROR = (
    "Não consegui acessar o Google Drive agora. Tente novamente em "
    "instantes; se persistir, reconecte o conector."
)


class ConnectorError(Exception):
    """Typed connector failure carrying a legible fallback."""

    def __init__(self, code: str, fallback: str = FALLBACK_ERROR) -> None:
        super().__init__(code)
        self.code = code
        self.fallback = fallback


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_token(token: str) -> str:
    return _fernet().encrypt(token.encode()).decode()


def decrypt_token(ciphertext: str) -> str:
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise ConnectorError("connector_token_invalid") from exc


def is_configured() -> bool:
    return bool(
        settings.GOOGLE_OAUTH_CLIENT_ID
        and settings.GOOGLE_OAUTH_CLIENT_SECRET
        and settings.GOOGLE_OAUTH_REDIRECT_URI
    )


def build_authorize_url(user_id: str) -> tuple[str, str]:
    """Return (authorize_url, state). State binds consent to the user."""
    if not is_configured():
        raise ConnectorError("connector_not_configured")
    state = f"{user_id}.{secrets.token_urlsafe(24)}"
    params = {
        "client_id": settings.GOOGLE_OAUTH_CLIENT_ID,
        "redirect_uri": settings.GOOGLE_OAUTH_REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{_AUTH_URL}?{urlencode(params)}", state


async def get_grant(db: AsyncSession, user_id: str) -> ConnectorGrant | None:
    result = await db.execute(
        select(ConnectorGrant).where(
            ConnectorGrant.user_id == user_id,
            ConnectorGrant.provider == PROVIDER,
        )
    )
    return result.scalar_one_or_none()


async def exchange_code(
    db: AsyncSession,
    user_id: str,
    code: str,
    *,
    client: httpx.AsyncClient | None = None,
    correlation_id: str | None = None,
) -> ConnectorGrant:
    """Exchange the OAuth code, persist encrypted tokens, audit auth_login."""
    if not is_configured():
        raise ConnectorError("connector_not_configured")
    owns = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.post(
            _TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.GOOGLE_OAUTH_CLIENT_ID,
                "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET,
                "redirect_uri": settings.GOOGLE_OAUTH_REDIRECT_URI,
                "grant_type": "authorization_code",
            },
        )
        resp.raise_for_status()
        payload = resp.json()
    except httpx.HTTPError as exc:
        record_audit_event(
            db, "auth_login", user_id=user_id, correlation_id=correlation_id,
            status="failed", tool_name=PROVIDER,
            error_code="connector_oauth_failed", error_message="connector_oauth_failed",
            event_metadata={"provider": PROVIDER},
        )
        await db.commit()
        raise ConnectorError("connector_oauth_failed") from exc
    finally:
        if owns:
            await client.aclose()

    expires_in = int(payload.get("expires_in") or 3600)
    grant = await get_grant(db, user_id)
    if grant is None:
        grant = ConnectorGrant(user_id=user_id, provider=PROVIDER)
        db.add(grant)
    grant.access_token_encrypted = encrypt_token(payload["access_token"])
    if payload.get("refresh_token"):
        grant.refresh_token_encrypted = encrypt_token(payload["refresh_token"])
    grant.scope = payload.get("scope") or SCOPE
    grant.expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    grant.revoked_at = None
    record_audit_event(
        db, "auth_login", user_id=user_id, correlation_id=correlation_id,
        tool_name=PROVIDER, event_metadata={"provider": PROVIDER},
    )
    await db.commit()
    await db.refresh(grant)
    return grant


async def _access_token(
    db: AsyncSession, grant: ConnectorGrant, client: httpx.AsyncClient
) -> str:
    if grant.expires_at and grant.expires_at > datetime.now(timezone.utc):
        return decrypt_token(grant.access_token_encrypted)
    if not grant.refresh_token_encrypted:
        raise ConnectorError("connector_token_expired", FALLBACK_NO_GRANT)
    resp = await client.post(
        _TOKEN_URL,
        data={
            "refresh_token": decrypt_token(grant.refresh_token_encrypted),
            "client_id": settings.GOOGLE_OAUTH_CLIENT_ID,
            "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET,
            "grant_type": "refresh_token",
        },
    )
    resp.raise_for_status()
    payload = resp.json()
    grant.access_token_encrypted = encrypt_token(payload["access_token"])
    grant.expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=int(payload.get("expires_in") or 3600)
    )
    await db.commit()
    return payload["access_token"]


async def list_drive_files(
    db: AsyncSession,
    user_id: str,
    *,
    max_results: int = 10,
    client: httpx.AsyncClient | None = None,
    correlation_id: str | None = None,
    conversation_id: str | None = None,
) -> list[dict[str, Any]]:
    """List Drive files for a granted user; audited, legible fallback."""
    started = time.perf_counter()
    record_audit_event(
        db, "tool_call_started", user_id=user_id,
        conversation_id=conversation_id, correlation_id=correlation_id,
        tool_name="google_drive_list_files",
        event_metadata={"provider": PROVIDER},
    )
    await db.commit()
    try:
        grant = await get_grant(db, user_id)
        if grant is None or grant.revoked_at is not None:
            raise ConnectorError("connector_no_grant", FALLBACK_NO_GRANT)
        owns = client is None
        client = client or httpx.AsyncClient(timeout=_TIMEOUT)
        try:
            token = await _access_token(db, grant, client)
            resp = await client.get(
                _FILES_URL,
                headers={"Authorization": f"Bearer {token}"},
                params={
                    "pageSize": max(1, min(max_results, 50)),
                    "fields": "files(id,name,mimeType,modifiedTime,webViewLink)",
                    "orderBy": "modifiedTime desc",
                },
            )
            resp.raise_for_status()
            files = resp.json().get("files", [])
        finally:
            if owns:
                await client.aclose()
    except ConnectorError as exc:
        record_audit_event(
            db, "tool_call_failed", user_id=user_id,
            conversation_id=conversation_id, correlation_id=correlation_id,
            status="failed", tool_name="google_drive_list_files",
            error_code=exc.code, error_message=exc.code,
            latency_ms=int((time.perf_counter() - started) * 1000),
            event_metadata={"provider": PROVIDER},
        )
        await db.commit()
        raise
    except httpx.HTTPError as exc:
        record_audit_event(
            db, "tool_call_failed", user_id=user_id,
            conversation_id=conversation_id, correlation_id=correlation_id,
            status="failed", tool_name="google_drive_list_files",
            error_code="connector_provider_error", error_message="connector_provider_error",
            latency_ms=int((time.perf_counter() - started) * 1000),
            event_metadata={"provider": PROVIDER},
        )
        await db.commit()
        raise ConnectorError("connector_provider_error") from exc

    record_audit_event(
        db, "tool_call_succeeded", user_id=user_id,
        conversation_id=conversation_id, correlation_id=correlation_id,
        tool_name="google_drive_list_files",
        latency_ms=int((time.perf_counter() - started) * 1000),
        event_metadata={"provider": PROVIDER, "file_count": len(files)},
    )
    await db.commit()
    return files


async def revoke_grant(
    db: AsyncSession,
    user_id: str,
    *,
    client: httpx.AsyncClient | None = None,
    correlation_id: str | None = None,
) -> bool:
    """Revoke at Google (best effort), wipe tokens locally, audit denial."""
    grant = await get_grant(db, user_id)
    if grant is None or grant.revoked_at is not None:
        return False
    owns = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        token = decrypt_token(
            grant.refresh_token_encrypted or grant.access_token_encrypted
        )
        await client.post(_REVOKE_URL, params={"token": token})
    except Exception:  # noqa: BLE001,S110 - best-effort remote revoke
        # Local revocation below is authoritative for this app.
        pass
    finally:
        if owns:
            await client.aclose()
    grant.revoked_at = datetime.now(timezone.utc)
    grant.access_token_encrypted = ""
    grant.refresh_token_encrypted = None
    record_audit_event(
        db, "tool_call_failed", user_id=user_id,
        correlation_id=correlation_id, status="failed",
        tool_name="google_drive_list_files",
        error_code="connector_revoked", error_message="connector_revoked",
        event_metadata={"provider": PROVIDER, "action": "revoke"},
    )
    await db.commit()
    return True
