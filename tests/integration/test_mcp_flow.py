"""Integration proof for MCP support (issue #45, ADR 023 Tier 4).

The bundled example MCP server runs in-process over ASGI transport:
registry sync lists tools (allowlist disables mcp_echo_debug), an
allowed tool returns a result in chat, permission denials are
audited as tool_call_denied, and MCP audit events carry the turn
correlation_id.
"""

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import app.api.routes.chat as chat_mod
from app.db.models import AuditEvent, Conversation
from app.db.session import get_db
from app.main import app
from app.services import mcp as mcp_service
from app.services.mcp_client import McpClient


class _FakeLLMStream:
    def __init__(self, scripts):
        self.scripts = list(scripts)

    async def __call__(self, state, client=None, tools=None, model=None, system_prompt=None):
        script = self.scripts.pop(0)
        for delta, accumulated, tool_calls in script:
            state["tool_calls"] = tool_calls or []
            state["tokens_used"] = 77
            yield delta, accumulated, tool_calls


def _mcp_call(tool_name, arguments):
    import json

    return {
        "id": f"call_{tool_name}",
        "type": "function",
        "function": {"name": tool_name, "arguments": json.dumps(arguments)},
    }


@pytest.fixture
async def async_client(db_session, monkeypatch):
    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:

        def _make_client():
            http = httpx.AsyncClient(transport=transport, base_url="http://test")
            return McpClient("http://test/mcp-example", http_client=http)

        monkeypatch.setattr(mcp_service, "make_client", _make_client)
        yield client
    app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_mcp_registry_discovery_and_api_gates(
    async_client, db_session, test_user, auth_headers
):
    resp = await async_client.get("/api/mcp/tools", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    tools = {t["tool_name"]: t for t in resp.json()}
    assert tools["mcp_time_now"]["enabled"] is True
    assert tools["mcp_echo_debug"]["enabled"] is False
    assert tools["mcp_audit_lookup"]["permission_scope"] == "current_conversation"
    assert tools["mcp_filesystem_readonly"]["permission_scope"] == "sandbox_readonly"
    assert all(t["schema_hash"] for t in tools.values())

    conv = Conversation(user_id=str(test_user.id), title="MCP proof")
    db_session.add(conv)
    await db_session.flush()

    ok = await async_client.post(
        "/api/mcp/tools/mcp_time_now/call",
        json={"arguments": {}, "conversation_id": str(conv.id)},
        headers={**auth_headers, "X-Correlation-ID": "mcp-proof-45"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["ok"] is True
    assert "America/Sao_Paulo" in ok.json()["content"]

    denied = await async_client.post(
        "/api/mcp/tools/mcp_echo_debug/call",
        json={"arguments": {"text": "x"}, "conversation_id": str(conv.id)},
        headers={**auth_headers, "X-Correlation-ID": "mcp-proof-45"},
    )
    assert denied.status_code == 200, denied.text
    assert denied.json()["ok"] is False
    assert denied.json()["error_type"] == "tool_permission_denied"

    escape = await async_client.post(
        "/api/mcp/tools/mcp_filesystem_readonly/call",
        json={"arguments": {"path": "../.env"}, "conversation_id": str(conv.id)},
        headers={**auth_headers, "X-Correlation-ID": "mcp-proof-45"},
    )
    assert escape.json()["error_type"] == "tool_permission_denied"

    events = (
        await db_session.execute(
            select(AuditEvent)
            .where(AuditEvent.conversation_id == str(conv.id))
            .order_by(AuditEvent.created_at)
        )
    ).scalars().all()
    names = [e.event_name for e in events]
    assert "tool_call_succeeded" in names
    assert names.count("tool_call_denied") == 2
    assert all(e.correlation_id == "mcp-proof-45" for e in events)


@pytest.mark.asyncio
async def test_mcp_tool_in_chat_and_denial_note(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    conv = Conversation(user_id=str(test_user.id), title="MCP chat proof")
    db_session.add(conv)
    await db_session.flush()

    monkeypatch.setattr(
        chat_mod,
        "llm_stream",
        _FakeLLMStream(
            scripts=[
                [("Lendo...", "Lendo...", [_mcp_call("mcp_filesystem_readonly", {"path": "README.txt"})])],
                [("O código é TRILHA-MCP-2026.", "O código é TRILHA-MCP-2026.", None)],
                [("Tentando...", "Tentando...", [_mcp_call("mcp_filesystem_readonly", {"path": "../.env"})])],
                [("Aqui está.", "Aqui está.", None)],
            ]
        ),
    )

    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "Use MCP para ler README.txt do sandbox."},
        headers={**auth_headers, "X-Correlation-ID": "mcp-chat-45"},
    )
    assert resp.status_code == 200, resp.text
    assert "TRILHA-MCP-2026" in resp.text
    assert "event: error" not in resp.text

    resp2 = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "Use MCP para ler ../.env."},
        headers={**auth_headers, "X-Correlation-ID": "mcp-chat-45b"},
    )
    assert resp2.status_code == 200, resp2.text
    assert "negada pela política de permissões" in resp2.text

    events = (
        await db_session.execute(
            select(AuditEvent)
            .where(AuditEvent.conversation_id == str(conv.id))
            .order_by(AuditEvent.created_at)
        )
    ).scalars().all()
    by_name = {}
    for e in events:
        by_name.setdefault(e.event_name, []).append(e)
    assert by_name["tool_call_succeeded"][0].tool_name == "mcp_filesystem_readonly"
    assert by_name["tool_call_succeeded"][0].correlation_id == "mcp-chat-45"
    assert by_name["tool_call_denied"][0].tool_name == "mcp_filesystem_readonly"
    assert by_name["tool_call_denied"][0].error_code == "tool_permission_denied"
    assert by_name["tool_call_denied"][0].correlation_id == "mcp-chat-45b"


@pytest.mark.asyncio
async def test_chained_tool_calls_across_rounds(
    async_client, db_session, test_user, auth_headers, monkeypatch
):
    """External MCP servers chain calls (Context7 resolve -> query,
    issue #140): a tool call requested in the answer pass must run
    in a second round instead of ending the turn empty."""
    conv = Conversation(user_id=str(test_user.id), title="MCP chain proof")
    db_session.add(conv)
    await db_session.flush()

    monkeypatch.setattr(
        chat_mod,
        "llm_stream",
        _FakeLLMStream(
            scripts=[
                [("", "", [_mcp_call("mcp_time_now", {})])],
                [("", "", [_mcp_call("mcp_calculator", {"expression": "2+2"})])],
                [("Resultado: 4.", "Resultado: 4.", None)],
            ]
        ),
    )

    resp = await async_client.post(
        f"/api/chat/{conv.id}/message",
        json={"content": "Hora atual e depois calcule 2+2 via MCP."},
        headers={**auth_headers, "X-Correlation-ID": "mcp-chain-140"},
    )
    assert resp.status_code == 200, resp.text
    assert "Resultado: 4." in resp.text

    events = (
        await db_session.execute(
            select(AuditEvent)
            .where(AuditEvent.conversation_id == str(conv.id))
            .order_by(AuditEvent.created_at)
        )
    ).scalars().all()
    succeeded = [
        e.tool_name for e in events if e.event_name == "tool_call_succeeded"
    ]
    assert succeeded == ["mcp_time_now", "mcp_calculator"]
