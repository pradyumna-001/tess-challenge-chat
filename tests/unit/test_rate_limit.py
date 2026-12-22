"""Rate limiting + demo caps (issue #102).

Unit-level: the Redis client is the in-memory fake installed by the
autouse ``rate_limit_redis`` fixture in tests/conftest.py, so counts
never leak between tests or into a real Redis. Route tests prove the
429 contract (readable detail, Retry-After, audit event) on login,
signup, and chat.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_manager
from app.core.config import Settings, settings
from app.core.security import hash_password
from app.db.models import AuditEvent, User
from app.db.session import get_db
from app.main import app
from app.services.rate_limit import check_rate_limit


class _FakeRedis:
    def __init__(self):
        self.counts = {}
        self.ttls = {}

    async def incr(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def expire(self, key, seconds):
        self.ttls[key] = seconds
        return True

    async def ttl(self, key):
        return self.ttls.get(key, -1)


class _BrokenRedis:
    async def incr(self, key):
        raise ConnectionError("redis down")


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _override_get_db(session):
    async def _get_db():
        yield session

    return _get_db


def _mock_session(user=None):
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = user
    session.execute = AsyncMock(return_value=result)
    session.added = []
    session.add = MagicMock(side_effect=session.added.append)
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()
    return session


# ---------------------------------------------------------------------------
# Config defaults (issue #102 caps + limits)
# ---------------------------------------------------------------------------


def test_demo_and_signup_cap_defaults():
    defaults = Settings.model_fields
    # New signups: US$ 2.00. Demo cap is seeded separately (500).
    assert defaults["CREDIT_DEFAULT_CAP_CENTS"].default == 200
    assert defaults["RATE_LIMIT_LOGIN_MAX"].default == 10
    assert defaults["RATE_LIMIT_LOGIN_WINDOW_SECONDS"].default == 60
    assert defaults["RATE_LIMIT_SIGNUP_MAX"].default == 5
    assert defaults["RATE_LIMIT_SIGNUP_WINDOW_SECONDS"].default == 3600
    assert defaults["RATE_LIMIT_CHAT_MAX"].default == 20
    assert defaults["RATE_LIMIT_CHAT_WINDOW_SECONDS"].default == 3600


# ---------------------------------------------------------------------------
# check_rate_limit mechanics
# ---------------------------------------------------------------------------


async def test_check_rate_limit_blocks_after_limit():
    fake = _FakeRedis()
    for _ in range(3):
        result = await check_rate_limit(
            scope="login", identifier="203.0.113.7", limit=3,
            window_seconds=60, client=fake,
        )
        assert result.allowed
    blocked = await check_rate_limit(
        scope="login", identifier="203.0.113.7", limit=3,
        window_seconds=60, client=fake,
    )
    assert not blocked.allowed
    assert blocked.retry_after_seconds == 60
    # A different identifier has its own window.
    other = await check_rate_limit(
        scope="login", identifier="203.0.113.8", limit=3,
        window_seconds=60, client=fake,
    )
    assert other.allowed
    # Raw IPs never appear in Redis keys.
    assert all("203.0.113" not in key for key in fake.counts)


async def test_check_rate_limit_fail_open_on_redis_error():
    result = await check_rate_limit(
        scope="chat", identifier="user-1", limit=1,
        window_seconds=3600, client=_BrokenRedis(),
    )
    assert result.allowed


async def test_check_rate_limit_zero_limit_disables():
    fake = _FakeRedis()
    for _ in range(5):
        result = await check_rate_limit(
            scope="login", identifier="203.0.113.7", limit=0,
            window_seconds=60, client=fake,
        )
        assert result.allowed
    assert fake.counts == {}


# ---------------------------------------------------------------------------
# Route-level 429 contract
# ---------------------------------------------------------------------------


def test_login_rate_limit_returns_readable_429(client, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_MAX", 2)
    user = User(
        id="user-1", email="alice@example.com",
        password_hash=hash_password("pw"), is_active=True,
    )
    session = _mock_session(user)
    app.dependency_overrides[get_db] = _override_get_db(session)
    try:
        for _ in range(2):
            resp = client.post(
                "/api/auth/login",
                json={"email": "alice@example.com", "password": "pw"},
            )
            assert resp.status_code == 200, resp.text
        resp = client.post(
            "/api/auth/login",
            json={"email": "alice@example.com", "password": "pw"},
        )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 429, resp.text
    assert "Aguarde" in resp.json()["detail"]
    assert int(resp.headers["Retry-After"]) > 0
    events = [o for o in session.added if isinstance(o, AuditEvent)]
    limited = [e for e in events if e.event_name == "rate_limit_exceeded"]
    assert len(limited) == 1
    assert limited[0].status == "failed"
    assert limited[0].event_metadata["scope"] == "login"


def test_signup_rate_limit_returns_429(client, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_SIGNUP_MAX", 1)
    session = _mock_session(None)

    async def _flush():
        for obj in session.added:
            if isinstance(obj, User) and obj.id is None:
                obj.id = "user-new"

    session.flush = AsyncMock(side_effect=_flush)
    app.dependency_overrides[get_db] = _override_get_db(session)
    try:
        first = client.post(
            "/api/auth/register",
            json={"email": "new@example.com", "password": "pw"},
        )
        assert first.status_code == 201, first.text
        second = client.post(
            "/api/auth/register",
            json={"email": "other@example.com", "password": "pw"},
        )
    finally:
        app.dependency_overrides.clear()

    assert second.status_code == 429, second.text
    assert "Aguarde" in second.json()["detail"]
    events = [o for o in session.added if isinstance(o, AuditEvent)]
    assert any(
        e.event_name == "rate_limit_exceeded"
        and e.event_metadata["scope"] == "signup"
        for e in events
    )


async def test_chat_rate_limit_returns_429(client, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_CHAT_MAX", 1)
    # Exhaust the user's hourly window before the route call.
    first = await check_rate_limit(
        scope="chat", identifier="user-123", limit=1, window_seconds=3600
    )
    assert first.allowed

    session = _mock_session(None)

    async def _manager_override():
        return SimpleNamespace(
            id="user-123", email="alice@example.com", is_active=True
        )

    app.dependency_overrides[get_db] = _override_get_db(session)
    app.dependency_overrides[get_current_manager] = _manager_override
    try:
        resp = client.post(
            "/api/chat/new/message", json={"content": "oi"}
        )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 429, resp.text
    assert "Aguarde" in resp.json()["detail"]
    assert int(resp.headers["Retry-After"]) > 0
    events = [o for o in session.added if isinstance(o, AuditEvent)]
    assert any(
        e.event_name == "rate_limit_exceeded"
        and e.event_metadata["scope"] == "chat"
        and e.user_id == "user-123"
        for e in events
    )
