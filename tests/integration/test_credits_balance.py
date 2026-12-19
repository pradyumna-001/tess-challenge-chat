"""Integration tests for GET /credits (issue #23).

The balance snapshot mirrors the reserve gate: available is cap plus
the (non-positive) spent balance, and cap_reached flips when the
remainder cannot cover the next turn's reserve.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.core.security import create_access_token
from app.db.models import CreditAccount
from app.db.session import get_db
from app.main import app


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


@pytest.mark.asyncio
async def test_credits_fresh_account_full_balance(
    async_client, db_session, test_user, auth_headers
):
    resp = await async_client.get("/api/credits", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["cap_cents"] == settings.CREDIT_DEFAULT_CAP_CENTS
    assert body["available_cents"] == settings.CREDIT_DEFAULT_CAP_CENTS
    assert body["spent_cents"] == 0
    assert body["cap_reached"] is False


@pytest.mark.asyncio
async def test_credits_cap_reached_when_remainder_below_reserve(
    async_client, db_session, test_user, auth_headers
):
    account = CreditAccount(
        user_id=str(test_user.id),
        balance_cents=-(settings.CREDIT_DEFAULT_CAP_CENTS - 2),
        cap_cents=settings.CREDIT_DEFAULT_CAP_CENTS,
    )
    db_session.add(account)
    await db_session.flush()

    resp = await async_client.get("/api/credits", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available_cents"] == 2
    assert body["spent_cents"] == settings.CREDIT_DEFAULT_CAP_CENTS - 2
    assert body["cap_reached"] is True


@pytest.mark.asyncio
async def test_credits_requires_auth(async_client):
    resp = await async_client.get("/api/credits")
    assert resp.status_code in (401, 403), resp.text
