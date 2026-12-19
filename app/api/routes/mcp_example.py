"""Bundled example MCP server (issue #45 scope: one example server).

Streamable HTTP JSON-RPC endpoint at ``/mcp-example`` implementing
``initialize``, ``tools/list`` and ``tools/call`` for five tools:
``mcp_time_now``, ``mcp_calculator``, ``mcp_filesystem_readonly``
(sandbox-only), ``mcp_audit_lookup`` (current conversation only) and
``mcp_echo_debug`` (intentionally outside the default allowlist, so
the denial path is provable). Trilha itself is the MCP *client*;
this server exists so the differential is demonstrable end-to-end
in the single-container deploy. Loopback/test clients only — the
permission gates in ``app/services/mcp.py`` are the real boundary,
this check keeps the example from becoming a public surface.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select

from app.db.models import AuditEvent, Conversation
from app.db.session import session_scope
from app.services.mcp import validate_sandbox_path
from app.services.mcp_client import McpPermissionError
from app.tools.calculator import calculate

router = APIRouter(tags=["mcp-example"])

_PERMISSION_CODE = -32003

_TOOLS: list[dict[str, Any]] = [
    {
        "name": "mcp_time_now",
        "description": "Current date/time via MCP (example server).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "timezone": {
                    "type": "string",
                    "description": "IANA timezone, default America/Sao_Paulo.",
                }
            },
        },
    },
    {
        "name": "mcp_calculator",
        "description": "Safe arithmetic via MCP (example server).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "expression": {"type": "string", "description": "Arithmetic expression."}
            },
            "required": ["expression"],
        },
    },
    {
        "name": "mcp_filesystem_readonly",
        "description": "Read a text file inside the MCP sandbox (read-only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Sandbox-relative path, e.g. README.txt.",
                }
            },
            "required": ["path"],
        },
    },
    {
        "name": "mcp_audit_lookup",
        "description": "Audit summary of the current conversation via MCP.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {
                    "type": "string",
                    "description": "Optional; must be the current conversation.",
                },
                "limit": {"type": "integer", "description": "Recent events to list (max 20)."},
            },
        },
    },
    {
        "name": "mcp_echo_debug",
        "description": "Debug echo (outside the default allowlist).",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
]


def _result(request_id: Any, result: dict[str, Any]) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": request_id, "result": result}
    )


def _error(
    request_id: Any, code: int, message: str, error_type: str | None = None
) -> JSONResponse:
    error: dict[str, Any] = {"code": code, "message": message}
    if error_type:
        error["data"] = {"error_type": error_type}
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "error": error})


def _text_result(text: str, *, is_error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


async def _call_tool(
    name: str, arguments: dict[str, Any], meta: dict[str, Any]
) -> dict[str, Any]:
    if name == "mcp_time_now":
        tz_name = str(arguments.get("timezone") or "America/Sao_Paulo")
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            return _text_result(f"invalid timezone: {tz_name}", is_error=True)
        now = datetime.now(tz)
        return _text_result(
            f"{now.strftime('%Y-%m-%d %H:%M:%S')} {tz_name} "
            f"({now.strftime('%A')})"
        )
    if name == "mcp_calculator":
        output = calculate(str(arguments.get("expression") or ""))
        if output.error:
            return _text_result(output.error, is_error=True)
        return _text_result(output.content)
    if name == "mcp_filesystem_readonly":
        try:
            path = validate_sandbox_path(arguments.get("path"))
        except McpPermissionError:
            raise
        if not path.is_file():
            return _text_result("file not found in sandbox", is_error=True)
        text = path.read_text(encoding="utf-8", errors="replace")[:50_000]
        return _text_result(text)
    if name == "mcp_audit_lookup":
        user_id = str(meta.get("user_id") or "")
        conversation_id = str(meta.get("conversation_id") or "")
        target = arguments.get("conversation_id")
        if target and str(target) != conversation_id:
            raise McpPermissionError(
                "mcp_audit_lookup may only access the current conversation"
            )
        if not user_id or not conversation_id:
            raise McpPermissionError("mcp_audit_lookup requires caller context")
        limit = max(1, min(20, int(arguments.get("limit") or 10)))
        async with session_scope() as session:
            owned = (
                await session.execute(
                    select(Conversation).where(
                        Conversation.id == conversation_id,
                        Conversation.user_id == user_id,
                    )
                )
            ).scalar_one_or_none()
            if owned is None:
                raise McpPermissionError(
                    "conversation is not owned by the caller"
                )
            counts = (
                await session.execute(
                    select(AuditEvent.event_name, func.count())
                    .where(AuditEvent.conversation_id == conversation_id)
                    .group_by(AuditEvent.event_name)
                )
            ).all()
            recent = (
                await session.execute(
                    select(AuditEvent)
                    .where(AuditEvent.conversation_id == conversation_id)
                    .order_by(AuditEvent.created_at.desc())
                    .limit(limit)
                )
            ).scalars().all()
        summary = {
            "conversation_id": conversation_id,
            "counts": {name: count for name, count in counts},
            "recent": [
                {
                    "event_name": e.event_name,
                    "status": e.status,
                    "error_code": e.error_code,
                    "created_at": e.created_at.isoformat()
                    if e.created_at
                    else None,
                }
                for e in recent
            ],
        }
        return _text_result(json.dumps(summary, ensure_ascii=False))
    if name == "mcp_echo_debug":
        return _text_result(str(arguments.get("text") or ""))
    return _text_result(f"unknown tool: {name}", is_error=True)


@router.post("/mcp-example")
async def mcp_example(request: Request) -> Response:
    host = request.client.host if request.client else ""
    if host not in {"127.0.0.1", "::1", "testclient"}:
        return _error(None, -32003, "example MCP server is loopback-only", "tool_permission_denied")
    try:
        body = await request.json()
    except Exception:
        return _error(None, -32700, "parse error")
    if not isinstance(body, dict):
        return _error(None, -32600, "invalid request")
    method = str(body.get("method") or "")
    request_id = body.get("id")
    params = body.get("params") if isinstance(body.get("params"), dict) else {}

    if method == "initialize":
        response = _result(
            request_id,
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "trilha-example-mcp", "version": "0.1.0"},
            },
        )
        response.headers["Mcp-Session-Id"] = str(uuid.uuid4())
        return response
    if method.startswith("notifications/"):
        return Response(status_code=202)
    if method == "ping":
        return _result(request_id, {})
    if method == "tools/list":
        return _result(request_id, {"tools": _TOOLS})
    if method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments")
        arguments = arguments if isinstance(arguments, dict) else {}
        meta = params.get("_meta")
        meta = meta if isinstance(meta, dict) else {}
        try:
            return _result(request_id, await _call_tool(name, arguments, meta))
        except McpPermissionError as exc:
            return _error(
                request_id, _PERMISSION_CODE, str(exc), "tool_permission_denied"
            )
        except Exception as exc:  # legible JSON-RPC error, never a hang
            return _error(request_id, -32603, f"tool failed: {type(exc).__name__}")
    return _error(request_id, -32601, f"method not found: {method}")
