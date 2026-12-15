"""007_compaction_settings

Create compaction_snapshots and settings tables (auto-compaction state + app settings).

Revision ID: 007_compaction_settings
Revises: 006_ledger_audit
Create Date: 2026-12-15
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "007_compaction_settings"
down_revision = "006_ledger_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "settings",
        sa.Column("key", sa.String(length=128), primary_key=True, nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("is_sensitive", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
    )
    op.create_index("ix_settings_key", "settings", ["key"], unique=False)

    op.create_table(
        "compaction_snapshots",
        sa.Column("id", sa.String(), primary_key=True, nullable=False),
        sa.Column("conversation_id", sa.String(),
                  sa.ForeignKey("conversations.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("snapshot_number", sa.Integer(), nullable=False),  # 1st compaction, 2nd compaction, ...
        sa.Column("compacted_summary", sa.Text(), nullable=True),  # preserve critical facts verbatim
        sa.Column("tokens_before", sa.BigInteger(), nullable=False),
        sa.Column("tokens_after", sa.BigInteger(), nullable=False),
        sa.Column("messages_before", sa.Integer(), nullable=False),
        sa.Column("messages_after", sa.Integer(), nullable=False),
        sa.Column("trigger_reason", sa.String(length=128), nullable=False),  # context_limit | message_count
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
    )
    op.create_index("ix_compaction_snapshots_id", "compaction_snapshots", ["id"], unique=False)
    op.create_index("ix_compaction_snapshots_conversation_id",
                    "compaction_snapshots", ["conversation_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_compaction_snapshots_conversation_id",
                  table_name="compaction_snapshots")
    op.drop_index("ix_compaction_snapshots_id", table_name="compaction_snapshots")
    op.drop_table("compaction_snapshots")
    op.drop_index("ix_settings_key", table_name="settings")
    op.drop_table("settings")
