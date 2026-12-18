"""Route-level tests for app.api.routes.auth.

Uses FastAPI TestClient with dependency overrides for the database session,
so no live PostgreSQL is required. Covers login success/failure, /me with
valid/invalid token, the auth_login audit-event code path, and minimal
self-registration (issue #48): 201/409/400, audit event, no plaintext
password, and immediate login after registering.
"""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.api.deps import get_current_manager
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import AuditEvent, User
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


# ---------------------------------------------------------------------------
# Self-registration (issue #48, option C)
# ---------------------------------------------------------------------------


def _register(client, payload, session):
    app.dependency_overrides[get_db] = _override_get_db(session)
    try:
        return client.post("/api/auth/register", json=payload)
    finally:
        app.dependency_overrides.clear()


def _register_session(existing_user=None):
    """Mock session for register.

    execute() finds `existing_user` (or None); flush() assigns an id to
    the added User the way the database UUID default would.
    """
    session = _mock_session(existing_user)
    added = []
    session.add = MagicMock(side_effect=added.append)

    async def _flush():
        for obj in added:
            if isinstance(obj, User) and obj.id is None:
                obj.id = "user-new"

    session.flush = AsyncMock(side_effect=_flush)
    session.rollback = AsyncMock()
    return session, added


def test_register_success_returns_201_and_user(client):
    session, _ = _register_session()
    resp = _register(
        client, {"email": "New@Example.com", "password": "pw"}, session
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["user"]["id"] == "user-new"
    assert body["user"]["email"] == "new@example.com"
    assert body["user"]["is_active"] is True


def test_register_records_auth_login_audit_and_hashes_password(client):
    session, added = _register_session()
    resp = _register(
        client, {"email": "new@example.com", "password": "pw"}, session
    )
    assert resp.status_code == 201, resp.text

    users = [obj for obj in added if isinstance(obj, User)]
    events = [obj for obj in added if isinstance(obj, AuditEvent)]
    assert len(users) == 1
    assert len(events) == 1
    assert events[0].event_name == "auth_login"
    assert events[0].status == "succeeded"
    assert events[0].user_id == "user-new"

    # The plaintext password is nowhere: only a bcrypt hash is stored.
    assert users[0].password_hash != "pw"
    assert verify_password("pw", users[0].password_hash)
    assert "pw" not in (events[0].error_message or "")
    assert "pw" not in str(events[0].event_metadata or {})


def test_register_duplicate_email_returns_409(client):
    existing = User(
        id="user-1",
        email="alice@example.com",
        password_hash=hash_password("pw"),
        is_active=True,
    )
    session, added = _register_session(existing)
    resp = _register(
        client, {"email": "alice@example.com", "password": "pw"}, session
    )
    assert resp.status_code == 409
    assert [obj for obj in added if isinstance(obj, User)] == []


def test_register_missing_email_returns_400(client):
    session, _ = _register_session()
    resp = _register(client, {"password": "pw"}, session)
    assert resp.status_code == 400


def test_register_missing_password_returns_400(client):
    session, _ = _register_session()
    resp = _register(client, {"email": "new@example.com"}, session)
    assert resp.status_code == 400


def test_register_invalid_email_returns_400(client):
    session, _ = _register_session()
    resp = _register(
        client, {"email": "not-an-email", "password": "pw"}, session
    )
    assert resp.status_code == 400


class _FakeAuthSession:
    """Minimal stateful session storing one user + audit events.

    Lets a register call and a following login call share state, the way
    a real database would, without parsing SQLAlchemy statements.
    """

    def __init__(self):
        self.user = None
        self.added = []

    async def execute(self, stmt):
        result = MagicMock()
        result.scalar_one_or_none.return_value = self.user
        return result

    def add(self, obj):
        self.added.append(obj)
        if isinstance(obj, User):
            self.user = obj

    async def flush(self):
        if self.user is not None and self.user.id is None:
            self.user.id = "user-new"

    async def commit(self):
        pass

    async def rollback(self):
        pass


def test_register_then_login_immediately(client):
    session = _FakeAuthSession()
    app.dependency_overrides[get_db] = _override_get_db(session)
    try:
        register_resp = client.post(
            "/api/auth/register",
            json={"email": "new@example.com", "password": "pw"},
        )
        assert register_resp.status_code == 201, register_resp.text

        login_resp = client.post(
            "/api/auth/login",
            json={"email": "new@example.com", "password": "pw"},
        )
        assert login_resp.status_code == 200, login_resp.text
        assert "access_token" in login_resp.json()
    finally:
        app.dependency_overrides.clear()
