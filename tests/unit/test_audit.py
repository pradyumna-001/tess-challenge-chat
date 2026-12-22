"""Unit tests for complete audit invariants + reconstruction (#14)."""

from datetime import datetime, timezone

from app.db.models import AuditEvent
from app.services.audit import AUDIT_TAXONOMY, reconstruct_flow


def _event(name, **kwargs):
    kwargs.setdefault("status", "succeeded")
    kwargs.setdefault("correlation_id", "corr-1")
    kwargs.setdefault("created_at", datetime(2026, 12, 19, tzinfo=timezone.utc))
    return AuditEvent(event_name=name, **kwargs)


def test_taxonomy_matches_claude_minimum_list():
    assert AUDIT_TAXONOMY == (
        "conversation_created",
        "message_sent",
        "message_completed",
        "tool_call_started",
        "tool_call_succeeded",
        "tool_call_failed",
        "document_ingested",
        "image_analyzed",
        "compaction_started",
        "compaction_completed",
        "credit_reserved",
        "credit_settled",
        "credit_cap_reached",
        "share_created",
        "share_viewed",
        "share_revoked",
        "auth_login",
        "deploy_health_checked",
        "memory_created",
        "memory_superseded",
        "memory_deleted",
        "memory_extraction_discarded",
        "rate_limit_exceeded",
    )


def test_audit_event_always_has_correlation_id():
    event = AuditEvent(event_name="deploy_health_checked", status="succeeded", correlation_id="")
    assert event.correlation_id
    event_none = AuditEvent(event_name="auth_login", status="failed", correlation_id=None)
    assert event_none.correlation_id


def test_audit_event_masks_pii_and_secrets_and_derives_error_code():
    event = AuditEvent(
        event_name="tool_call_failed",
        status="failed",
        correlation_id="corr-1",
        error_message="fetch failed for maria@example.com with Bearer abc.def.ghi",
        event_metadata={
            "email": "maria@example.com",
            "share_token": "supersecrettokenvalue",
            "api_key": "tvly-1234567890abcdef",
            "source_url": "https://example.com/page?token=supersecret",
            "error_type": "tool_no_results",
            "tokens_before": 900,
            "tokens_estimated": True,
            "previous_content_sha256": "a" * 64,
            "nested": {"password": "hunter2", "count": 3},
        },
    )

    serialized = str(event.error_message) + str(event.event_metadata)
    assert "maria@example.com" not in serialized
    assert "supersecrettokenvalue" not in serialized
    assert "tvly-1234567890abcdef" not in serialized
    assert "hunter2" not in serialized
    assert "token=supersecret" not in serialized
    assert event.event_metadata["nested"]["count"] == 3
    # Token metrics and content hashes are diagnostics/provenance,
    # not credentials: they survive sanitization.
    assert event.event_metadata["tokens_before"] == 900
    assert event.event_metadata["tokens_estimated"] is True
    assert event.event_metadata["previous_content_sha256"] == "a" * 64
    assert event.error_code == "tool_no_results"


def test_reconstruct_flow_pairs_lifecycles_and_collects_sources():
    events = [
        _event("conversation_created"),
        _event("message_sent", event_metadata={"message_id": "m1", "chars": 12}),
        _event("credit_reserved", cost_cents=5),
        _event("tool_call_started", tool_name="web_scrape", event_metadata={"tool_call_id": "c1"}),
        _event(
            "tool_call_succeeded",
            tool_name="web_scrape",
            latency_ms=42,
            event_metadata={
                "tool_call_id": "c1",
                "sources": [{"title": "Example", "url": "https://example.com/"}],
            },
        ),
        _event("credit_settled", cost_cents=2, tokens_used=100),
        _event("message_completed", tokens_used=100, latency_ms=900, event_metadata={"message_id": "m2"}),
        _event("share_created", event_metadata={"share_id": "s1"}),
        _event("share_viewed", event_metadata={"share_id": "s1"}),
        _event("share_revoked", event_metadata={"share_id": "s1"}),
    ]

    flow = reconstruct_flow(events)

    assert flow["complete"] is True
    assert flow["dangling"] == []
    assert flow["total_tokens"] == 100
    assert flow["total_cost_cents"] == 2
    assert flow["sources"] == [{"title": "Example", "url": "https://example.com/"}]
    assert flow["steps"][4]["latency_ms"] == 42
    assert "tool_call_succeeded" in flow["taxonomy_present"]


def test_reconstruct_flow_flags_dangling_tool_and_message():
    events = [
        _event("message_sent"),
        _event("tool_call_started", tool_name="web_search"),
        _event("compaction_started"),
        _event("credit_reserved", cost_cents=5),
    ]

    flow = reconstruct_flow(events)

    assert flow["complete"] is False
    assert len(flow["dangling"]) == 4
