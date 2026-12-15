"""002_messages

Create messages and message_parts tables (per-conversation timeline + role parts).

Revision ID: 002_messages
Revises: 001_users_conversations
Create Date: 2026-12-15
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "002_messages"
down_revision = "001_users_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "messages",
        sa.Column("id", sa.String(), primary_key=True, nullable=False),
        sa.Column("conversation_id", sa.String(),
                  sa.ForeignKey("conversations.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("role", sa.String(length=32), nullable=False),  # user | assistant | system | tool
        sa.Column("order_number", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        # Monotonic order per conversation: no two messages share the same order.
        sa.UniqueConstraint("conversation_id", "order_number",
                            name="uq_messages_conversation_id_order_number"),
    )
    op.create_index("ix_messages_id", "messages", ["id"], unique=False)
    op.create_index("ix_messages_conversation_id_order_number",
                    "messages", ["conversation_id", "order_number"], unique=False)

    op.create_table(
        "message_parts",
        sa.Column("id", sa.String(), primary_key=True, nullable=False),
        sa.Column("message_id", sa.String(),
                  sa.ForeignKey("messages.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("type", sa.String(length=32), nullable=False),  # text | tool_call | tool_result | image | document
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("content_json", sa.JSON(), nullable=True),  # structured payload (citations, tool args, etc.)
        sa.Column("order_index", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
    )
    op.create_index("ix_message_parts_id", "message_parts", ["id"], unique=False)
    op.create_index("ix_message_parts_message_id_order_index",
                    "message_parts", ["message_id", "order_index"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_message_parts_message_id_order_index", table_name="message_parts")
    op.drop_index("ix_message_parts_id", table_name="message_parts")
    op.drop_table("message_parts")
    op.drop_index("ix_messages_conversation_id_order_number", table_name="messages")
    op.drop_index("ix_messages_id", table_name="messages")
    op.drop_table("messages")
