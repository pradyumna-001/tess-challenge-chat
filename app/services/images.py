"""Image validation for vision turns (issue #9).

Two gates, both legible in PT-BR:

- ``sniff_*`` reads magic bytes, so a renamed text file cannot pass as an
  image just by declaring ``image/png`` (the upload route and the chat
  route share this check).
- ``validate_image_data_url`` validates the base64 data URL the frontend
  sends with a chat message: declared type, decodable base64, size cap,
  and magic bytes matching the declared type.

The size cap for analysis (5 MB) is stricter than the upload cap (10 MB):
the data URL is persisted as a message part and re-sent as model context
on follow-up turns, so an unbounded image would bloat both.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

MAX_IMAGE_BYTES = 5 * 1024 * 1024

_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}


class ImageValidationError(ValueError):
    """Raised with a user-legible PT-BR message when an image is rejected."""


@dataclass(frozen=True)
class ValidatedImage:
    content_type: str
    size_bytes: int
    data_url: str
    filename: str | None = None


def sniff_image_type(payload: bytes) -> str | None:
    """Return the image MIME type implied by magic bytes, or None."""
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if payload.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if payload.startswith(b"GIF87a") or payload.startswith(b"GIF89a"):
        return "image/gif"
    if len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
        return "image/webp"
    return None


def sniff_document_type(payload: bytes) -> str | None:
    """Sniff images and PDFs (the upload route's accepted set)."""
    image_type = sniff_image_type(payload)
    if image_type is not None:
        return image_type
    if payload.startswith(b"%PDF"):
        return "application/pdf"
    return None


def validate_image_data_url(
    data_url: str, filename: str | None = None
) -> ValidatedImage:
    """Validate a base64 image data URL, returning the normalized image.

    Raises ``ImageValidationError`` with a PT-BR message the chat can show
    verbatim when the image is malformed, unsupported, oversized, or its
    bytes do not match the declared type.
    """
    invalid = "Imagem inválida. Envie uma imagem PNG, JPG, WEBP ou GIF."
    if not isinstance(data_url, str) or not data_url.startswith("data:"):
        raise ImageValidationError(invalid)
    header, sep, encoded = data_url.partition(",")
    if not sep or not header.endswith(";base64"):
        raise ImageValidationError(invalid)
    declared = header[len("data:") : -len(";base64")].strip().lower()
    if declared == "image/jpg":
        declared = "image/jpeg"
    if declared not in _IMAGE_TYPES:
        raise ImageValidationError(
            "Tipo de imagem não suportado. Use PNG, JPG, WEBP ou GIF."
        )
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ImageValidationError(
            "Imagem inválida: o conteúdo não é uma imagem legível."
        ) from None
    if not raw:
        raise ImageValidationError("Imagem vazia. Envie uma imagem válida.")
    if len(raw) > MAX_IMAGE_BYTES:
        raise ImageValidationError(
            "Imagem muito grande para análise (máx. 5 MB). Envie uma imagem menor."
        )
    if sniff_image_type(raw) != declared:
        raise ImageValidationError(
            "O conteúdo do arquivo não é uma imagem válida do tipo "
            "declarado. Envie uma imagem PNG, JPG, WEBP ou GIF."
        )
    return ValidatedImage(
        content_type=declared,
        size_bytes=len(raw),
        data_url=f"data:{declared};base64,{encoded}",
        filename=filename,
    )
