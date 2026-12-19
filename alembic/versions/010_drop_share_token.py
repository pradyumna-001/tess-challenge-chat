"""010_drop_share_token

Drop the plaintext ``shares.token`` column (issue #11, ADR 015): share
links are looked up by SHA-256 hash only, and the raw token is shown
once at creation — it is never stored. The shares table has no rows
yet (no share endpoints existed before #11), so dropping the column
loses nothing.

Revision ID: 010_drop_share_token
Revises: 009_msg_interrupted_superseded
Create Date: 2026-12-19
"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "010_drop_share_token"
down_revision = "009_msg_interrupted_superseded"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_shares_token", table_name="shares")
    op.drop_column("shares", "token")


def downgrade() -> None:
    op.add_column(
        "shares",
        sa.Column("token", sa.String(length=128), nullable=True),
    )
    op.create_index("ix_shares_token", "shares", ["token"], unique=True)
