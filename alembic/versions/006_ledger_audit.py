"""006_ledger_audit

Create credit_ledger_entries and audit_events tables (append-only ledger + full flow audit).

Revision ID: 006_ledger_audit
Revises: 005_shares_credits
Create Date: 2026-12-15
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "006_ledger_audit"
down_revision = "005_shares_credits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "credit_ledger_entries",
        sa.Column("id", sa.String(), primary_key=True, nullable=False),
        sa.Column("account_id", sa.String(),
                  sa.ForeignKey("credit_accounts.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("user_id", sa.String(), nullable=False, index=True),
        sa.Column("conversation_id", sa.String(), nullable=True, index=True),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),  # positive = credit, negative = debit
        sa.Column("balance_after_cents", sa.BigInteger(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False, unique=True),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=True),  # model, tool, tokens, latency when applicable
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        # Append-only: UPDATE/DELETE are blocked at the application layer.
    )
    op.create_index("ix_credit_ledger_entries_id", "credit_ledger_entries", ["id"], unique=False)
    op.create_index("ix_credit_ledger_entries_account_id_created_at",
                    "credit_ledger_entries", ["account_id", "created_at"], unique=False)

    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(), primary_key=True, nullable=False),
        sa.Column("event_name", sa.String(length=64), nullable=False, index=True),  # fixed taxonomy
        sa.Column("user_id", sa.String(), nullable=True, index=True),
        sa.Column("conversation_id", sa.String(), nullable=True, index=True),
        sa.Column("correlation_id", sa.String(length=128), nullable=False, index=True),  # flow reconstruction
        sa.Column("status", sa.String(length=32), nullable=False),  # ok | error | blocked | degraded
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("tool_name", sa.String(length=128), nullable=True),
        sa.Column("tokens_used", sa.BigInteger(), nullable=True),
        sa.Column("cost_cents", sa.BigInteger(), nullable=True),
        sa.Column("latency_ms", sa.BigInteger(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=True),  # PII-masked extra context
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        # Append-only: UPDATE/DELETE are blocked at the application layer.
    )
    op.create_index("ix_audit_events_id", "audit_events", ["id"], unique=False)
    op.create_index("ix_audit_events_correlation_id", "audit_events", ["correlation_id"], unique=False)
    op.create_index("ix_audit_events_event_name", "audit_events", ["event_name"], unique=False)
    op.create_index("ix_audit_events_conversation_id", "audit_events", ["conversation_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_audit_events_conversation_id", table_name="audit_events")
    op.drop_index("ix_audit_events_event_name", table_name="audit_events")
    op.drop_index("ix_audit_events_correlation_id", table_name="audit_events")
    op.drop_index("ix_audit_events_id", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("ix_credit_ledger_entries_account_id_created_at",
                  table_name="credit_ledger_entries")
    op.drop_index("ix_credit_ledger_entries_id", table_name="credit_ledger_entries")
    op.drop_table("credit_ledger_entries")
