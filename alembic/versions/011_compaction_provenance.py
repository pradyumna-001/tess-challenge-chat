"""011_compaction_provenance

Add provenance columns to compaction_snapshots (issue #12, ADR 016):
the preserved-facts payload and the message interval the snapshot
summarizes, so the derived context is reconstructible and auditable.

Revision ID: 011_compaction_provenance
Revises: 010_drop_share_token
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision = "011_compaction_provenance"
down_revision = "010_drop_share_token"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "compaction_snapshots",
        sa.Column("preserved_facts", JSONB(), nullable=True),
    )
    op.add_column(
        "compaction_snapshots",
        sa.Column("interval_start_message_id", sa.String(), nullable=True),
    )
    op.add_column(
        "compaction_snapshots",
        sa.Column("interval_end_message_id", sa.String(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("compaction_snapshots", "interval_end_message_id")
    op.drop_column("compaction_snapshots", "interval_start_message_id")
    op.drop_column("compaction_snapshots", "preserved_facts")
