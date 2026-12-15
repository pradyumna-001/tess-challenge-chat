"""004_tools

Create tool_definitions and tool_calls tables (available tools + per-call execution log).

Revision ID: 004_tools
Revises: 003_documents
Create Date: 2026-12-15
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "004_tools"
down_revision = "003_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tool_definitions",
        sa.Column("id", sa.String(), primary_key=True, nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("input_schema", sa.JSON(), nullable=False),  # JSON Schema for tool input
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
    )
    op.create_index("ix_tool_definitions_id", "tool_definitions", ["id"], unique=False)
    op.create_index("ix_tool_definitions_name", "tool_definitions", ["name"], unique=True)

    op.create_table(
        "tool_calls",
        sa.Column("id", sa.String(), primary_key=True, nullable=False),
        sa.Column("conversation_id", sa.String(),
                  sa.ForeignKey("conversations.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("message_id", sa.String(),
                  sa.ForeignKey("messages.id", ondelete="CASCADE"),
                  nullable=True, index=True),
        sa.Column("tool_definition_id", sa.String(),
                  sa.ForeignKey("tool_definitions.id", ondelete="SET NULL"),
                  nullable=True, index=True),
        sa.Column("tool_name", sa.String(length=128), nullable=False),
        sa.Column("arguments", sa.JSON(), nullable=False),  # structured tool input
        sa.Column("result", sa.JSON(), nullable=True),  # structured tool output
        sa.Column("status", sa.String(length=16), nullable=False),  # started | succeeded | failed | timed_out | denied
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("latency_ms", sa.BigInteger(), nullable=True),
        sa.Column("token_cost", sa.BigInteger(), nullable=True),  # tokens consumed by this tool call
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('started','succeeded','failed','timed_out','denied')",
            name="chk_tool_calls_status",
        ),
    )
    op.create_index("ix_tool_calls_id", "tool_calls", ["id"], unique=False)
    op.create_index("ix_tool_calls_conversation_id", "tool_calls", ["conversation_id"], unique=False)
    op.create_index("ix_tool_calls_status", "tool_calls", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_tool_calls_status", table_name="tool_calls")
    op.drop_index("ix_tool_calls_conversation_id", table_name="tool_calls")
    op.drop_index("ix_tool_calls_id", table_name="tool_calls")
    op.drop_table("tool_calls")
    op.drop_index("ix_tool_definitions_name", table_name="tool_definitions")
    op.drop_index("ix_tool_definitions_id", table_name="tool_definitions")
    op.drop_table("tool_definitions")
