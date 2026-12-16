"""Unit tests for the authenticated image/PDF upload route."""

from unittest.mock import AsyncMock, MagicMock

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


@pytest.mark.parametrize(
    ("filename", "content_type"),
    [
        ("imagem.png", "image/png"),
        ("documento.pdf", "application/pdf"),
    ],
)
def test_upload_accepts_image_or_pdf(client, filename, content_type):
    test_client, db = client
    response = test_client.post(
        "/api/upload",
        files={"file": (filename, b"sample-file-content", content_type)},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["filename"] == filename
    assert body["contentType"] == content_type
    assert body["sizeBytes"] == len(b"sample-file-content")
    assert body["base64"].startswith(f"data:{content_type};base64,")
    assert db.add.called
    assert db.commit.await_count == 1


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
