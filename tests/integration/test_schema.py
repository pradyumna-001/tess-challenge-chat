"""Integration tests verifying the app schema exists in the test DB.

Queries each table via SQLAlchemy ORM to confirm all migrations were applied.
Replaces the subprocess-based alembic test with a DB-query approach that works
with testcontainers PostgreSQL.

Sources: ADR 027 (database schema), ADR 032 (integration tests); mcp_tool_registry added by issue #45; memories by issue #69; connector_grants by issue #46.
"""

import pytest
from sqlalchemy import text

from app.db.models import (
    AuditEvent,
    CompactionSnapshot,
    ConnectorGrant,
    Conversation,
    CreditAccount,
    CreditLedgerEntry,
    Document,
    DocumentChunk,
    Message,
    McpToolRegistry,
    Memory,
    MessagePart,
    Setting,
    Share,
    ToolCall,
    ToolDefinition,
    User,
)

EXPECTED_TABLES = {
    "users": User,
    "conversations": Conversation,
    "messages": Message,
    "message_parts": MessagePart,
    "documents": Document,
    "document_chunks": DocumentChunk,
    "tool_definitions": ToolDefinition,
    "tool_calls": ToolCall,
    "shares": Share,
    "credit_accounts": CreditAccount,
    "credit_ledger_entries": CreditLedgerEntry,
    "audit_events": AuditEvent,
    "compaction_snapshots": CompactionSnapshot,
    "settings": Setting,
    "mcp_tool_registry": McpToolRegistry,
    "memories": Memory,
    "connector_grants": ConnectorGrant,
}

# Tables that should exist (17 app tables + alembic_version)
EXPECTED_TABLE_COUNT = 18


@pytest.mark.asyncio
async def test_all_14_tables_exist(db_session):
    """All app tables (ADR 027 + #45 registry + #69 memories) exist."""
    assert len(EXPECTED_TABLES) == 17, (
        f"Expected 17 tables, got {len(EXPECTED_TABLES)}: {sorted(EXPECTED_TABLES)}"
    )

    for table_name in EXPECTED_TABLES:
        # Check table exists by querying information_schema (works even for empty tables).
        result = await db_session.execute(
            text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = :name"
            ),
            {"name": table_name},
        )
        assert result.scalar() == 1, f"Table {table_name} does not exist"


@pytest.mark.asyncio
async def test_table_count_matches_schema(db_session):
    """Exactly 18 tables exist (17 app tables + alembic_version)."""
    result = await db_session.execute(
        text(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
        )
    )
    count = result.scalar()
    assert count == EXPECTED_TABLE_COUNT, (
        f"Expected {EXPECTED_TABLE_COUNT} tables (17 app + alembic_version), found {count}"
    )


@pytest.mark.asyncio
async def test_users_table_has_required_columns(db_session):
    """users table has id, email, password_hash, is_active columns."""
    result = await db_session.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'users' AND table_schema = 'public'"
        )
    )
    columns = {row[0] for row in result.fetchall()}
    for col in ("id", "email", "password_hash", "is_active", "created_at"):
        assert col in columns, f"users table missing column: {col}"
