"""Add mcp_tool_registry (issue #45, ADR 023 Tier 4).

Revision ID: 013_mcp_registry
Revises: 012_audit_error_code
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "013_mcp_registry"
down_revision = "012_audit_error_code"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mcp_tool_registry",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("server_id", sa.String(length=128), nullable=False),
        sa.Column("tool_name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("input_schema", JSONB(), nullable=True),
        sa.Column("schema_hash", sa.String(length=128), nullable=False),
        sa.Column(
            "enabled", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "permission_scope",
            sa.String(length=64),
            server_default="authenticated",
            nullable=False,
        ),
        sa.Column(
            "cost_model",
            sa.String(length=64),
            server_default="free",
            nullable=False,
        ),
        sa.Column("last_health_check", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "server_id", "tool_name", name="uq_mcp_server_tool"
        ),
    )
    op.create_index(
        "ix_mcp_tool_registry_server_id", "mcp_tool_registry", ["server_id"]
    )
    op.create_index(
        "ix_mcp_tool_registry_tool_name", "mcp_tool_registry", ["tool_name"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_mcp_tool_registry_tool_name", table_name="mcp_tool_registry"
    )
    op.drop_index(
        "ix_mcp_tool_registry_server_id", table_name="mcp_tool_registry"
    )
    op.drop_table("mcp_tool_registry")
