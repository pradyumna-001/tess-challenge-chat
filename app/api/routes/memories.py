"""Memory control routes (issue #69, ADR 046).

``GET    /memories``            — list the user's memories with provenance
``DELETE /memories/{memory_id}`` — delete one memory (audited)
``DELETE /memories``            — delete all memories (audited each)

Deletion is a status flip: the fact leaves retrieval immediately
while the audit chain keeps its provenance (hash, source ids).
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_manager
from app.db.session import get_db
from app.services import memory as memory_service

router = APIRouter(tags=["memories"])


class MemoryOut(BaseModel):
    id: str
    fact: str
    category: str
    entities: list[str]
    confidence: float | None = None
    status: str
    source_conversation_id: str | None = None
    source_message_id: str | None = None
    superseded_by_id: str | None = None
    created_at: datetime
    updated_at: datetime


class MemoryDeleteOut(BaseModel):
    deleted: bool
    id: str


class MemoryDeleteAllOut(BaseModel):
    deleted_count: int


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.get("/memories", response_model=list[MemoryOut])
async def list_memories(
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> list[MemoryOut]:
    rows = await memory_service.list_memories(db, str(current_user.id))
    return [
        MemoryOut(
            id=str(row.id),
            fact=row.fact,
            category=row.category,
            entities=list(row.entities or []),
            confidence=row.confidence,
            status=row.status,
            source_conversation_id=row.source_conversation_id,
            source_message_id=row.source_message_id,
            superseded_by_id=row.superseded_by_id,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        for row in rows
    ]


@router.delete("/memories/{memory_id}", response_model=MemoryDeleteOut)
async def delete_memory(
    memory_id: str,
    request: Request,
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> MemoryDeleteOut:
    deleted = await memory_service.delete_memory(
        db,
        user_id=str(current_user.id),
        memory_id=memory_id,
        correlation_id=_correlation_id(request),
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="memory not found"
        )
    return MemoryDeleteOut(deleted=True, id=memory_id)


@router.delete("/memories", response_model=MemoryDeleteAllOut)
async def delete_all_memories(
    request: Request,
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> MemoryDeleteAllOut:
    count = await memory_service.delete_all_memories(
        db,
        user_id=str(current_user.id),
        correlation_id=_correlation_id(request),
    )
    return MemoryDeleteAllOut(deleted_count=count)
