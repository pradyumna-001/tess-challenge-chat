"""Unit tests for the MCP client + permission gates (#45)."""

import json

import httpx
import pytest

from app.services import mcp as mcp_service
from app.services.mcp_client import McpClient, McpPermissionError


def _json_rpc(result=None, error=None, request_id=1):
    body = {"jsonrpc": "2.0", "id": request_id}
    if error is not None:
        body["error"] = error
    else:
        body["result"] = result or {}
    return body


def _client(handler) -> McpClient:
    transport = httpx.MockTransport(handler)
    http = httpx.AsyncClient(transport=transport, base_url="http://mcp.test")
    return McpClient("http://mcp.test/mcp", http_client=http)


@pytest.mark.asyncio
async def test_mcp_client_lists_and_calls_tools_over_json():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen.append(payload["method"])
        if payload["method"] == "initialize":
            return httpx.Response(
                200,
                json=_json_rpc({"protocolVersion": "2025-03-26"}, request_id=payload["id"]),
                headers={"Mcp-Session-Id": "sess-1"},
            )
        if payload["method"] == "notifications/initialized":
            return httpx.Response(202)
        if payload["method"] == "tools/list":
            return httpx.Response(
                200,
                json=_json_rpc(
                    {"tools": [{"name": "mcp_time_now", "inputSchema": {}}]},
                    request_id=payload["id"],
                ),
            )
        if payload["method"] == "tools/call":
            assert request.headers.get("mcp-session-id") == "sess-1"
            return httpx.Response(
                200,
                json=_json_rpc(
                    {"content": [{"type": "text", "text": "2026-12-19 12:00"}]},
                    request_id=payload["id"],
                ),
            )
        return httpx.Response(400)

    client = _client(handler)
    tools = await client.list_tools()
    assert [t["name"] for t in tools] == ["mcp_time_now"]
    text = await client.call_tool("mcp_time_now", {})
    assert text == "2026-12-19 12:00"
    assert seen == ["initialize", "notifications/initialized", "tools/list", "tools/call"]


@pytest.mark.asyncio
async def test_mcp_client_parses_sse_responses_and_permission_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if payload["method"] == "initialize":
            return httpx.Response(200, json=_json_rpc({}, request_id=payload["id"]))
        if payload["method"] == "notifications/initialized":
            return httpx.Response(202)
        body = (
            "event: message\n"
            f"data: {json.dumps(_json_rpc(error={'code': -32003, 'message': 'denied by permission'}, request_id=payload['id']))}\n\n"
        )
        return httpx.Response(
            200, text=body, headers={"content-type": "text/event-stream"}
        )

    client = _client(handler)
    with pytest.raises(McpPermissionError):
        await client.call_tool("mcp_filesystem_readonly", {"path": "../x"})


class _StubClient:
    def __init__(self, text="ok"):
        self.text = text
        self.calls = []

    async def call_tool(self, tool_name, arguments, *, meta=None):
        self.calls.append((tool_name, arguments, meta))
        return self.text

    async def close(self):
        return None


_SNAPSHOT = {
    "mcp_time_now": {"enabled": True, "permission_scope": "authenticated", "server_id": "s1"},
    "mcp_echo_debug": {"enabled": False, "permission_scope": "authenticated", "server_id": "s1"},
    "mcp_audit_lookup": {"enabled": True, "permission_scope": "current_conversation", "server_id": "s1"},
    "mcp_filesystem_readonly": {"enabled": True, "permission_scope": "sandbox_readonly", "server_id": "s1"},
}


@pytest.mark.asyncio
async def test_mcp_gates_allow_and_deny():
    stub = _StubClient("2026-12-19")
    ok = await mcp_service.invoke_mcp_tool(
        snapshot=_SNAPSHOT,
        tool_name="mcp_time_now",
        arguments={},
        user_id="u1",
        conversation_id="c1",
        client=stub,
    )
    assert ok["error"] is None
    assert "[MCP evidence" in ok["content"]
    assert stub.calls[0][2]["conversation_id"] == "c1"

    disabled = await mcp_service.invoke_mcp_tool(
        snapshot=_SNAPSHOT,
        tool_name="mcp_echo_debug",
        arguments={"text": "x"},
        user_id="u1",
        conversation_id="c1",
        client=stub,
    )
    assert disabled["error_type"] == "tool_permission_denied"

    unknown = await mcp_service.invoke_mcp_tool(
        snapshot=_SNAPSHOT,
        tool_name="mcp_nope",
        arguments={},
        user_id="u1",
        conversation_id="c1",
        client=stub,
    )
    assert unknown["error_type"] == "tool_permission_denied"

    cross = await mcp_service.invoke_mcp_tool(
        snapshot=_SNAPSHOT,
        tool_name="mcp_audit_lookup",
        arguments={"conversation_id": "other"},
        user_id="u1",
        conversation_id="c1",
        client=stub,
    )
    assert cross["error_type"] == "tool_permission_denied"

    escape = await mcp_service.invoke_mcp_tool(
        snapshot=_SNAPSHOT,
        tool_name="mcp_filesystem_readonly",
        arguments={"path": "../.env"},
        user_id="u1",
        conversation_id="c1",
        client=stub,
    )
    assert escape["error_type"] == "tool_permission_denied"
    # Denied calls never reach the server.
    assert len(stub.calls) == 1


