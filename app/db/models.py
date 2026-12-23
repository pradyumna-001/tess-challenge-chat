"""SQLAlchemy 2.0 models — derived from Alembic migrations (16 tables).

Source of truth for schema is the Alembic version files; these models mirror them
for ORM access. Derivatives (models) can be regenerated; migrations are the
authoritative DDL.
"""

import re
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _uuid() -> str:
    return str(uuid.uuid4())


# --- Audit normalization (issue #14) ---------------------------------------
# Every AuditEvent construction passes through these helpers (see
# AuditEvent.__init__), so no caller can persist an event without a
# correlation id, with a secret/PII payload, or with a failure that
# carries no error code. Sanitization is deliberately conservative:
# diagnostics (ids, counts, tool/model names, sanitized URLs) survive;
# emails, credentials, bearer/JWT/API-key material and long hex tokens
# do not.

_AUDIT_SECRET_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "cookie",
    "session",
    "email",
)
# Token *metrics* (tokens_before, tokens_estimated, ...) are audit
# diagnostics, not credentials: only credential-shaped token keys mask.
_AUDIT_TOKEN_KEYS = {
    "token",
    "share_token",
    "access_token",
    "refresh_token",
    "auth_token",
    "id_token",
}
_AUDIT_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_AUDIT_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_AUDIT_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_AUDIT_API_KEY_RE = re.compile(
    r"\b(?:sk|tvly|nvapi|xai|ghp|github_pat)-[A-Za-z0-9_\-]{8,}\b"
)
_AUDIT_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization)\b\s*[:=]\s*\S+"
)
_AUDIT_LONG_HEX_RE = re.compile(r"\b[a-fA-F0-9]{32,}\b")
_AUDIT_URL_QUERY_RE = re.compile(r"(https?://[^\s?#]+)\?[^\s]*")
_AUDIT_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_:\-]{2,127}$")


def _ensure_correlation_id(value: Any) -> str:
    """Non-empty correlation id for every audit event (issue #14)."""
    text = str(value or "").strip()[:128]
    return text or _uuid()


def _sanitize_audit_text(value: Any, *, limit: int = 500) -> str | None:
    if value is None:
        return None
    text = value if isinstance(value, str) else str(value)
    text = _AUDIT_EMAIL_RE.sub("[email masked]", text)
    text = _AUDIT_BEARER_RE.sub("Bearer [masked]", text)
    text = _AUDIT_JWT_RE.sub("[masked]", text)
    text = _AUDIT_API_KEY_RE.sub("[masked]", text)
    text = _AUDIT_ASSIGNMENT_RE.sub(lambda m: f"{m.group(1)}=[masked]", text)
    text = _AUDIT_URL_QUERY_RE.sub(r"\1?[masked]", text)
    text = _AUDIT_LONG_HEX_RE.sub("[masked]", text)
    return text[:limit]


def _sanitize_audit_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _sanitize_audit_text(value)
    if isinstance(value, dict):
        return _sanitize_audit_metadata(value)
    if isinstance(value, (list, tuple)):
        return [_sanitize_audit_value(item) for item in value]
    return _sanitize_audit_text(str(value))


def _sanitize_audit_metadata(metadata: Any) -> dict | None:
    if not isinstance(metadata, dict):
        return None
    sanitized: dict[str, Any] = {}
    for key, value in metadata.items():
        key_text = str(key)
        lowered = key_text.lower()
        if lowered in _AUDIT_TOKEN_KEYS or any(
            part in lowered for part in _AUDIT_SECRET_KEY_PARTS
        ):
            sanitized[key_text] = "[masked]"
        elif lowered.endswith(("_sha256", "_hash")) and isinstance(value, str):
            # Content hashes are provenance, not secrets (issue #65
            # edit audit stores the previous-content sha256).
            sanitized[key_text] = value[:128]
        else:
            sanitized[key_text] = _sanitize_audit_value(value)
    return sanitized


