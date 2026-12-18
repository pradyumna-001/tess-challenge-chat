"""Authenticated file-upload endpoint (images and PDFs)."""

from __future__ import annotations

import base64
import uuid

from fastapi import APIRouter, Depends, Request, UploadFile, status
from fastapi.exceptions import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_manager
from app.db.models import AuditEvent
from app.db.session import get_db
from app.services.images import sniff_document_type

router = APIRouter(prefix="/upload", tags=["uploads"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_CONTENT_TYPES = {
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/webp",
    "image/gif",
    "application/pdf",
}


async def _audit_upload(
    db: AsyncSession,
    request: Request,
    user_id: str,
    *,
    content_type: str | None,
    size_bytes: int,
    succeeded: bool,
    error_message: str | None = None,
) -> None:
    db.add(
        AuditEvent(
            event_name="document_uploaded",
            user_id=user_id,
            conversation_id=None,
            correlation_id=getattr(request.state, "correlation_id", "") or "",
            status="succeeded" if succeeded else "failed",
            error_message=error_message,
            event_metadata={
                "content_type": content_type,
                "size_bytes": size_bytes,
            },
        )
    )
    await db.commit()


@router.post("", status_code=status.HTTP_200_OK)
async def upload_file(
    request: Request,
    file: UploadFile,
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Receive and validate one image or PDF, returning a base64 payload."""
    content_type = (file.content_type or "").lower()
    filename = file.filename or "arquivo"

    if content_type not in ALLOWED_CONTENT_TYPES:
        await _audit_upload(
            db,
            request,
            str(current_user.id),
            content_type=content_type,
            size_bytes=0,
            succeeded=False,
            error_message="unsupported file type",
        )
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Tipo de arquivo não suportado. Use imagem (PNG/JPG/WEBP/GIF) ou PDF.",
        )

    payload = await file.read(MAX_UPLOAD_BYTES + 1)
    size_bytes = len(payload)
    if size_bytes == 0:
        await _audit_upload(
            db,
            request,
            str(current_user.id),
            content_type=content_type,
            size_bytes=0,
            succeeded=False,
            error_message="empty file",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Arquivo vazio.",
        )
    if size_bytes > MAX_UPLOAD_BYTES:
        await _audit_upload(
            db,
            request,
            str(current_user.id),
            content_type=content_type,
            size_bytes=size_bytes,
            succeeded=False,
            error_message="file exceeds 10 MB",
        )
        raise HTTPException(
            status_code=413,
            detail="Arquivo muito grande. Limite: 10 MB.",
        )

    # Magic-byte sniffing: the declared content type is client-controlled,
    # so a renamed text file must not pass as an image or PDF.
    declared = "image/jpeg" if content_type == "image/jpg" else content_type
    if sniff_document_type(payload) != declared:
        await _audit_upload(
            db,
            request,
            str(current_user.id),
            content_type=content_type,
            size_bytes=size_bytes,
            succeeded=False,
            error_message="content does not match declared type",
        )
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="O conteúdo do arquivo não corresponde ao tipo declarado. Envie uma imagem (PNG/JPG/WEBP/GIF) ou PDF válido.",
        )

    upload_id = str(uuid.uuid4())
    base64_payload = (
        f"data:{content_type};base64,"
        f"{base64.b64encode(payload).decode('ascii')}"
    )
    await _audit_upload(
        db,
        request,
        str(current_user.id),
        content_type=content_type,
        size_bytes=size_bytes,
        succeeded=True,
    )

    return {
        "id": upload_id,
        "filename": filename,
        "contentType": content_type,
        "sizeBytes": size_bytes,
        "base64": base64_payload,
        "previewUrl": "",
    }
