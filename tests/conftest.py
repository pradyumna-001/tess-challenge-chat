"""Shared pytest fixtures for the Trilha test suite.

Provides:

- ``postgres_container`` — session-scoped PostgreSQL (testcontainers locally,
  GitHub Actions service container on CI).
- Alembic migrations run once on the test DB before tests run.
- ``db_session`` — function-scoped async SQLAlchemy session; every test
  runs in a transaction that is rolled back afterwards, keeping tests
  isolated without dropping/recreating tables.
- ``client`` — FastAPI TestClient with ``get_db`` overridden to the test
  session.
- Auth fixtures: ``test_user`` (persisted user), ``auth_headers`` (valid
  Bearer JWT), ``override_current_user`` (bypass JWT validation).

Unit tests (tests/unit/) do not request ``db_session`` and therefore never
start Docker. Integration (tests/integration/) and eval (tests/eval/)
tests request ``db_session`` and use the real test database.

Sources: ADR 032 (layered test pattern), ADR 024 (eval harness),
finAgent tests/conftest.py pattern (pytest + pytest-asyncio +
testcontainers[postgres]).
"""

from collections.abc import AsyncGenerator
import os
import subprocess

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

# Import testcontainers only when needed (not on CI)
try:
    from testcontainers.community.postgres import PostgresContainer
except ImportError:
    PostgresContainer = None

from app.main import app
from app.api.deps import get_current_manager
from app.db.session import get_db
from app.core.config import settings
from app.core.security import create_access_token
from app.db.models import Base, User


# ---------------------------------------------------------------------------
# Session-scoped test database (testcontainers locally, GitHub Actions service on CI)
# ---------------------------------------------------------------------------

_postgres_container: "PostgresContainer | None" = None
_test_engine = None
_test_session_factory = None


def _run_alembic_upgrade(database_url: str) -> None:
    """Run ``alembic upgrade head`` via the Alembic Python API.

    The project's local ``alembic/`` directory (migration files) shadows the
    installed ``alembic`` package. We must insert the user site-packages
    (where pip install --user puts packages) at the front of sys.path.
    On Windows, ``site.getsitepackages()`` omits the user site-packages,
    so we explicitly add ``site.getusersitepackages()``.
    """
    import site
    import sys

    # Collect all site-packages directories: system + user
    # On Windows, getsitepackages() omits user site-packages, so we add it explicitly.
    all_sp = list(site.getsitepackages())
    user_sp = site.getusersitepackages()
    if user_sp and user_sp not in all_sp:
        all_sp.append(user_sp)

    # Insert at front so the real alembic package wins over the project's
    # local alembic/ directory (which only contains migration files).
    for sp in reversed(all_sp):
        sys.path.insert(0, sp)

    try:
        from alembic.config import Config
        from alembic import command

        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", database_url)
        command.upgrade(config, "head")
    finally:
        # Remove the paths we added
        for sp in all_sp:
            if sp in sys.path:
                sys.path.remove(sp)


def _is_ci() -> bool:
    """Detect if running in GitHub Actions CI."""
    return os.getenv("CI") == "true" or os.getenv("GITHUB_ACTIONS") == "true"


def _get_ci_database_url() -> tuple[str, str]:
    """Get database URLs from CI environment (GitHub Actions service containers).

    Returns (async_url, alembic_url) for the GitHub Actions postgres service.
    """
    # CI workflow sets these to the service container URLs
    database_url = os.getenv("DATABASE_URL")
    migration_database_url = os.getenv("MIGRATION_DATABASE_URL")

    if not database_url:
        raise RuntimeError("DATABASE_URL not set in CI environment")

    # If MIGRATION_DATABASE_URL not set, derive it from DATABASE_URL
    if not migration_database_url:
        migration_database_url = database_url.replace("postgresql+asyncpg://", "postgresql+psycopg://")

    return database_url, migration_database_url