def _derive_audit_error_code(
    status: Any,
    error_message: str | None,
    metadata: dict | None,
    provided: Any = None,
) -> str | None:
    """Stable machine-readable code for failed events (issue #14)."""
    if str(status or "") != "failed":
        return None
    for candidate in (
        provided,
        (metadata or {}).get("error_code"),
        (metadata or {}).get("error_type"),
    ):
        code = str(candidate or "").strip().lower()
        if _AUDIT_CODE_RE.match(code):
            return code[:128]
    message = (error_message or "").strip()
    lowered = message.lower()
    if _AUDIT_CODE_RE.match(lowered):
        return lowered[:128]
    if "credit cap" in lowered or "credit_cap_reached" in lowered:
        return "credit_cap_reached"
    if "settle failed" in lowered:
        return "credit_settle_failed"
    if "client disconnected" in lowered:
        return "client_disconnected"
    if "cancel" in lowered:
        return "generation_cancelled"
    if "timed out" in lowered or "timeout" in lowered:
        return "tool_timeout"
    if "invalid" in lowered:
        return "invalid_input"
    return "error"


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true", nullable=False)

    conversations: Mapped[list["Conversation"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    credit_account: Mapped[Optional["CreditAccount"]] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    title_source: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="provisional"
    )  # provisional | generated | manual
    title_model: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    is_archived: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)

    user: Mapped["User"] = relationship(back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="Message.order_number"
    )
    documents: Mapped[list["Document"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    tool_calls: Mapped[list["ToolCall"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    shares: Mapped[list["Share"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    compaction_snapshots: Mapped[list["CompactionSnapshot"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "order_number",
                         name="uq_messages_conversation_id_order_number"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(
        String, ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    order_number: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Issue #65: a reply persisted from a user-cancelled generation is
    # kept visible but marked interrupted; a reply replaced by an
    # edit-and-regenerate is superseded — excluded from the visible
    # thread and the LLM history, kept in the database for audit.
    interrupted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    superseded: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")
    parts: Mapped[list["MessagePart"]] = relationship(
        back_populates="message", cascade="all, delete-orphan", order_by="MessagePart.order_index"
    )
    tool_calls: Mapped[list["ToolCall"]] = relationship(
        back_populates="message", cascade="all, delete-orphan"
    )


class MessagePart(Base):
    __tablename__ = "message_parts"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    message_id: Mapped[str] = mapped_column(
        String, ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(String(32), nullable=False)  # text | tool_call | tool_result | image | document
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    content_json: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    message: Mapped["Message"] = relationship(back_populates="parts")


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(
        String, ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String, ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    page_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    storage_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    ingestion_status: Mapped[str] = mapped_column(
        String(32), server_default="pending", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    conversation: Mapped["Conversation"] = relationship(back_populates="documents")
    user: Mapped["User"] = relationship()
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(
        String, ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    text_content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    embedding: Mapped[Optional[list[float]]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    document: Mapped["Document"] = relationship(back_populates="chunks")


class ToolDefinition(Base):
    __tablename__ = "tool_definitions"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    input_schema: Mapped[dict] = mapped_column(JSONB, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, server_default="true", nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    tool_calls: Mapped[list["ToolCall"]] = relationship(back_populates="tool_definition")


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (
        CheckConstraint(
            "status IN ('started','succeeded','failed','timed_out','denied')",
            name="chk_tool_calls_status",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(
        String, ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    message_id: Mapped[Optional[str]] = mapped_column(
        String, ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=True, index=True
    )
    tool_definition_id: Mapped[Optional[str]] = mapped_column(
        String, ForeignKey("tool_definitions.id", ondelete="SET NULL"),
        nullable=True, index=True
    )
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)
    arguments: Mapped[dict] = mapped_column(JSONB, nullable=False)
    result: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    token_cost: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    conversation: Mapped["Conversation"] = relationship(back_populates="tool_calls")
    message: Mapped[Optional["Message"]] = relationship(back_populates="tool_calls")
    tool_definition: Mapped[Optional["ToolDefinition"]] = relationship(back_populates="tool_calls")


class CreditAccount(Base):
    __tablename__ = "credit_accounts"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String, ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, unique=True, index=True
    )
    balance_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    cap_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), server_default="USD", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="credit_account")
    ledger_entries: Mapped[list["CreditLedgerEntry"]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )


class CreditLedgerEntry(Base):
    __tablename__ = "credit_ledger_entries"
    __table_args__ = (
        # Append-only: application layer blocks UPDATE/DELETE.
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    account_id: Mapped[str] = mapped_column(
        String, ForeignKey("credit_accounts.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    conversation_id: Mapped[Optional[str]] = mapped_column(String, nullable=True, index=True)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    balance_after_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    entry_metadata: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    account: Mapped["CreditAccount"] = relationship(back_populates="ledger_entries")


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    event_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    user_id: Mapped[Optional[str]] = mapped_column(String, nullable=True, index=True)
    conversation_id: Mapped[Optional[str]] = mapped_column(String, nullable=True, index=True)
    correlation_id: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    tool_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    tokens_used: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    cost_cents: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, index=True
    )
    event_metadata: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    def __init__(self, **kwargs: Any) -> None:
        # Issue #14 invariants, enforced at construction so every
        # writer (routes, services, startup) inherits them: a
        # non-empty correlation id, sanitized error/metadata payloads
        # (no PII or secrets), and a derived error_code on failures.
        kwargs["correlation_id"] = _ensure_correlation_id(
            kwargs.get("correlation_id")
        )
        kwargs["error_message"] = _sanitize_audit_text(
            kwargs.get("error_message")
        )
        kwargs["event_metadata"] = _sanitize_audit_metadata(
            kwargs.get("event_metadata")
        )
        kwargs["error_code"] = _derive_audit_error_code(
            kwargs.get("status"),
            kwargs["error_message"],
            kwargs["event_metadata"],
            kwargs.get("error_code"),
        )
        latency = kwargs.get("latency_ms")
        if latency is not None:
            try:
                kwargs["latency_ms"] = max(0, int(latency))
            except (TypeError, ValueError):
                kwargs["latency_ms"] = None
        super().__init__(**kwargs)


class McpToolRegistry(Base):
    """Persisted MCP tool registry row (ADR 023 Tier 4, issue #45).

    One row per (server, tool) discovered via ``tools/list``. The
    registry is the permission surface: ``enabled`` is the allowlist
    gate and ``permission_scope`` the per-tool scope gate enforced
    before any invocation reaches the MCP server.
    """

    __tablename__ = "mcp_tool_registry"
    __table_args__ = (
        UniqueConstraint("server_id", "tool_name", name="uq_mcp_server_tool"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    server_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    input_schema: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    schema_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, server_default="false", nullable=False
    )
    permission_scope: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="authenticated"
    )
    cost_model: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="free"
    )
    last_health_check: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )


class Share(Base):
    __tablename__ = "shares"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(
        String, ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    owner_user_id: Mapped[str] = mapped_column(
        String, ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    # Only the SHA-256 hash of the share token is stored (ADR 015);
    # the raw token is returned once at creation and never persisted.
    token_hash: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False, index=True
    )
    is_revoked: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    conversation: Mapped["Conversation"] = relationship(back_populates="shares")


class CompactionSnapshot(Base):
    __tablename__ = "compaction_snapshots"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(
        String, ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    snapshot_number: Mapped[int] = mapped_column(Integer, nullable=False)
    compacted_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Provenance (ADR 016): facts preserved verbatim and the message
    # interval this snapshot summarizes. Original messages are never
    # deleted; context = snapshot + messages after the interval.
    preserved_facts: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    interval_start_message_id: Mapped[Optional[str]] = mapped_column(
        String, nullable=True
    )
    interval_end_message_id: Mapped[Optional[str]] = mapped_column(
        String, nullable=True
    )
    tokens_before: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tokens_after: Mapped[int] = mapped_column(BigInteger, nullable=False)
    messages_before: Mapped[int] = mapped_column(Integer, nullable=False)
    messages_after: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger_reason: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    conversation: Mapped["Conversation"] = relationship(back_populates="compaction_snapshots")


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )


class Memory(Base):
    """Cross-conversation memory node (MAGMA-lite, issue #69, ADR 046).

    One row per durable fact the user stated about themselves.
    ``supersedes`` edges are ``superseded_by_id`` on the older row:
    a contradicting new fact marks the old one ``superseded`` (never
    a silent overwrite) and points it at its replacement. Deletion
    is a status (``deleted``) so the audit chain keeps provenance
    while retrieval excludes the row immediately. ``embedding`` is
    reserved for dense vectors; ranking today is lexical-cosine +
    entity/recency heuristics (declared lite cut, ADR 046).
    """

    __tablename__ = "memories"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active','superseded','deleted')",
            name="chk_memories_status",
        ),
        CheckConstraint(
            "category IN ('identity','preference','context','project')",
            name="chk_memories_category",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String, ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    fact: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="context"
    )
    entities: Mapped[Optional[list]] = mapped_column(JSONB, nullable=True)
    source_conversation_id: Mapped[Optional[str]] = mapped_column(
        String, ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True, index=True
    )
    source_message_id: Mapped[Optional[str]] = mapped_column(
        String, ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True, index=True
    )
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    embedding: Mapped[Optional[list]] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="active", index=True
    )
    superseded_by_id: Mapped[Optional[str]] = mapped_column(
        String, ForeignKey("memories.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )


class ConnectorGrant(Base):
    """Per-user external connector grant (issue #46).

    One row per (user, provider). OAuth tokens are stored encrypted
    (Fernet, key derived from SECRET_KEY) and wiped on revocation;
    ``revoked_at`` marks the denial point audited at revoke time.
    """

    __tablename__ = "connector_grants"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", name="uq_connector_grants_user_provider"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    access_token_encrypted: Mapped[str] = mapped_column(Text, nullable=False, default="")
    refresh_token_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    scope: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
