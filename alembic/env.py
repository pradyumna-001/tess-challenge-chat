"""Alembic environment configuration for async SQLAlchemy.

Supports both online (connected to DB) and offline (SQL generation)
migration modes. The database URL is resolved from the `DATABASE_URL`
environment variable or the `-x database_url=...` Alembic option.
"""

from logging.config import fileConfig
from typing import Any

from sqlalchemy import engine_from_config, pool
from sqlalchemy.ext.asyncio import AsyncEngine

from alembic import context

# Alembic Config object, provides access to .ini values
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Target metadata — populated once app.db.models exists (M2-02).
# Set to None for now; migrations import models explicitly.
target_metadata = None


def get_database_url() -> str:
    """Resolve the database URL from Alembic -x option or environment.

    Priority:
      1. Alembic -x database_url=... (command line override)
      2. DATABASE_URL environment variable
      3. .ini placeholder value (used only when nothing else is set)
    """
    import os

    # Check for -x database_url=... passed on the command line
    cmd_url = config.get_main_option("sqlalchemy.url")
    env_url = os.getenv("DATABASE_URL")

    # Command-line -x override takes precedence
    if cmd_url:
        return cmd_url

    # Environment variable takes precedence over .ini placeholder
    if env_url:
        return env_url

    # Fall back to .ini value
    ini_url = config.get_main_option("sqlalchemy.url")
    if ini_url:
        return ini_url

    raise RuntimeError(
        "DATABASE_URL is not set. Provide it via environment, "
        ".env file, or `alembic -x database_url=<url> upgrade head`."
    )


def get_url() -> str:
    return get_database_url()


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    Generates SQL without connecting to the database. Uses a NullPool
    so no DBAPI connection is required.
    """
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    """Run migrations in 'online' mode with an async engine.

    Connects to the database and runs migrations within an async
    SQLAlchemy connection.
    """
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_url()

    connectable = AsyncEngine(
        engine_from_config(
            configuration,
            prefix="sqlalchemy.",
            poolclass=pool.NullPool,
            future=True,
        )
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def do_run_migrations(connection: Any, target_metadata: Any = None) -> None:
    """Run migrations within a sync connection context (used by async wrapper)."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    import asyncio

    asyncio.run(run_migrations_online())
