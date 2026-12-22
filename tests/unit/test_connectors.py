"""Unit tests for the Google Drive connector (issue #46), Google mocked."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.core.config import settings
from app.db.models import ConnectorGrant
from app.services import connectors as svc


class FakeDB:
    def __init__(self):
        self.added = []
        self.commits = 0

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.commits += 1

    async def refresh(self, obj):
        pass


def _grant(**kw):
    base = dict(
        id="g1", user_id="user-1", provider=svc.PROVIDER,
        access_token_encrypted=svc.encrypt_token("access-123"),
        refresh_token_encrypted=svc.encrypt_token("refresh-123"),
        scope=svc.SCOPE,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        revoked_at=None,
    )
    base.update(kw)
    return ConnectorGrant(**base)


def test_token_encryption_roundtrip_and_no_plaintext():
    cipher = svc.encrypt_token("secret-token")
    assert "secret-token" not in cipher
    assert svc.decrypt_token(cipher) == "secret-token"


def test_authorize_url_requires_config(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "")
    with pytest.raises(svc.ConnectorError):
        svc.build_authorize_url("user-1")


def test_authorize_url_scopes_readonly_and_binds_state(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "sec")
    monkeypatch.setattr(
        settings, "GOOGLE_OAUTH_REDIRECT_URI", "https://example.com/cb"
    )
    url, state = svc.build_authorize_url("user-1")
    assert "drive.metadata.readonly" in url
    assert state.startswith("user-1.")


@pytest.mark.asyncio
async def test_list_without_grant_legible_fallback_and_audited(monkeypatch):
    async def no_grant(db, user_id):
        return None

    monkeypatch.setattr(svc, "get_grant", no_grant)
    db = FakeDB()
    with pytest.raises(svc.ConnectorError) as exc:
        await svc.list_drive_files(db, "user-1")
    assert exc.value.code == "connector_no_grant"
    assert "não está conectado" in exc.value.fallback
    names = [e.event_name for e in db.added]
    assert names == ["tool_call_started", "tool_call_failed"]


@pytest.mark.asyncio
async def test_list_files_success_mocked_google(monkeypatch):
    grant = _grant()

    async def fake_grant(db, user_id):
        return grant

    monkeypatch.setattr(svc, "get_grant", fake_grant)

    def handler(request):
        assert request.headers["Authorization"] == "Bearer access-123"
        return httpx.Response(
            200,
            json={"files": [{"id": "1", "name": "nota.pdf",
                             "mimeType": "application/pdf",
                             "modifiedTime": "2026-12-22T00:00:00Z"}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    db = FakeDB()
    files = await svc.list_drive_files(db, "user-1", client=client)
    assert files[0]["name"] == "nota.pdf"
    assert [e.event_name for e in db.added][-1] == "tool_call_succeeded"


@pytest.mark.asyncio
async def test_provider_failure_legible_fallback(monkeypatch):
    grant = _grant()

    async def fake_grant(db, user_id):
        return grant

    monkeypatch.setattr(svc, "get_grant", fake_grant)
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(500))
    )
    db = FakeDB()
    with pytest.raises(svc.ConnectorError) as exc:
        await svc.list_drive_files(db, "user-1", client=client)
    assert exc.value.code == "connector_provider_error"
    assert "Não consegui acessar" in exc.value.fallback


@pytest.mark.asyncio
async def test_revoke_wipes_tokens_and_audits_denial(monkeypatch):
    grant = _grant()

    async def fake_grant(db, user_id):
        return grant

    monkeypatch.setattr(svc, "get_grant", fake_grant)
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200))
    )
    db = FakeDB()
    assert await svc.revoke_grant(db, "user-1", client=client) is True
    assert grant.revoked_at is not None
    assert grant.access_token_encrypted == ""
    assert grant.refresh_token_encrypted is None
    event = db.added[-1]
    assert event.error_code == "connector_revoked"
    assert event.status == "failed"
