"""Integration tests for auth routes with a real test database.

Uses testcontainers PostgreSQL via conftest.py (db_session fixture).
Tests the real login flow, JWT validation, and /me endpoint against a live
PostgreSQL database. Uses httpx.AsyncClient with ASGITransport to run in
the same event loop as the database session.

Sources: ADR 003 (auth), ADR 032 (integration tests with testcontainers).
"""

import pytest
from httpx import AsyncClient, ASGITransport

from app.main import app
from app.db.models import AuditEvent, User
from app.db.session import get_db
from app.core.security import create_access_token


@pytest.fixture
async def async_client(db_session):
    """AsyncClient that uses the test database session via get_db override."""

    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.pop(get_db, None)


async def _login(async_client, email: str, password: str):
    """Helper to post login."""
    return await async_client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )


async def test_login_success_returns_token_and_user(async_client, db_session, test_user):
    """Login with valid credentials returns access_token + user (real DB)."""
    resp = await _login(async_client, test_user.email, "test-password")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "access_token" in body
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == test_user.email
    assert body["user"]["id"] == str(test_user.id)
    assert body["expires_in"] > 0


async def test_login_wrong_password_returns_401(async_client, db_session, test_user):
    """Login with wrong password returns 401 without revealing email existence."""
    resp = await _login(async_client, test_user.email, "wrong-password")
    assert resp.status_code == 401


async def test_login_unknown_email_returns_401(async_client, db_session):
    """Login with unknown email returns 401 (same timing as wrong password)."""
    resp = await _login(async_client, "nobody@example.com", "pw")
    assert resp.status_code == 401


async def test_me_with_valid_token_returns_user(async_client, db_session, test_user):
    """GET /auth/me with valid Bearer token returns the current user."""
    token = create_access_token({"sub": str(test_user.id)})
    resp = await async_client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["id"] == str(test_user.id)
    assert resp.json()["email"] == test_user.email
    assert resp.json()["is_active"] is True


async def test_me_without_token_returns_401(async_client, db_session):
    """GET /auth/me without Authorization header returns 401."""
    resp = await async_client.get("/api/auth/me")
    assert resp.status_code == 401


async def test_me_with_invalid_token_returns_401(async_client, db_session):
    """GET /auth/me with invalid Bearer token returns 401."""
    resp = await async_client.get(
        "/api/auth/me",
        headers={"Authorization": "Bearer invalid.token.here"},
    )
    assert resp.status_code == 401


async def test_auth_login_audit_event_recorded(async_client, db_session, test_user):
    """Successful login records auth_login audit event (succeeded status)."""
    await _login(async_client, test_user.email, "test-password")

    result = await db_session.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(AuditEvent).where(
            AuditEvent.event_name == "auth_login"
        )
    )
    events = result.scalars().all()
    assert len(events) >= 1
    assert any(e.status == "succeeded" for e in events), [e.status for e in events]
    assert any(str(e.user_id) == str(test_user.id) for e in events)
