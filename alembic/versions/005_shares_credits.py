"""005_shares_credits

Create shares and credit_accounts tables (read-only conversation sharing + per-user credit account).

Revision ID: 005_shares_credits
Revises: 004_tools
Create Date: 2026-12-15
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "005_shares_credits"
down_revision = "004_tools"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "credit_accounts",
        sa.Column("id", sa.String(), primary_key=True, nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False, unique=True, index=True),
        sa.Column("balance_cents", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("cap_cents", sa.BigInteger(), nullable=False),  # general credit/token cap
        sa.Column("currency", sa.String(length=8), server_default=sa.text("'USD'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
    )
    op.create_index("ix_credit_accounts_id", "credit_accounts", ["id"], unique=False)
    op.create_index("ix_credit_accounts_user_id", "credit_accounts", ["user_id"], unique=True)

    op.create_table(
        "shares",
        sa.Column("id", sa.String(), primary_key=True, nullable=False),
        sa.Column("conversation_id", sa.String(),
                  sa.ForeignKey("conversations.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("owner_user_id", sa.String(),
                  sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("token", sa.String(length=128), nullable=False, unique=True),  # public share token
        sa.Column("token_hash", sa.String(length=128), nullable=False, unique=True, index=True),  # hashed token for lookup
        sa.Column("is_revoked", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),  # optional expiry (max 1 week per e-mail)
    )
    op.create_index("ix_shares_id", "shares", ["id"], unique=False)
    op.create_index("ix_shares_token_hash", "shares", ["token_hash"], unique=False)
    op.create_index("ix_shares_conversation_id", "shares", ["conversation_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_shares_conversation_id", table_name="shares")
    op.drop_index("ix_shares_token_hash", table_name="shares")
    op.drop_index("ix_shares_id", table_name="shares")
    op.drop_table("shares")
    op.drop_index("ix_credit_accounts_user_id", table_name="credit_accounts")
    op.drop_index("ix_credit_accounts_id", table_name="credit_accounts")
    op.drop_table("credit_accounts")
