"""Add audit_events.error_code (issue #14).

Revision ID: 012_audit_error_code
Revises: 011_compaction_provenance
Create Date: 2026-12-19
"""

import sqlalchemy as sa

from alembic import op

revision = "012_audit_error_code"
down_revision = "011_compaction_provenance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "audit_events",
        sa.Column("error_code", sa.String(length=128), nullable=True),
    )
    op.create_index(
        "ix_audit_events_error_code", "audit_events", ["error_code"]
    )


def downgrade() -> None:
    op.drop_index("ix_audit_events_error_code", table_name="audit_events")
    op.drop_column("audit_events", "error_code")
