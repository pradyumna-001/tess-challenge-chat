"""Connector routes (issue #46): Google Drive OAuth grant lifecycle.

GET    /connectors/google-drive/status    — configured/connected state
GET    /connectors/google-drive/authorize — OAuth consent URL (auth)
GET    /connectors/google-drive/callback  — OAuth redirect target
GET    /connectors/google-drive/files     — list files (grant required)
DELETE /connectors/google-drive           — revoke grant (audited)
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_manager
from app.db.session import get_db
from app.services import connectors as svc

router = APIRouter(tags=["connectors"])


class StatusOut(BaseModel):
    provider: str
    configured: bool
    connected: bool


class AuthorizeOut(BaseModel):
    authorize_url: str


class FileOut(BaseModel):
    id: str
    name: str
    mime_type: str | None = None
    modified_time: str | None = None
    web_view_link: str | None = None


def _cid(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.get("/connectors/google-drive/status", response_model=StatusOut)
async def status(
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> StatusOut:
    grant = await svc.get_grant(db, str(current_user.id))
    return StatusOut(
        provider=svc.PROVIDER,
        configured=svc.is_configured(),
        connected=bool(grant and grant.revoked_at is None),
    )


@router.get("/connectors/google-drive/authorize", response_model=AuthorizeOut)
async def authorize(current_user=Depends(get_current_manager)) -> AuthorizeOut:
    try:
        url, _state = svc.build_authorize_url(str(current_user.id))
    except svc.ConnectorError as exc:
        raise HTTPException(status_code=503, detail=exc.fallback) from exc
    return AuthorizeOut(authorize_url=url)


@router.get("/connectors/google-drive/callback")
async def callback(
    code: str,
    state: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    user_id = state.split(".", 1)[0] if "." in state else ""
    if not user_id:
        raise HTTPException(status_code=400, detail="invalid oauth state")
    try:
        await svc.exchange_code(db, user_id, code, correlation_id=_cid(request))
    except svc.ConnectorError as exc:
        raise HTTPException(status_code=502, detail=exc.fallback) from exc
    return RedirectResponse(url="/settings?connector=google_drive&connected=1")


@router.get("/connectors/google-drive/files", response_model=list[FileOut])
async def files(
    request: Request,
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> list[FileOut]:
    try:
        rows = await svc.list_drive_files(
            db, str(current_user.id), correlation_id=_cid(request)
        )
    except svc.ConnectorError as exc:
        code = 403 if exc.code == "connector_no_grant" else 502
        raise HTTPException(status_code=code, detail=exc.fallback) from exc
    return [
        FileOut(
            id=r.get("id", ""),
            name=r.get("name", ""),
            mime_type=r.get("mimeType"),
            modified_time=r.get("modifiedTime"),
            web_view_link=r.get("webViewLink"),
        )
        for r in rows
    ]


@router.delete("/connectors/google-drive")
async def revoke(
    request: Request,
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    revoked = await svc.revoke_grant(
        db, str(current_user.id), correlation_id=_cid(request)
    )
    return {"revoked": revoked}