def test_sandbox_path_validation():
    readme = mcp_service.validate_sandbox_path("README.txt")
    assert readme.name == "README.txt"
    for bad in ("../secret", "/etc/passwd", "sub/../../x", ".env", "key.pem", ""):
        with pytest.raises(McpPermissionError):
            mcp_service.validate_sandbox_path(bad)


# --- External MCP servers (issue #140: Context7 + common infra) ---

_EXTERNAL_SNAPSHOT = {
    "mcp_context7_query_docs": {
        "enabled": True,
        "permission_scope": "external_readonly",
        "server_id": "context7",
        "remote_tool_name": "query-docs",
        "external": True,
    },
    "mcp_context7_admin_delete": {
        "enabled": False,
        "permission_scope": "external_readonly",
        "server_id": "context7",
        "remote_tool_name": "admin-delete",
        "external": True,
    },
}


def test_context7_registered_with_readonly_allowlist(monkeypatch):
    monkeypatch.setattr(mcp_service.settings, "MCP_EXTERNAL_ENABLED", True)
    specs = {spec.server_id: spec for spec in mcp_service.servers()}
    context7 = specs["context7"]
    assert context7.external is True
    assert context7.allowed_tools == frozenset(
        {"resolve-library-id", "query-docs"}
    )
    assert context7.exposed_name("query-docs") == "mcp_context7_query_docs"
    assert context7.timeout_seconds == 15.0


@pytest.mark.asyncio
async def test_external_invoke_sends_no_identifiers_and_caps_output(monkeypatch):
    monkeypatch.setattr(
        mcp_service.settings, "MCP_EXTERNAL_MAX_CHARS", 10
    )
    stub = _StubClient("x" * 25)
    ok = await mcp_service.invoke_mcp_tool(
        snapshot=_EXTERNAL_SNAPSHOT,
        tool_name="mcp_context7_query_docs",
        arguments={"query": "fastapi routing"},
        user_id="u-secret",
        conversation_id="c-secret",
        correlation_id="corr-1",
        client=stub,
    )
    assert ok["error"] is None
    # Remote name is called; no user/conversation/correlation ids leak.
    assert stub.calls[0][0] == "query-docs"
    assert stub.calls[0][2] == {}
    assert ok["truncated"] is True
    assert "[truncated: 15 chars omitted]" in ok["content"]
    assert "server=context7" in ok["content"]

    denied = await mcp_service.invoke_mcp_tool(
        snapshot=_EXTERNAL_SNAPSHOT,
        tool_name="mcp_context7_admin_delete",
        arguments={},
        user_id="u1",
        conversation_id="c1",
        client=stub,
    )
    assert denied["error_type"] == "tool_permission_denied"
    assert len(stub.calls) == 1  # denied call never reaches the server


def test_external_schema_change_disables_until_review():
    assert mcp_service._schema_changed(
        pinned_hash="aaa", new_hash="bbb", external=True
    )
    assert not mcp_service._schema_changed(
        pinned_hash="aaa", new_hash="aaa", external=True
    )
    assert not mcp_service._schema_changed(
        pinned_hash=None, new_hash="bbb", external=True
    )
    # The bundled example server is ours; its schema may evolve.
    assert not mcp_service._schema_changed(
        pinned_hash="aaa", new_hash="bbb", external=False
    )


@pytest.mark.asyncio
async def test_mcp_client_sends_identifiable_user_agent():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["ua"] = request.headers.get("user-agent", "")
        payload = json.loads(request.content)
        if payload["method"] == "notifications/initialized":
            return httpx.Response(202)
        return httpx.Response(
            200, json=_json_rpc({}, request_id=payload["id"])
        )

    client = _client(handler)
    await client.initialize()
    assert seen["ua"].startswith("Trilha-MCP-Client/")


def test_deepwiki_registered_with_readonly_allowlist(monkeypatch):
    monkeypatch.setattr(mcp_service.settings, "MCP_EXTERNAL_ENABLED", True)
    specs = {spec.server_id: spec for spec in mcp_service.servers()}
    deepwiki = specs["deepwiki"]
    assert deepwiki.external is True
    assert deepwiki.allowed_tools == frozenset(
        {"ask_wiki_question", "read_wiki_contents", "read_wiki_structure"}
    )
    assert (
        deepwiki.exposed_name("ask_wiki_question")
        == "mcp_deepwiki_ask_wiki_question"
    )
    # Ask latency measured ~8.8s in spike #139; timeout must cover it.
    assert deepwiki.timeout_seconds >= 30.0


def test_huggingface_registered_with_readonly_allowlist(monkeypatch):
    monkeypatch.setattr(mcp_service.settings, "MCP_EXTERNAL_ENABLED", True)
    specs = {spec.server_id: spec for spec in mcp_service.servers()}
    hf = specs["huggingface"]
    assert hf.external is True
    # hf_whoami (auth context) is deliberately not allowlisted.
    assert hf.allowed_tools == frozenset({"hub_repo_details", "hf_fs"})
    assert hf.exposed_name("hub_repo_details") == "mcp_hf_hub_repo_details"
