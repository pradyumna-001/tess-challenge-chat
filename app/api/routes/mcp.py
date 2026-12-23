"""MCP discovery + invocation API (issue #45, ADR 023 Gates 1–3).

``GET /mcp/tools`` syncs and lists the persisted registry (only
registered servers/tools respond). ``POST /mcp/tools/{name}/call``
runs the same permission gates as the chat path and audits
``tool_call_started`` → ``tool_call_succeeded`` / ``tool_call_failed``
/ ``tool_call_denied`` with the request correlation id, so denials are
provable without depending on model behavior.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_manager
from app.db.models import Conversation
from app.db.session import get_db
from app.services import mcp as mcp_service
from app.services.audit import record_audit_event

router = APIRouter(tags=["mcp"])


class McpToolOut(BaseModel):
    server_id: str
    tool_name: str
    description: str | None = None
    input_schema: dict | None = None
    schema_hash: str
    enabled: bool
    permission_scope: str
    cost_model: str
    last_health_check: str | None = None
    last_error: str | None = None


class McpCallIn(BaseModel):
    arguments: dict[str, Any] = {}
    conversation_id: str | None = None


class McpCallOut(BaseModel):
    tool_name: str
    ok: bool
    content: str
    error: str | None = None
    error_type: str | None = None


@router.get("/mcp/tools", response_model=list[McpToolOut])
async def list_mcp_tools(
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> list[McpToolOut]:
    snapshot = await mcp_service.get_registry_snapshot(db)
    # Persist any registry sync performed for this listing (the
    # snapshot sync runs in a savepoint; the route owns the commit).
    await db.commit()
    rows = await mcp_service._registry_rows(db)
    # Snapshot keys are exposed names (external tools are prefixed,
    # issue #140); registry rows keep the remote name per server.
    by_key = {(row.server_id, row.tool_name): row for row in rows}
    out = []
    for name, entry in snapshot.items():
        row = by_key.get(
            (entry["server_id"], entry.get("remote_tool_name") or name)
        )
        if row is None:
            continue
        out.append(
            McpToolOut(
                server_id=entry["server_id"],
                tool_name=name,
                description=entry["description"] or None,
                input_schema=entry["input_schema"],
                schema_hash=row.schema_hash,
                enabled=entry["enabled"],
                permission_scope=entry["permission_scope"],
                cost_model=row.cost_model,
                last_health_check=row.last_health_check.isoformat()
                if row.last_health_check
                else None,
                last_error=row.last_error,
            )
        )
    return out


@router.post("/mcp/tools/{tool_name}/call", response_model=McpCallOut)
async def call_mcp_tool(
    tool_name: str,
    body: McpCallIn,
    request: Request,
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> McpCallOut:
    user_id = str(current_user.id)
    correlation_id = getattr(request.state, "correlation_id", None)
    conversation_id = body.conversation_id or ""

    if conversation_id:
        owned = (
            await db.execute(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if owned is None:
            record_audit_event(
                db,
                "tool_call_denied",
                user_id=user_id,
                conversation_id=conversation_id,
                correlation_id=correlation_id,
                status="failed",
                tool_name=tool_name,
                error_message="conversation is not owned by the caller",
                error_code="tool_permission_denied",
            )
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="conversation is not owned by the caller",
            )

    snapshot = await mcp_service.get_registry_snapshot(db)
    record_audit_event(
        db,
        "tool_call_started",
        user_id=user_id,
        conversation_id=conversation_id or None,
        correlation_id=correlation_id,
        tool_name=tool_name,
    )
    await db.commit()

    result = await mcp_service.invoke_mcp_tool(
        snapshot=snapshot,
        tool_name=tool_name,
        arguments=body.arguments or {},
        user_id=user_id,
        conversation_id=conversation_id,
        correlation_id=correlation_id,
    )
    error_type = result.get("error_type")
    if error_type == "tool_permission_denied":
        event_name = "tool_call_denied"
    elif result.get("error"):
        event_name = "tool_call_failed"
    else:
        event_name = "tool_call_succeeded"
    record_audit_event(
        db,
        event_name,
        user_id=user_id,
        conversation_id=conversation_id or None,
        correlation_id=correlation_id,
        status="failed" if result.get("error") else "succeeded",
        tool_name=tool_name,
        error_message=result.get("error"),
        error_code=error_type,
        event_metadata={
            "content_chars": len(result.get("content") or ""),
            "via": "mcp_api",
        },
    )
    await db.commit()
    return McpCallOut(
        tool_name=tool_name,
        ok=not result.get("error"),
        content=result.get("content") or "",
        error=result.get("error"),
        error_type=error_type,
    )
