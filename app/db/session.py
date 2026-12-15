"""Async database session factory.

Creates the SQLAlchemy async engine from `settings.DATABASE_URL` and
provides an async sessionmaker dependency for FastAPI route handlers.
"""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that yields an async DB session and closes it."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


async def init_db() -> None:
    """Create tables on startup (dev convenience).

    In production, schema is managed exclusively by Alembic migrations.
    This is kept only for local smoke testing before M2-02 migrations exist.
    """
    # Import models here to register them with SQLAlchemy metadata.
    from app.db import models  # noqa: F401  # noqa: E402

    async with engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)
