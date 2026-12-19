"""Integration proof for complete audit + reconstruction (issue #14).

A real chat turn (fake LLM + fake scrape, no network) must leave an
audit trail that reconstructs the whole flow by correlation_id:
message → credit reserve → tool lifecycle → credit settle → message
completion, with latencies, sanitized sources, and no message content
or secrets in the audit payload.
"""

import json

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import app.api.routes.chat as chat_mod
import app.graph.nodes as nodes_mod
from app.db.models import AuditEvent, Conversation
from app.db.session import get_db
from app.main import app
from app.tools.web_scrape import WebScrapeOutput, WebScrapeResult


class _FakeLLMStream:
    def __init__(self, scripts):
        self.scripts = list(scripts)

    async def __call__(self, state, client=None, tools=None, model=None, system_prompt=None):
        script = self.scripts.pop(0)
        for delta, accumulated, tool_calls in script:
            state["tool_calls"] = tool_calls or []
            state["tokens_used"] = 123
            yield delta, accumulated, tool_calls


def _tool_call():
    return {
        "id": "call_audit_1",
        "type": "function",
        "function": {
            "name": "web_scrape",
            "arguments": '{"url": "https://example.com/page"}',
        },
    }


@pytest.fixture
async def async_client(db_session):
    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_audit_reconstructs_complete_turn_by_correlation_id(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    conv = Conversation(user_id=str(test_user.id), title="Audit proof")
    db_session.add(conv)
    await db_session.flush()

    async def _fake_scrape(url, client=None):
        return WebScrapeOutput(
            results=[
                WebScrapeResult(
                    title="Example Page",
                    url="https://example.com/page",
                    content="The page says the answer is 42.",
                )
            ],
            source_url="https://example.com/page",
            title="Example Page",
            fetched_at="2026-12-19T00:00:00+00:00",
        )

    monkeypatch.setattr(nodes_mod, "_web_scrape_fn", _fake_scrape)
    monkeypatch.setattr(
        chat_mod,
        "llm_stream",
        _FakeLLMStream(
            scripts=[
                [("Scraping...", "Scraping...", [_tool_call()])],
                [("A resposta é 42.", "A resposta é 42.", None)],
            ]
        ),
    )

    headers = {**auth_headers, "X-Correlation-ID": "audit-proof-14"}
    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "Leia https://example.com/page e responda."},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert "event: error" not in resp.text

    audit_resp = await async_client.get(
        f"/api/conversations/{conv.id}/audit",
        params={"correlation_id": "audit-proof-14"},
        headers=auth_headers,
    )
    assert audit_resp.status_code == 200, audit_resp.text
    events = audit_resp.json()
    names = [e["event_name"] for e in events]
    for expected in (
        "message_sent",
        "credit_reserved",
        "tool_call_started",
        "tool_call_succeeded",
        "credit_settled",
        "message_completed",
    ):
        assert expected in names, names
    assert all(e["correlation_id"] == "audit-proof-14" for e in events)

    by_name = {e["event_name"]: e for e in events}
    assert by_name["tool_call_succeeded"]["latency_ms"] is not None
    assert by_name["message_completed"]["latency_ms"] is not None
    assert by_name["message_sent"]["event_metadata"]["message_id"]
    assert by_name["tool_call_succeeded"]["event_metadata"]["sources"][0]["url"] == (
        "https://example.com/page"
    )

    serialized = json.dumps(events)
    assert "Leia https://example.com/page e responda." not in serialized

    flow_resp = await async_client.get(
        f"/api/conversations/{conv.id}/audit/reconstruction",
        headers=auth_headers,
    )
    assert flow_resp.status_code == 200, flow_resp.text
    flow = flow_resp.json()
    assert flow["complete"] is True, flow["dangling"]
    assert flow["sources"] == [
        {"title": "Example Page", "url": "https://example.com/page"}
    ]
    corr = next(
        c for c in flow["correlations"] if c["correlation_id"] == "audit-proof-14"
    )
    assert corr["checks"]["message_completed"] is True
    assert corr["checks"]["tools_paired"] is True
    assert corr["checks"]["credits_settled"] is True

    # A dirty event written directly still cannot persist PII/secrets
    # or an empty correlation id (model-level normalization, #14).
    db_session.add(
        AuditEvent(
            event_name="share_viewed",
            user_id=None,
            conversation_id=str(conv.id),
            correlation_id="",
            status="failed",
            error_message="denied for maria@example.com",
            event_metadata={
                "share_id": "share-1",
                "email": "maria@example.com",
                "share_token": "supersecrettokenvalue",
            },
        )
    )
    await db_session.flush()

    dirty = (
        await db_session.execute(
            select(AuditEvent).where(
                AuditEvent.conversation_id == str(conv.id),
                AuditEvent.event_name == "share_viewed",
            )
        )
    ).scalar_one()
    assert dirty.correlation_id
    assert dirty.error_code
    dirty_serialized = json.dumps(
        {"error": dirty.error_message, "meta": dirty.event_metadata}
    )
    assert "maria@example.com" not in dirty_serialized
    assert "supersecrettokenvalue" not in dirty_serialized
