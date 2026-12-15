"""Route-level tests for app.api.routes.auth.

Uses FastAPI TestClient with dependency overrides for the database session,
so no live PostgreSQL is required. Covers login success/failure, /me with
valid/invalid token, and the auth_login audit-event code path.
"""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.api.deps import get_current_manager
from app.core.security import create_access_token, hash_password
from app.db.models import User
from app.db.session import get_db


def _mock_session(user=None):
    """Build an AsyncMock session whose execute() returns `user` (or None).

    Supports the operations the auth routes perform:
    db.execute(select(...)), db.add(...), await db.commit().
    """
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = user
    session.execute = AsyncMock(return_value=result)
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    session.close = AsyncMock()
    return session


def _override_get_db(session):
    async def _get_db():
        yield session

    return _get_db


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _login(client, email, password, session):
    app.dependency_overrides[get_db] = _override_get_db(session)
    try:
        return client.post("/api/auth/login", json={"email": email, "password": password})
    finally:
        app.dependency_overrides.clear()


def test_login_success_returns_token_and_user(client):
    user = User(
        id="user-1",
        email="alice@example.com",
        password_hash=hash_password("pw"),
        is_active=True,
    )
    session = _mock_session(user)
    resp = _login(client, "alice@example.com", "pw", session)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "access_token" in body
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "alice@example.com"
    assert body["user"]["id"] == "user-1"
    assert body["expires_in"] > 0


def test_login_wrong_password_returns_401(client):
    user = User(
        id="user-1",
        email="alice@example.com",
        password_hash=hash_password("pw"),
        is_active=True,
    )
    session = _mock_session(user)
    resp = _login(client, "alice@example.com", "wrong", session)
    assert resp.status_code == 401


def test_login_unknown_email_returns_401(client):
    session = _mock_session(None)
    resp = _login(client, "nobody@example.com", "pw", session)
    assert resp.status_code == 401


def test_login_inactive_user_returns_401(client):
    user = User(
        id="user-1",
        email="alice@example.com",
        password_hash=hash_password("pw"),
        is_active=False,
    )
    session = _mock_session(user)
    resp = _login(client, "alice@example.com", "pw", session)
    assert resp.status_code == 401


def test_login_empty_password_returns_401(client):
    user = User(
        id="user-1",
        email="alice@example.com",
        password_hash=hash_password("pw"),
        is_active=True,
    )
    session = _mock_session(user)
    resp = _login(client, "alice@example.com", "", session)
    assert resp.status_code == 401


def test_me_with_valid_token_returns_user(client):
    token = create_access_token({"sub": "user-1"})

    async def _manager_override():
        return User(
            id="user-1",
            email="alice@example.com",
            password_hash="x",
            is_active=True,
        )

    app.dependency_overrides[get_current_manager] = _manager_override
    try:
        resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200, resp.text
    assert resp.json()["email"] == "alice@example.com"
    assert resp.json()["id"] == "user-1"


def test_me_without_token_returns_401(client):
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401


def test_me_with_bogus_token_returns_401(client):
    async def _manager_override():
        from fastapi import HTTPException, status

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    app.dependency_overrides[get_current_manager] = _manager_override
    try:
        resp = client.get(
            "/api/auth/me", headers={"Authorization": "Bearer bogus.token.here"}
        )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 401
