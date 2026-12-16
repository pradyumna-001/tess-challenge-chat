"""008_conversation_title_source

Add title_source and title_model columns to conversations for auto-titling (M5-15).

Revision ID: 008_conversation_title_source
Revises: 007_compaction_settings
Create Date: 2026-12-16
"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "008_conversation_title_source"
down_revision = "007_compaction_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add title_source column: 'provisional' | 'generated' | 'manual'
    op.add_column(
        "conversations",
        sa.Column(
            "title_source",
            sa.String(length=32),
            nullable=False,
            server_default="provisional",
        ),
    )

    # Add title_model column to track which model generated the title
    op.add_column(
        "conversations",
        sa.Column("title_model", sa.String(length=128), nullable=True),
    )

    # Add index for filtering by title_source if needed
    op.create_index(
        "ix_conversations_title_source", "conversations", ["title_source"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_conversations_title_source", table_name="conversations")
    op.drop_column("conversations", "title_model")
    op.drop_column("conversations", "title_source")
