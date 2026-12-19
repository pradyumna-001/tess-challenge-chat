"""Integration tests for conversation sharing (issue #11, ADR 015).

Real PostgreSQL: create → anonymous view → revoke → denied, with the
three audit events, hash-only token storage, ownership isolation, and
proof that a visitor cannot write through the share link.
"""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.security import create_access_token
from app.core.security import hash_password
from app.db.models import (
    AuditEvent,
    Conversation,
    CreditLedgerEntry,
    Message,
    MessagePart,
    Share,
    User,
)
from app.db.session import get_db
from app.main import app
from app.services.sharing import hash_share_token


@pytest.fixture
async def async_client(db_session):
    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture
async def auth_headers(test_user):
    token = create_access_token({"sub": str(test_user.id)})
    return {"Authorization": f"Bearer {token}"}


async def _conversation_with_exchange(db_session, test_user):
    conv = Conversation(user_id=str(test_user.id), title="Conversa compartilhada")
    db_session.add(conv)
    await db_session.flush()
    user_msg = Message(conversation_id=str(conv.id), role="user", order_number=1)
    user_msg.parts = [MessagePart(type="text", content="pergunta", order_index=0)]
    asst_msg = Message(conversation_id=str(conv.id), role="assistant", order_number=2)
    asst_msg.parts = [MessagePart(type="text", content="resposta", order_index=0)]
    superseded = Message(
        conversation_id=str(conv.id), role="assistant", order_number=3, superseded=True
    )
    superseded.parts = [
        MessagePart(type="text", content="resposta substituída", order_index=0)
    ]
    db_session.add_all([user_msg, asst_msg, superseded])
    await db_session.flush()
    return conv


async def _events(db_session, conversation_id, name):
    result = await db_session.execute(
        select(AuditEvent).where(
            AuditEvent.conversation_id == str(conversation_id),
            AuditEvent.event_name == name,
        )
    )
    return list(result.scalars().all())


@pytest.mark.asyncio
async def test_share_lifecycle_create_view_revoke_denied(
    async_client, db_session, test_user, auth_headers
):
    conv = await _conversation_with_exchange(db_session, test_user)

    resp = await async_client.post(
        "/api/shares",
        json={"conversation_id": str(conv.id)},
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    created = resp.json()
    token = created["token"]
    assert created["share_path"] == f"/share/{token}"

    # Only the hash is stored; the raw token never touches the DB.
    result = await db_session.execute(
        select(Share).where(Share.id == created["id"])
    )
    share = result.scalar_one()
    assert share.token_hash == hash_share_token(token)
    assert share.token_hash != token
    assert not hasattr(share, "token")

    # Anonymous view: read-only, superseded reply excluded.
    resp = await async_client.get(f"/api/share/{token}")
    assert resp.status_code == 200, resp.text
    view = resp.json()
    assert view["title"] == "Conversa compartilhada"
    contents = [m["content"] for m in view["messages"]]
    assert contents == ["pergunta", "resposta"]

    # The view created no credit entries.
    ledger = await db_session.execute(
        select(CreditLedgerEntry).where(
            CreditLedgerEntry.user_id == str(test_user.id)
        )
    )
    assert ledger.scalars().all() == []

    # Revoke → immediate denial.
    resp = await async_client.post(
        f"/api/shares/{created['id']}/revoke", headers=auth_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_revoked"] is True

    resp = await async_client.get(f"/api/share/{token}")
    assert resp.status_code == 410, resp.text

    # Create/revoke audited once; views audited twice (the successful
    # view and the post-revoke denied attempt).
    for name in ("share_created", "share_revoked"):
        events = await _events(db_session, conv.id, name)
        assert len(events) == 1, (name, events)
        assert events[0].event_metadata["share_id"] == created["id"]
    views = await _events(db_session, conv.id, "share_viewed")
    assert len(views) == 2
    assert sorted(v.status for v in views) == ["failed", "succeeded"]
    denied = next(v for v in views if v.status == "failed")
    assert denied.event_metadata["denied"] == "revoked"
    assert all(v.user_id is None for v in views)


@pytest.mark.asyncio
async def test_share_unknown_token_404_and_visitor_cannot_write(
    async_client, db_session, test_user, auth_headers
):
    conv = await _conversation_with_exchange(db_session, test_user)

    resp = await async_client.get("/api/share/token-inexistente")
    assert resp.status_code == 404, resp.text

    resp = await async_client.post(
        "/api/shares",
        json={"conversation_id": str(conv.id)},
        headers=auth_headers,
    )
    token = resp.json()["token"]

    # A visitor holding only the share token cannot send a message:
    # the chat route requires auth and the token is not a credential.
    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "tentativa do visitante"},
    )
    assert resp.status_code in (401, 403), resp.text
    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "tentativa do visitante"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code in (401, 403), resp.text


@pytest.mark.asyncio
async def test_share_ownership_isolation(
    async_client, db_session, test_user, auth_headers
):
    conv = await _conversation_with_exchange(db_session, test_user)
    resp = await async_client.post(
        "/api/shares",
        json={"conversation_id": str(conv.id)},
        headers=auth_headers,
    )
    share_id = resp.json()["id"]

    # Another user cannot list, revoke, or create shares here.
    other = User(
        email="outro-usuario@example.com",
        password_hash=hash_password("test-password"),
        is_active=True,
    )
    db_session.add(other)
    await db_session.flush()
    other_headers = {
        "Authorization": f"Bearer {create_access_token({'sub': str(other.id)})}"
    }
    resp = await async_client.get(
        "/api/shares",
        params={"conversation_id": str(conv.id)},
        headers=other_headers,
    )
    assert resp.status_code == 404, resp.text
    resp = await async_client.post(
        f"/api/shares/{share_id}/revoke", headers=other_headers
    )
    assert resp.status_code == 404, resp.text
    resp = await async_client.post(
        "/api/shares",
        json={"conversation_id": str(conv.id)},
        headers=other_headers,
    )
    assert resp.status_code == 404, resp.text

    # The owner lists without tokens leaking.
    resp = await async_client.get(
        "/api/shares",
        params={"conversation_id": str(conv.id)},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    listed = resp.json()
    assert len(listed) == 1
    assert "token" not in listed[0]
    assert "token_hash" not in listed[0]


@pytest.mark.asyncio
async def test_share_expiration_denies_view(
    async_client, db_session, test_user, auth_headers
):
    conv = await _conversation_with_exchange(db_session, test_user)
    resp = await async_client.post(
        "/api/shares",
        json={"conversation_id": str(conv.id), "expires_in_days": 1},
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    token = resp.json()["token"]
    assert resp.json()["expires_at"] is not None

    # Force expiry in the past; the next view must be denied.
    from datetime import datetime, timedelta, timezone

    result = await db_session.execute(
        select(Share).where(Share.id == resp.json()["id"])
    )
    share = result.scalar_one()
    share.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    await db_session.flush()

    resp = await async_client.get(f"/api/share/{token}")
    assert resp.status_code == 410, resp.text
    assert "expirou" in resp.json()["detail"]
