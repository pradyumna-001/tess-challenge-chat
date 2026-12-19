"""PDF ingestion for chat documents (issues #10 and #123).

The service is deliberately small and deterministic:

- validate the data URL / bytes legibly in PT-BR;
- extract text per page with PyMuPDF;
- split page text into citation-sized chunks that keep ``page_number``;
- for low-text (scanned/image) pages, run local OCR (Tesseract, issue
  #123) so the recovered text joins the same chunking/RAG pipeline with
  page citations — zero provider cost and no vision-provider dependency;
- only when OCR recovers no usable text, render the page to a PNG data
  URL so the vision model remains a secondary path for visual pages;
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
import shutil
import subprocess
import unicodedata
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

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
# Local OCR (issue #123): scanned pages are OCRed with Tesseract inside
# the container instead of depending on the vision provider, whose
# fallback timed out repeatedly on the 18/12/2026 scanned-PDF proofs.
# OCR renders at a higher resolution than the vision path (~300 dpi
# class) and is bounded per page and per document so a hostile PDF
# cannot stall ingestion. When the binary is absent (e.g. CI), OCR
# yields "" and the previous visual-page behavior is preserved.
MAX_OCR_PAGES = 10
MAX_OCR_RENDERED_DIMENSION = 2400
MAX_OCR_RENDERED_BYTES = 8 * 1024 * 1024
OCR_TIMEOUT_SECONDS = 20
# A scanned page whose only text is a short title (the #123 proof
# fixture's "TRILHA PDF TESTE 2026" is 21 chars) must still take the
# OCR/text path, so the OCR acceptance bar is lower than the native
# text threshold — but it requires real words, not OCR noise from a
# figure-only page.
OCR_MIN_TEXT_CHARS = 10
OCR_MIN_WORDS = 2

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
    ocr_pages: int = 0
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


def _ocr_png_bytes(png: bytes) -> str:
    """OCR a rendered page PNG with local Tesseract (issue #123).

    Returns the recovered text, or "" when Tesseract is unavailable or
    fails — OCR is a best-effort local path and must never break
    ingestion; the caller falls back to the visual page. Kept as a
    module-level function so tests can stub it without the binary.
    """
    if not png:
        return ""
    binary = shutil.which("tesseract")
    if not binary:
        return ""
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [binary, "stdin", "stdout", "-l", "por+eng", "--psm", "6"],
            input=png,
            capture_output=True,
            timeout=OCR_TIMEOUT_SECONDS,
            check=False,
        )
    except Exception:
        return ""
    if completed.returncode != 0:
        return ""
    text = completed.stdout.decode("utf-8", errors="replace")
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _render_page_png(
    page: Any,
    fitz: Any,
    max_dimension: int,
    preferred_zoom: float = 1.5,
    max_bytes: int = MAX_RENDERED_PAGE_BYTES,
) -> bytes:
    """Render a page to PNG bytes capped at ``max_dimension`` px."""
    rect = getattr(page, "rect", None)
    largest_side = max(
        float(getattr(rect, "width", 0) or 0),
        float(getattr(rect, "height", 0) or 0),
    )
    base_zoom = preferred_zoom
    if largest_side > 0:
        base_zoom = min(base_zoom, max_dimension / largest_side)
    for zoom in (base_zoom, base_zoom * 0.7):
        try:
            pixmap = page.get_pixmap(
                matrix=fitz.Matrix(zoom, zoom), alpha=False
            )
            png = pixmap.tobytes("png")
        except Exception:
            png = b""
        if png and len(png) <= max_bytes:
            return png
    return b""


def _ocr_text_usable(ocr_text: str) -> bool:
    """True when OCR recovered real words worth citing (issue #123)."""
    stripped = ocr_text.strip()
    if len(stripped) < OCR_MIN_TEXT_CHARS:
        return False
    words = re.findall(r"[A-Za-zÀ-ÿ0-9]{2,}", stripped)
    return len(words) >= OCR_MIN_WORDS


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
        ocr_pages = 0
        ocr_attempts = 0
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
                chunks.extend(page_chunks)
            else:
                # Low-text page (issue #123): local OCR first, but only
                # when the page has no native text layer at all. A page
                # with short native text (caption/labels over a figure)
                # keeps the previous behavior — native chunks plus the
                # visual page — so OCR of a few labels cannot suppress
                # the vision path for the figure itself. Recovered OCR
                # text joins the same chunking/RAG pipeline with page
                # citations; vision stays secondary for pages OCR
                # cannot read (figures, handwriting, binary absent).
                ocr_text = ""
                # Bound OCR *attempts*, not just successes: a PDF of
                # unreadable pages must not pay the OCR timeout per page.
                if not stripped and ocr_attempts < MAX_OCR_PAGES:
                    ocr_attempts += 1
                    ocr_png = _render_page_png(
                        page,
                        fitz,
                        MAX_OCR_RENDERED_DIMENSION,
                        preferred_zoom=3.0,
                        max_bytes=MAX_OCR_RENDERED_BYTES,
                    )
                    if ocr_png:
                        remaining = max(
                            0, MAX_TOTAL_TEXT_CHARS - total_chars
                        )
                        ocr_text = _ocr_png_bytes(ocr_png)[
                            : min(MAX_TEXT_CHARS_PER_PAGE, remaining)
                        ]
                if _ocr_text_usable(ocr_text):
                    ocr_pages += 1
                    text_pages += 1
                    total_chars += len(ocr_text)
                    chunks.extend(_chunk_page_text(page_number, ocr_text))
                else:
                    if page_chunks:
                        chunks.extend(page_chunks)
                    else:
                        chunks.append(
                            PdfChunk(
                                page_number=page_number,
                                text="[Página visual sem texto extraível]",
                            )
                        )
                    if len(visual_pages) < MAX_VISUAL_PAGES:
                        png = _render_page_png(
                            page, fitz, MAX_RENDERED_PAGE_DIMENSION
                        )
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
            ocr_pages=ocr_pages,
            truncated=truncated,
        )
    finally:
        with suppress(Exception):
            document.close()


def ingest_pdf_data_url(data_url: str, filename: str | None = None) -> IngestedPdf:
    """Validate a PDF data URL and ingest it."""
    raw = decode_pdf_data_url(data_url, filename=filename)
    return ingest_pdf_bytes(raw, filename=filename)
