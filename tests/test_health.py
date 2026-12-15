"""Route-level tests for app.api.routes.health.

Uses FastAPI TestClient with dependency overrides for the database session
and mocks for the external clients (Redis, NVIDIA OpenAI). No live
PostgreSQL/Redis/NVIDIA required. Covers /api/health returning 200 when all
deps healthy and 503 when any one dep is unhealthy (ADR 030 deep health
check, Option A strict).

The Tavily check is key-presence only (no network), so it is controlled
by settings.TAVILY_API_KEY.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.db.session import get_db
from app.main import app


def _mock_db_session(healthy=True):
    """Build an AsyncMock session supporting execute()/add()/commit()."""
    session = AsyncMock()
    result = MagicMock()
    if healthy:
        session.execute = AsyncMock(return_value=result)
    else:
        session.execute = AsyncMock(side_effect=Exception("db down"))
    session.add = MagicMock()
    session.commit = AsyncMock()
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


def _set_tavily_key(value):
    settings.TAVILY_API_KEY = value


def test_health_200_when_all_deps_healthy(client):
    """All dependencies ok → HTTP 200, status "ok"."""
    db_session = _mock_db_session(healthy=True)
    app.dependency_overrides[get_db] = _override_get_db(db_session)

    mock_redis = AsyncMock()
    mock_redis.ping = AsyncMock(return_value=True)
    mock_redis.close = AsyncMock()
    mock_redis_class = MagicMock()
    mock_redis_class.from_url = MagicMock(return_value=mock_redis)

    mock_openai = AsyncMock()
    mock_openai.models.list = AsyncMock(return_value=MagicMock())
    mock_openai.close = AsyncMock()
    mock_openai_class = MagicMock(return_value=mock_openai)

    _set_tavily_key("tvly-real-key")
    try:
        with patch("app.api.routes.health.Redis", mock_redis_class), patch(
            "app.api.routes.health.AsyncOpenAI", mock_openai_class
        ):
            resp = client.get("/api/health")
    finally:
        app.dependency_overrides.clear()
        _set_tavily_key(None)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["dependencies"]["db"]["status"] == "ok"
    assert body["dependencies"]["redis"]["status"] == "ok"
    assert body["dependencies"]["llm"]["status"] == "ok"
    assert body["dependencies"]["tools"]["status"] == "ok"
    assert "latency_ms" in body


def test_health_503_when_db_unhealthy(client):
    """DB down → HTTP 503, status "degraded"."""
    db_session = _mock_db_session(healthy=False)
    app.dependency_overrides[get_db] = _override_get_db(db_session)

    mock_redis = AsyncMock()
    mock_redis.ping = AsyncMock(return_value=True)
    mock_redis.close = AsyncMock()
    mock_redis_class = MagicMock()
    mock_redis_class.from_url = MagicMock(return_value=mock_redis)

    mock_openai = AsyncMock()
    mock_openai.models.list = AsyncMock(return_value=MagicMock())
    mock_openai.close = AsyncMock()
    mock_openai_class = MagicMock(return_value=mock_openai)

    _set_tavily_key("tvly-real-key")
    try:
        with patch("app.api.routes.health.Redis", mock_redis_class), patch(
            "app.api.routes.health.AsyncOpenAI", mock_openai_class
        ):
            resp = client.get("/api/health")
    finally:
        app.dependency_overrides.clear()
        _set_tavily_key(None)

    assert resp.status_code == 503, resp.text
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["db"]["status"] == "unhealthy"
    assert body["dependencies"]["db"]["error"] == "Exception"


def test_health_503_when_redis_unhealthy(client):
    """Redis down → HTTP 503, status "degraded", db still ok."""
    db_session = _mock_db_session(healthy=True)
    app.dependency_overrides[get_db] = _override_get_db(db_session)

    mock_redis = AsyncMock()
    mock_redis.ping = AsyncMock(side_effect=Exception("redis down"))
    mock_redis.close = AsyncMock()
    mock_redis_class = MagicMock()
    mock_redis_class.from_url = MagicMock(return_value=mock_redis)

    mock_openai = AsyncMock()
    mock_openai.models.list = AsyncMock(return_value=MagicMock())
    mock_openai.close = AsyncMock()
    mock_openai_class = MagicMock(return_value=mock_openai)

    _set_tavily_key("tvly-real-key")
    try:
        with patch("app.api.routes.health.Redis", mock_redis_class), patch(
            "app.api.routes.health.AsyncOpenAI", mock_openai_class
        ):
            resp = client.get("/api/health")
    finally:
        app.dependency_overrides.clear()
        _set_tavily_key(None)

    assert resp.status_code == 503, resp.text
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["db"]["status"] == "ok"
    assert body["dependencies"]["redis"]["status"] == "unhealthy"


def test_health_503_when_llm_unhealthy(client):
    """NVIDIA NIM unreachable → HTTP 503, llm unhealthy."""
    db_session = _mock_db_session(healthy=True)
    app.dependency_overrides[get_db] = _override_get_db(db_session)

    mock_redis = AsyncMock()
    mock_redis.ping = AsyncMock(return_value=True)
    mock_redis.close = AsyncMock()
    mock_redis_class = MagicMock()
    mock_redis_class.from_url = MagicMock(return_value=mock_redis)

    mock_openai = AsyncMock()
    mock_openai.models.list = AsyncMock(side_effect=Exception("nim down"))
    mock_openai.close = AsyncMock()
    mock_openai_class = MagicMock(return_value=mock_openai)

    _set_tavily_key("tvly-real-key")
    try:
        with patch("app.api.routes.health.Redis", mock_redis_class), patch(
            "app.api.routes.health.AsyncOpenAI", mock_openai_class
        ):
            resp = client.get("/api/health")
    finally:
        app.dependency_overrides.clear()
        _set_tavily_key(None)

    assert resp.status_code == 503, resp.text
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["llm"]["status"] == "unhealthy"


def test_health_503_when_tavily_key_missing(client):
    """Tavily API key missing → tools unhealthy → HTTP 503."""
    db_session = _mock_db_session(healthy=True)
    app.dependency_overrides[get_db] = _override_get_db(db_session)

    mock_redis = AsyncMock()
    mock_redis.ping = AsyncMock(return_value=True)
    mock_redis.close = AsyncMock()
    mock_redis_class = MagicMock()
    mock_redis_class.from_url = MagicMock(return_value=mock_redis)

    mock_openai = AsyncMock()
    mock_openai.models.list = AsyncMock(return_value=MagicMock())
    mock_openai.close = AsyncMock()
    mock_openai_class = MagicMock(return_value=mock_openai)

    _set_tavily_key(None)
    try:
        with patch("app.api.routes.health.Redis", mock_redis_class), patch(
            "app.api.routes.health.AsyncOpenAI", mock_openai_class
        ):
            resp = client.get("/api/health")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 503, resp.text
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["tools"]["status"] == "unhealthy"
    assert body["dependencies"]["tools"]["error"] == "TAVILY_API_KEY not configured"
