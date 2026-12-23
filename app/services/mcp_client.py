"""Minimal MCP client over Streamable HTTP (issue #45, ADR 023 Gate 4).

Implements the JSON-RPC lifecycle of the MCP specification
(2025-03-26): ``initialize`` → ``notifications/initialized`` →
``tools/list`` / ``tools/call`` against a single HTTP endpoint.
Responses may arrive as plain JSON or as an SSE stream; both are
parsed defensively. Every failure degrades to a typed error
(``tool_timeout`` / ``tool_provider_error`` /
``tool_permission_denied``) so an MCP outage becomes a legible
fallback in chat, never a hang.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

_PROTOCOL_VERSION = "2025-03-26"
_PERMISSION_CODE = -32003


class McpError(Exception):
    """Typed MCP failure; ``error_type`` feeds the audit trail."""

    def __init__(self, message: str, error_type: str = "tool_provider_error"):
        super().__init__(message)
        self.error_type = error_type


class McpPermissionError(McpError):
    def __init__(self, message: str):
        super().__init__(message, error_type="tool_permission_denied")


class McpTimeoutError(McpError):
    def __init__(self, message: str):
        super().__init__(message, error_type="tool_timeout")


class McpClient:
    """One MCP server connection (Streamable HTTP, JSON-RPC)."""

    def __init__(
        self,
        url: str,
        *,
        timeout_seconds: float = 15.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._url = url
        self._timeout = timeout_seconds
        self._http = http_client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_http = http_client is None
        self._next_id = 0
        self._session_id: str | None = None
        self._initialized = False

    async def close(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def _rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        notification: bool = False,
    ) -> dict[str, Any] | None:
        self._next_id += 1
        request_id = self._next_id
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
        }
        if not notification:
            payload["id"] = request_id
        headers = {
            "Accept": "application/json, text/event-stream",
            # Identifiable client (issue #140): several external MCP
            # servers answer 403/timeout to anonymous agents, and a
            # named UA lets operators rate-limit or contact us.
            "User-Agent": (
                "Trilha-MCP-Client/0.1.0 "
                "(+https://github.com/pradyumna-001/tess-challenge-chat)"
            ),
            "MCP-Protocol-Version": _PROTOCOL_VERSION,
            "X-Trilha-MCP-Client": "1",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        try:
            response = await self._http.post(
                self._url, json=payload, headers=headers
            )
        except httpx.TimeoutException as exc:
            raise McpTimeoutError(
                f"MCP {method} timed out after {self._timeout}s"
            ) from exc
        except httpx.RequestError as exc:
            raise McpError(f"MCP {method} request failed: {exc}") from exc

        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self._session_id = session_id
        if notification:
            return None
        if response.status_code != 200:
            raise McpError(
                f"MCP {method} returned HTTP {response.status_code}"
            )

        message = self._parse_response(response, request_id, method)
        error = message.get("error")
        if isinstance(error, dict):
            code = error.get("code")
            text = str(error.get("message") or "MCP error")
            data = error.get("data") if isinstance(error.get("data"), dict) else {}
            if code == _PERMISSION_CODE or data.get("error_type") == (
                "tool_permission_denied"
            ):
                raise McpPermissionError(text)
            raise McpError(text)
        result = message.get("result")
        return result if isinstance(result, dict) else {}

    @staticmethod
    def _parse_response(
        response: httpx.Response, request_id: int, method: str
    ) -> dict[str, Any]:
        content_type = response.headers.get("content-type", "")
        if "text/event-stream" in content_type:
            found: dict[str, Any] | None = None
            for line in response.text.splitlines():
                if not line.startswith("data:"):
                    continue
                raw = line[len("data:") :].strip()
                if not raw:
                    continue
                try:
                    parsed = json.loads(raw)
                except (json.JSONDecodeError, ValueError):
                    continue
                if isinstance(parsed, dict) and parsed.get("id") == request_id:
                    found = parsed
            if found is None:
                raise McpError(f"MCP {method} returned no JSON-RPC response")
            return found
        try:
            parsed = response.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise McpError(f"MCP {method} returned a non-JSON body") from exc
        if not isinstance(parsed, dict):
            raise McpError(f"MCP {method} returned an unexpected payload")
        return parsed

    async def initialize(self) -> None:
        if self._initialized:
            return
        await self._rpc(
            "initialize",
            {
                "protocolVersion": _PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "trilha", "version": "0.1.0"},
            },
        )
        await self._rpc("notifications/initialized", notification=True)
        self._initialized = True

    async def list_tools(self) -> list[dict[str, Any]]:
        await self.initialize()
        result = await self._rpc("tools/list") or {}
        tools = result.get("tools")
        if not isinstance(tools, list):
            return []
        return [t for t in tools if isinstance(t, dict) and t.get("name")]

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        meta: dict[str, Any] | None = None,
    ) -> str:
        """Invoke one MCP tool; returns its text content."""
        await self.initialize()
        result = (
            await self._rpc(
                "tools/call",
                {
                    "name": tool_name,
                    "arguments": arguments or {},
                    "_meta": meta or {},
                },
            )
            or {}
        )
        texts: list[str] = []
        for block in result.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                texts.append(str(block.get("text") or ""))
        text = "\n".join(texts).strip()
        if result.get("isError"):
            lowered = text.lower()
            if "permission" in lowered or "denied" in lowered:
                raise McpPermissionError(text or "MCP tool permission denied")
            if "invalid" in lowered:
                raise McpError(text, error_type="tool_invalid_input")
            raise McpError(text or "MCP tool returned an error")
        return text
