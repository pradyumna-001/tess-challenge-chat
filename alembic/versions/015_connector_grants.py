"""Add connector_grants (Google Drive OAuth, issue #46).

Revision ID: 015_connector_grants
Revises: 014_memories
Create Date: 2026-12-22
"""

import sqlalchemy as sa

from alembic import op

revision = "015_connector_grants"
down_revision = "014_memories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "connector_grants",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("access_token_encrypted", sa.Text(), nullable=False, server_default=""),
        sa.Column("refresh_token_encrypted", sa.Text(), nullable=True),
        sa.Column("scope", sa.String(length=512), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.UniqueConstraint("user_id", "provider", name="uq_connector_grants_user_provider"),
    )
    op.create_index("ix_connector_grants_user_id", "connector_grants", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_connector_grants_user_id", table_name="connector_grants")
    op.drop_table("connector_grants")
