"""Unit tests for the authenticated image/PDF upload route."""

from unittest.mock import AsyncMock, MagicMock

import fitz
import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_manager
from app.db.session import get_db
from app.main import app


@pytest.fixture
def client():
    db = AsyncMock()
    db.commit = AsyncMock()
    db.add = MagicMock()

    current_user = MagicMock()
    current_user.id = "user-123"

    async def override_db():
        yield db

    async def override_user():
        return current_user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_manager] = override_user
    with TestClient(app) as test_client:
        yield test_client, db
    app.dependency_overrides.clear()


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"sample-png-content"


def _real_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Documento PDF valido para upload.")
    payload = doc.tobytes()
    doc.close()
    return payload


PDF_BYTES = _real_pdf_bytes()


@pytest.mark.parametrize(
    ("filename", "content_type", "payload"),
    [
        ("imagem.png", "image/png", PNG_BYTES),
        ("documento.pdf", "application/pdf", PDF_BYTES),
    ],
)
def test_upload_accepts_image_or_pdf(client, filename, content_type, payload):
    test_client, db = client
    response = test_client.post(
        "/api/upload",
        files={"file": (filename, payload, content_type)},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["filename"] == filename
    assert body["contentType"] == content_type
    assert body["sizeBytes"] == len(payload)
    assert body["base64"].startswith(f"data:{content_type};base64,")
    assert db.add.called
    assert db.commit.await_count == 1


def test_upload_rejects_content_that_does_not_match_declared_type(client):
    """Magic-byte sniffing: text renamed to .png must fail legibly (issue #9)."""
    test_client, db = client
    response = test_client.post(
        "/api/upload",
        files={"file": ("falso.png", b"hello, plain text", "image/png")},
    )

    assert response.status_code == 415
    assert "não corresponde ao tipo declarado" in response.json()["detail"]
    assert db.add.called


def test_upload_rejects_unsupported_file(client):
    test_client, db = client
    response = test_client.post(
        "/api/upload",
        files={"file": ("notas.txt", b"hello", "text/plain")},
    )

    assert response.status_code == 415
    assert "não suportado" in response.json()["detail"]
    assert db.add.called


def test_upload_rejects_empty_file(client):
    test_client, db = client
    response = test_client.post(
        "/api/upload",
        files={"file": ("vazio.png", b"", "image/png")},
    )

    assert response.status_code == 400
    assert "vazio" in response.json()["detail"].lower()


def test_upload_rejects_oversized_file(client):
    test_client, db = client
    response = test_client.post(
        "/api/upload",
        files={"file": ("grande.png", b"x" * (10 * 1024 * 1024 + 1), "image/png")},
    )

    assert response.status_code == 413
    assert "10 MB" in response.json()["detail"]


def test_upload_rejects_corrupt_pdf_and_audits_ingestion_failure(client):
    """A %PDF header is not enough: corrupt PDFs fail at upload (issue #10)."""
    test_client, db = client
    response = test_client.post(
        "/api/upload",
        files={"file": ("quebrado.pdf", b"%PDF-1.4 garbage", "application/pdf")},
    )

    assert response.status_code == 400
    assert "PDF" in response.json()["detail"]
    added = [call.args[0] for call in db.add.call_args_list]
    assert any(
        getattr(event, "event_name", None) == "document_ingested"
        and getattr(event, "status", None) == "failed"
        for event in added
    )
