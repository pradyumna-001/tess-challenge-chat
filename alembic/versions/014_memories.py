"""Add memories (MAGMA-lite cross-conversation memory, issue #69).

Revision ID: 014_memories
Revises: 013_mcp_registry
Create Date: 2026-12-21
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "014_memories"
down_revision = "013_mcp_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memories",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("fact", sa.Text(), nullable=False),
        sa.Column(
            "category",
            sa.String(length=32),
            server_default="context",
            nullable=False,
        ),
        sa.Column("entities", JSONB(), nullable=True),
        sa.Column(
            "source_conversation_id",
            sa.String(),
            sa.ForeignKey("conversations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "source_message_id",
            sa.String(),
            sa.ForeignKey("messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("embedding", JSONB(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="active",
            nullable=False,
        ),
        sa.Column(
            "superseded_by_id",
            sa.String(),
            sa.ForeignKey("memories.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
        sa.CheckConstraint(
            "status IN ('active','superseded','deleted')",
            name="chk_memories_status",
        ),
        sa.CheckConstraint(
            "category IN ('identity','preference','context','project')",
            name="chk_memories_category",
        ),
    )
    op.create_index("ix_memories_user_id", "memories", ["user_id"])
    op.create_index("ix_memories_status", "memories", ["status"])
    op.create_index(
        "ix_memories_source_conversation_id",
        "memories",
        ["source_conversation_id"],
    )
    op.create_index(
        "ix_memories_source_message_id", "memories", ["source_message_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_memories_source_message_id", table_name="memories")
    op.drop_index(
        "ix_memories_source_conversation_id", table_name="memories"
    )
    op.drop_index("ix_memories_status", table_name="memories")
    op.drop_index("ix_memories_user_id", table_name="memories")
    op.drop_table("memories")