@pytest.fixture(scope="session")
def postgres_container() -> str:
    """Provide PostgreSQL DATABASE_URL for tests.

    - On CI (GitHub Actions): uses the postgres service container from the workflow.
    - Locally: starts a testcontainers PostgreSQL container.

    Returns the async SQLAlchemy DATABASE_URL. Runs Alembic migrations
    once on the test DB before yielding.
    """
    global _postgres_container, _test_engine, _test_session_factory

    if _is_ci():
        # CI: use GitHub Actions postgres service container
        async_url, alembic_url = _get_ci_database_url()
    else:
        # Local: start testcontainers PostgreSQL
        if PostgresContainer is None:
            raise RuntimeError("testcontainers not installed. Install with: pip install testcontainers[postgres]")

        _postgres_container = PostgresContainer(
            "postgres:15-alpine",
            driver="psycopg2",
        )
        _postgres_container.start()

        # testcontainers returns a sync URL like:
        #   postgresql+psycopg2://test:test@localhost:PORT/test
        sync_url = _postgres_container.get_connection_url()

        # Async URL for SQLAlchemy asyncpg engine AND Alembic (env.py wraps in
        # AsyncEngine, which requires an async driver).
        async_url = sync_url.replace("postgresql+psycopg2://", "postgresql+asyncpg://")
        alembic_url = async_url

    # Point settings at the test DB.
    settings.DATABASE_URL = async_url
    settings.MIGRATION_DATABASE_URL = alembic_url

    # Create async engine + sessionmaker for tests.
    # Use NullPool to avoid connection pooling issues between tests.
    from sqlalchemy.pool import NullPool

    _test_engine = create_async_engine(async_url, echo=False, poolclass=NullPool)
    _test_session_factory = async_sessionmaker(
        bind=_test_engine, class_=AsyncSession, expire_on_commit=False
    )

    # Run Alembic migrations on the test DB (14 tables).
    _run_alembic_upgrade(alembic_url)

    yield async_url

    # Teardown.
    if _test_engine:
        import asyncio

        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
        loop.run_until_complete(_test_engine.dispose())
    if _postgres_container:
        _postgres_container.stop()


# ---------------------------------------------------------------------------
# Function-scoped DB session with per-test transaction rollback
# ---------------------------------------------------------------------------

@pytest.fixture
async def db_session(postgres_container) -> AsyncGenerator[AsyncSession, None]:
    """Provide an async DB session for one test.

    Every test runs inside a transaction that is rolled back when the
    fixture tears down, so tests are isolated without recreating tables.
    """
    async with _test_session_factory() as session:
        await session.begin()
        try:
            yield session
        finally:
            await session.rollback()


# ---------------------------------------------------------------------------
# FastAPI TestClient with get_db overridden to the test session
# ---------------------------------------------------------------------------

@pytest.fixture
def client(db_session) -> TestClient:
    """FastAPI TestClient whose ``get_db`` dependency yields the test session.

    Dependency overrides are cleared after the test to avoid leaking
    between tests.
    """

    async def _yield_db_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = _yield_db_session
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Auth fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
async def test_user(db_session) -> User:
    """Create a test user in the test DB with unique email per test.

    The ``db_session`` fixture rolls back the transaction after each test,
    but we also use a unique email to be extra safe.
    """
    import uuid
    from app.core.security import hash_password

    unique_email = f"test-user-{uuid.uuid4().hex[:8]}@example.com"
    user = User(
        email=unique_email,
        password_hash=hash_password("test-password"),
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


@pytest.fixture
def auth_headers(test_user) -> dict[str, str]:
    """Return ``Authorization`` headers with a valid Bearer JWT for test_user."""
    token = create_access_token({"sub": str(test_user.id)})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def override_current_user(test_user):
    """Override ``get_current_manager`` to return test_user (bypasses JWT).

    Use this in route tests that don't want to deal with JWT tokens.
    Overrides are cleared after the test.
    """

    async def _get_current_manager():
        return test_user

    app.dependency_overrides[get_current_manager] = _get_current_manager
    try:
        yield test_user
    finally:
        app.dependency_overrides.pop(get_current_manager, None)


# ---------------------------------------------------------------------------
# Rate-limit isolation (issue #102)
# ---------------------------------------------------------------------------

class _FakeRateLimitRedis:
    """In-memory stand-in for the rate limiter's Redis client."""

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


@pytest.fixture(autouse=True)
def rate_limit_redis(monkeypatch):
    """Fresh in-memory rate-limit counters for every test.

    Without this, login/signup/chat limits would count against the
    shared TestClient IP / mock user ids in a real Redis (CI runs
    one) and leak between tests. Tests that exercise the limiter
    lower the settings limits and observe the 429 within one test.
    """
    from app.services import rate_limit as rate_limit_service

    fake = _FakeRateLimitRedis()
    monkeypatch.setattr(
        rate_limit_service, "_get_redis_client", lambda: fake
    )
    return fake


# CI probe (temporary, do not merge): surface failure summary as a
# GitHub annotation, since job logs require admin access.
def pytest_terminal_summary(terminalreporter, exitstatus, config):
    failed = terminalreporter.stats.get("failed", []) + terminalreporter.stats.get(
        "error", []
    )
    for report in failed[:5]:
        text = str(getattr(report, "longrepr", ""))[-1500:]
        msg = text.replace("%", "%25").replace("\n", "%0A").replace("\r", "")
        terminalreporter.write_line(
            f"::error title=pytest failure {report.nodeid}::{msg}"
        )
    if not failed and exitstatus != 0:
        terminalreporter.write_line(
            f"::error title=pytest exit {exitstatus}::no failed reports captured"
        )
