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
