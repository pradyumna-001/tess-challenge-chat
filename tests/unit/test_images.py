"""Unit tests for app.services.images (issue #9 vision validation)."""

import base64

import pytest

from app.services.images import (
    MAX_IMAGE_BYTES,
    ImageValidationError,
    sniff_document_type,
    sniff_image_type,
    validate_image_data_url,
)

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 32
GIF_BYTES = b"GIF89a" + b"\x00" * 32
WEBP_BYTES = b"RIFF" + b"\x00" * 4 + b"WEBP" + b"\x00" * 16
PDF_BYTES = b"%PDF-1.4 sample"


def _data_url(content_type: str, payload: bytes) -> str:
    return f"data:{content_type};base64,{base64.b64encode(payload).decode()}"


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (PNG_BYTES, "image/png"),
        (JPEG_BYTES, "image/jpeg"),
        (GIF_BYTES, "image/gif"),
        (WEBP_BYTES, "image/webp"),
        (b"plain text", None),
        (b"", None),
    ],
)
def test_sniff_image_type(payload, expected):
    assert sniff_image_type(payload) == expected


def test_sniff_document_type_covers_pdf():
    assert sniff_document_type(PDF_BYTES) == "application/pdf"
    assert sniff_document_type(PNG_BYTES) == "image/png"
    assert sniff_document_type(b"hello") is None


def test_validate_accepts_real_png():
    image = validate_image_data_url(_data_url("image/png", PNG_BYTES), filename="foto.png")
    assert image.content_type == "image/png"
    assert image.size_bytes == len(PNG_BYTES)
    assert image.data_url.startswith("data:image/png;base64,")
    assert image.filename == "foto.png"


def test_validate_normalizes_jpg_alias():
    image = validate_image_data_url(_data_url("image/jpg", JPEG_BYTES))
    assert image.content_type == "image/jpeg"
    assert image.data_url.startswith("data:image/jpeg;base64,")


def test_validate_rejects_bytes_that_do_not_match_declared_type():
    with pytest.raises(ImageValidationError, match="não é uma imagem válida"):
        validate_image_data_url(_data_url("image/png", b"hello, not a png"))


def test_validate_rejects_unsupported_type():
    with pytest.raises(ImageValidationError, match="não suportado"):
        validate_image_data_url(_data_url("image/bmp", PNG_BYTES))


def test_validate_rejects_undecodable_base64():
    with pytest.raises(ImageValidationError, match="não é uma imagem legível"):
        validate_image_data_url("data:image/png;base64,%%%not-base64%%%")


def test_validate_rejects_oversized_image():
    big = PNG_BYTES + b"\x00" * MAX_IMAGE_BYTES
    with pytest.raises(ImageValidationError, match="máx. 5 MB"):
        validate_image_data_url(_data_url("image/png", big))


def test_validate_rejects_non_data_url():
    with pytest.raises(ImageValidationError, match="Imagem inválida"):
        validate_image_data_url("https://example.com/foto.png")
