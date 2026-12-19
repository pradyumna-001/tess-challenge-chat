"""009_message_interrupted_superseded

Add interrupted/superseded flags to messages for cancel + edit-and-
regenerate (issue #65): cancelled generations persist their partial
reply marked interrupted; replies replaced by an edit are superseded
(excluded from the visible thread, kept for audit).

Revision ID: 009_message_interrupted_superseded
Revises: 008_conversation_title_source
Create Date: 2026-12-19
"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "009_message_interrupted_superseded"
down_revision = "008_conversation_title_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column(
            "interrupted",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "messages",
        sa.Column(
            "superseded",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("messages", "superseded")
    op.drop_column("messages", "interrupted")
