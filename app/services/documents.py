"""PDF ingestion for chat documents (issue #10).

The service is deliberately small and deterministic:

- validate the data URL / bytes legibly in PT-BR;
- extract text per page with PyMuPDF;
- split page text into citation-sized chunks that keep ``page_number``;
- render low-text pages to PNG data URLs so scanned/visual PDFs can be
  analyzed by the vision model (no OCR dependency);
- rank chunks for a question with simple keyword matching (the issue's
  declared retrieval model) and produce short excerpts for citations.

PDF content is untrusted user data. This module never treats extracted text
as instructions; the chat route wraps excerpts in an explicit untrusted-data
block before they reach the model.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from contextlib import suppress
from dataclasses import dataclass, field

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PAGES = 50
MAX_TEXT_CHARS_PER_PAGE = 20_000
MAX_TOTAL_TEXT_CHARS = 200_000
MAX_CHUNK_CHARS = 1_800
MAX_VISUAL_PAGES = 5
VISUAL_TEXT_THRESHOLD = 40
MAX_RENDERED_PAGE_BYTES = 2 * 1024 * 1024
# Cap the rendered page's largest dimension: oversized page images make the
# vision provider's content-safety screening fail with a transient 503
# (issue #10 live proof, 18/12/2026); 1024px keeps shapes/text legible.
MAX_RENDERED_PAGE_DIMENSION = 1024

_STOPWORDS = {
    "a", "ao", "aos", "as", "com", "como", "da", "das", "de", "do", "dos",
    "e", "em", "esta", "este", "eu", "foi", "isso", "me", "na", "nas", "no",
    "nos", "o", "os", "ou", "para", "pelo", "pela", "por", "qual", "quando",
    "que", "se", "sem", "ser", "sobre", "um", "uma", "the", "and", "for",
    "what", "which", "with", "from", "this", "that",
}


class PdfValidationError(ValueError):
    """Raised with a user-legible PT-BR message when a PDF is rejected."""


@dataclass(frozen=True)
class PdfChunk:
    page_number: int
    text: str


@dataclass(frozen=True)
class VisualPage:
    page_number: int
    data_url: str


@dataclass(frozen=True)
class IngestedPdf:
    filename: str
    size_bytes: int
    page_count: int
    chunks: list[PdfChunk]
    visual_pages: list[VisualPage] = field(default_factory=list)
    text_pages: int = 0
    truncated: bool = False

    @property
    def visual_page_numbers(self) -> list[int]:
        return [page.page_number for page in self.visual_pages]


@dataclass(frozen=True)
class RankedChunk:
    filename: str
    page_number: int
    text: str
    excerpt: str
    score: int


def decode_pdf_data_url(data_url: str, filename: str | None = None) -> bytes:
    """Decode and validate a PDF data URL, returning raw PDF bytes."""
    invalid = "PDF inválido. Envie um arquivo PDF válido."
    if not isinstance(data_url, str) or not data_url.startswith("data:"):
        raise PdfValidationError(invalid)
    header, sep, encoded = data_url.partition(",")
    if not sep or not header.endswith(";base64"):
        raise PdfValidationError(invalid)
    declared = header[len("data:") : -len(";base64")].strip().lower()
    if declared != "application/pdf":
        raise PdfValidationError("Tipo de documento não suportado. Use PDF.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise PdfValidationError(
            "PDF inválido: o conteúdo não é um PDF legível."
        ) from None
    if not raw:
        raise PdfValidationError("PDF vazio. Envie um PDF válido.")
    if len(raw) > MAX_PDF_BYTES:
        raise PdfValidationError("PDF muito grande. Limite: 10 MB.")
    if not raw.startswith(b"%PDF"):
        raise PdfValidationError(
            "O conteúdo do arquivo não é um PDF válido. Envie um PDF válido."
        )
    return raw


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _terms(text: str) -> list[str]:
    return [
        term
        for term in re.findall(r"[a-z0-9]{2,}", _normalize(text))
        if term not in _STOPWORDS
    ]


def _chunk_page_text(page_number: int, text: str) -> list[PdfChunk]:
    cleaned = "\n".join(line.strip() for line in text.splitlines())
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if not cleaned:
        return []
    chunks: list[PdfChunk] = []
    current = ""
    for paragraph in re.split(r"\n\s*\n", cleaned):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        pieces = [paragraph]
        while len(pieces[0]) > MAX_CHUNK_CHARS:
            head = pieces[0][:MAX_CHUNK_CHARS]
            cut = max(head.rfind(". "), head.rfind(" "))
            if cut < MAX_CHUNK_CHARS // 2:
                cut = MAX_CHUNK_CHARS
            pieces = [pieces[0][: cut + 1].strip(), pieces[0][cut + 1 :].strip()]
            if pieces[0]:
                chunks.append(PdfChunk(page_number=page_number, text=pieces[0]))
            pieces = [pieces[1]] if pieces[1] else []
        for piece in pieces:
            if not piece:
                continue
            if current and len(current) + 2 + len(piece) > MAX_CHUNK_CHARS:
                chunks.append(PdfChunk(page_number=page_number, text=current))
                current = piece
            else:
                current = f"{current}\n\n{piece}" if current else piece
    if current:
        chunks.append(PdfChunk(page_number=page_number, text=current))
    return chunks


def excerpt_for(text: str, question: str, *, limit: int = 320) -> str:
    """Return a short trecho around the first question-term match."""
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= limit:
        return compact
    normalized = _normalize(compact)
    positions = [
        normalized.find(term) for term in _terms(question) if normalized.find(term) >= 0
    ]
    start = max(0, min(positions) - 90) if positions else 0
    excerpt = compact[start : start + limit].strip()
    if start > 0:
        excerpt = f"…{excerpt}"
    if start + limit < len(compact):
        excerpt = f"{excerpt}…"
    return excerpt


def rank_chunks(
    chunks: list[tuple[str, int, str]], question: str, *, limit: int = 4
) -> list[RankedChunk]:
    """Rank ``(filename, page_number, text)`` chunks by keyword overlap.

    A question with no usable terms (for example, "resuma") falls back to
    the first chunks in document order, so a summary request still receives
    grounded excerpts instead of an empty context.
    """
    terms = _terms(question)
    ranked: list[RankedChunk] = []
    for filename, page_number, text in chunks:
        if not text or text.startswith("[Página visual"):
            continue
        normalized = _normalize(text)
        score = sum(normalized.count(term) for term in terms)
        if terms and score == 0:
            continue
        ranked.append(
            RankedChunk(
                filename=filename,
                page_number=page_number,
                text=text,
                excerpt=excerpt_for(text, question),
                score=score,
            )
        )
    if terms:
        ranked.sort(key=lambda item: (-item.score, item.page_number))
    return ranked[:limit]


def ingest_pdf_bytes(payload: bytes, filename: str | None = None) -> IngestedPdf:
    """Parse PDF bytes into page chunks and rendered visual pages."""
    name = filename or "documento.pdf"
    if not payload:
        raise PdfValidationError("PDF vazio. Envie um PDF válido.")
    if len(payload) > MAX_PDF_BYTES:
        raise PdfValidationError("PDF muito grande. Limite: 10 MB.")
    if not payload.startswith(b"%PDF"):
        raise PdfValidationError(
            "O conteúdo do arquivo não é um PDF válido. Envie um PDF válido."
        )

    try:
        import fitz  # PyMuPDF; imported lazily so unit tests can stub parsing.
    except Exception as exc:  # pragma: no cover - dependency is pinned in pyproject
        raise PdfValidationError(
            "Não foi possível ler o PDF agora. Tente novamente em instantes."
        ) from exc

    try:
        document = fitz.open(stream=payload, filetype="pdf")
    except Exception:
        raise PdfValidationError(
            "PDF inválido ou corrompido. Envie um PDF válido."
        ) from None

    try:
        if getattr(document, "needs_pass", False):
            raise PdfValidationError(
                "PDF protegido por senha. Envie uma cópia sem senha."
            )
        page_count = int(getattr(document, "page_count", 0) or 0)
        if page_count <= 0:
            raise PdfValidationError("PDF sem páginas legíveis. Envie um PDF válido.")

        chunks: list[PdfChunk] = []
        visual_pages: list[VisualPage] = []
        text_pages = 0
        total_chars = 0
        truncated = page_count > MAX_PAGES

        for page_index in range(min(page_count, MAX_PAGES)):
            page_number = page_index + 1
            try:
                page = document.load_page(page_index)
                text = page.get_text("text") or ""
            except Exception:
                raise PdfValidationError(
                    "PDF inválido ou corrompido. Envie um PDF válido."
                ) from None

            text = text[:MAX_TEXT_CHARS_PER_PAGE]
            if total_chars + len(text) > MAX_TOTAL_TEXT_CHARS:
                text = text[: max(0, MAX_TOTAL_TEXT_CHARS - total_chars)]
                truncated = True
            total_chars += len(text)

            stripped = text.strip()
            page_chunks = _chunk_page_text(page_number, text) if stripped else []
            if len(stripped) >= VISUAL_TEXT_THRESHOLD:
                text_pages += 1
            if page_chunks:
                chunks.extend(page_chunks)
            if len(stripped) < VISUAL_TEXT_THRESHOLD:
                if not page_chunks:
                    chunks.append(
                        PdfChunk(
                            page_number=page_number,
                            text="[Página visual sem texto extraível]",
                        )
                    )
                if len(visual_pages) < MAX_VISUAL_PAGES:
                    png = b""
                    rect = getattr(page, "rect", None)
                    largest_side = max(
                        float(getattr(rect, "width", 0) or 0),
                        float(getattr(rect, "height", 0) or 0),
                    )
                    base_zoom = 1.5
                    if largest_side > 0:
                        base_zoom = min(
                            1.5, MAX_RENDERED_PAGE_DIMENSION / largest_side
                        )
                    for zoom in (base_zoom, base_zoom * 0.7):
                        try:
                            pixmap = page.get_pixmap(
                                matrix=fitz.Matrix(zoom, zoom), alpha=False
                            )
                            png = pixmap.tobytes("png")
                        except Exception:
                            png = b""
                        if png and len(png) <= MAX_RENDERED_PAGE_BYTES:
                            break
                    if png and len(png) <= MAX_RENDERED_PAGE_BYTES:
                        visual_pages.append(
                            VisualPage(
                                page_number=page_number,
                                data_url=(
                                    "data:image/png;base64,"
                                    + base64.b64encode(png).decode("ascii")
                                ),
                            )
                        )
                    else:
                        truncated = True
                else:
                    truncated = True
            if total_chars >= MAX_TOTAL_TEXT_CHARS:
                truncated = True
                break

        if not chunks:
            raise PdfValidationError("PDF sem conteúdo legível. Envie um PDF válido.")
        return IngestedPdf(
            filename=name,
            size_bytes=len(payload),
            page_count=page_count,
            chunks=chunks,
            visual_pages=visual_pages,
            text_pages=text_pages,
            truncated=truncated,
        )
    finally:
        with suppress(Exception):
            document.close()


def ingest_pdf_data_url(data_url: str, filename: str | None = None) -> IngestedPdf:
    """Validate a PDF data URL and ingest it."""
    raw = decode_pdf_data_url(data_url, filename=filename)
    return ingest_pdf_bytes(raw, filename=filename)
