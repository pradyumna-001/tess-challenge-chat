"""Async database session factory.

Resolves ``settings.DATABASE_URL`` lazily so sessions always connect to the
currently-configured database. This matters when ``settings.DATABASE_URL`` is
patched after module import (e.g. tests pointing settings at a test container):
the module-level engine would otherwise stay bound to the placeholder URL read
at import time.
"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings

_engine = None
_engine_url = None
_engine_loop = None


def _get_engine():
    """Create (once) and return the engine for the current DATABASE_URL.

    Re-creates the engine if ``settings.DATABASE_URL`` changed since the last
    call (e.g. tests re-pointing settings at a test container after import),
    or if the running event loop changed: asyncpg pool connections are bound
    to the loop that created them, so an engine cached across loops (the
    test suite runs each test on a fresh loop) hands out dead connections
    and background tasks hang on checkout (main CI red after #137:
    test_first_reply_generates_title starved behind leaked title tasks).
    """
    global _engine, _engine_url, _engine_loop
    url = settings.DATABASE_URL
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if (
        _engine is None
        or _engine_url != url
        or (loop is not None and _engine_loop is not loop)
    ):
        _engine = create_async_engine(url, echo=False, pool_pre_ping=True)
        _engine_url = url
        _engine_loop = loop
    return _engine


# Backward-compatible module-level engine/sessionmaker bound to the URL current
# at import time. Prefer ``session_scope()`` / ``get_db()``, which resolve the
# live URL on every use.
engine = _get_engine()
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@asynccontextmanager
async def session_scope():
    """Yield a session bound to the current ``settings.DATABASE_URL``.

    Re-resolves the engine on every use, so a patched ``DATABASE_URL`` takes
    effect immediately (unlike the import-time-bound ``AsyncSessionLocal``).
    """
    session_factory = async_sessionmaker(
        bind=_get_engine(), class_=AsyncSession, expire_on_commit=False
    )
    async with session_factory() as session:
        try:
            yield session
        finally:
            await session.close()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that yields an async DB session and closes it."""
    async with session_scope() as session:
        yield session


async def init_db() -> None:
    """Create tables on startup (dev convenience).

    In production, schema is managed exclusively by Alembic migrations.
    This is kept only for local smoke testing before M2-02 migrations exist.
    """
    # Import models here to register them with SQLAlchemy metadata.
    from app.db import models  # noqa: F401  # noqa: E402

    async with _get_engine().begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)
