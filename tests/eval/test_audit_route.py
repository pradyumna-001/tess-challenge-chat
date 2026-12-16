"""Route tests for GET /conversations/{id}/audit (issue #92, M4-08).

Owner sees the conversation's audit trail in chronological order; a
non-owner gets 404 (indistinguishable from a missing conversation).
"""
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import create_access_token
from app.db.models import AuditEvent, Conversation, User
from app.db.session import get_db
from app.main import app


async def _make_user(db_session, tag):
    user = User(
        email=f"audit-route-{tag}-{uuid.uuid4().hex[:8]}@example.com",
        password_hash="x",
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


async def _get_audit(db_session, user, conv_id):
    async def _gen():
        yield db_session

    app.dependency_overrides[get_db] = _gen
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.get(
                f"/api/conversations/{conv_id}/audit",
                headers={
                    "Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"
                },
            )
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_owner_sees_trail_non_owner_gets_404(db_session):
    owner = await _make_user(db_session, "owner")
    other = await _make_user(db_session, "other")
    conv = Conversation(user_id=str(owner.id))
    db_session.add(conv)
    await db_session.flush()
    db_session.add_all(
        [
            AuditEvent(
                event_name="message_sent",
                user_id=str(owner.id),
                conversation_id=str(conv.id),
                correlation_id="corr-1",
                status="succeeded",
            ),
            AuditEvent(
                event_name="message_completed",
                user_id=str(owner.id),
                conversation_id=str(conv.id),
                correlation_id="corr-1",
                status="succeeded",
                tokens_used=42,
                cost_cents=3,
            ),
        ]
    )
    await db_session.flush()

    res = await _get_audit(db_session, owner, str(conv.id))
    assert res.status_code == 200
    events = res.json()
    assert [e["event_name"] for e in events] == ["message_sent", "message_completed"]
    assert events[1]["tokens_used"] == 42

    res = await _get_audit(db_session, other, str(conv.id))
    assert res.status_code == 404
