"""Unit tests for PDF ingestion/retrieval (issues #10 and #123)."""

import base64

import fitz
import pytest

import app.services.documents as documents_mod
from app.services.documents import (
    PdfValidationError,
    ingest_pdf_bytes,
    ingest_pdf_data_url,
    rank_chunks,
)


def _pdf_bytes(pages: list[str]) -> bytes:
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text)
    payload = doc.tobytes()
    doc.close()
    return payload


def _scanned_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.draw_circle(fitz.Point(160, 160), 60, color=(0, 0, 1), fill=(0, 0, 1))
    page.draw_rect(fitz.Rect(280, 100, 400, 220), color=(1, 0, 0), fill=(1, 0, 0))
    payload = doc.tobytes()
    doc.close()
    return payload


def test_ingest_text_pdf_keeps_page_numbers():
    payload = _pdf_bytes(
        [
            "Pagina um sobre introducao geral do documento.",
            "Pagina dois sobre prazos secundarios e anexos.",
            "Pagina tres: o codigo de verificacao e TRILHA-310 e o prazo final e 42 dias.",
        ]
    )

    ingested = ingest_pdf_bytes(payload, filename="contrato.pdf")

    assert ingested.page_count == 3
    assert ingested.text_pages == 3
    assert ingested.visual_pages == []
    page_three = [c for c in ingested.chunks if c.page_number == 3]
    assert page_three
    assert "TRILHA-310" in page_three[0].text


def test_rank_chunks_selects_page_three_and_excerpt():
    payload = _pdf_bytes(
        [
            "Pagina um sobre introducao geral do documento.",
            "Pagina dois sobre prazos secundarios e anexos.",
            "Pagina tres: o codigo de verificacao e TRILHA-310 e o prazo final e 42 dias.",
        ]
    )
    ingested = ingest_pdf_bytes(payload, filename="contrato.pdf")
    tuples = [
        (ingested.filename, chunk.page_number, chunk.text)
        for chunk in ingested.chunks
    ]

    ranked = rank_chunks(tuples, "Qual é o código de verificação?")

    assert ranked
    assert ranked[0].page_number == 3
    assert "TRILHA-310" in ranked[0].excerpt


def test_short_text_page_keeps_text_and_renders_visual_page():
    ingested = ingest_pdf_bytes(_pdf_bytes(["Codigo: ABC-123"]), filename="curto.pdf")

    assert ingested.visual_page_numbers == [1]
    assert any("ABC-123" in chunk.text for chunk in ingested.chunks)


def test_ingest_scanned_pdf_renders_visual_page():
    ingested = ingest_pdf_bytes(_scanned_pdf_bytes(), filename="scan.pdf")

    assert ingested.page_count == 1
    assert ingested.text_pages == 0
    assert ingested.visual_page_numbers == [1]
    assert ingested.visual_pages[0].data_url.startswith("data:image/png;base64,")


def test_invalid_pdf_bytes_fail_legibly():
    with pytest.raises(PdfValidationError) as exc:
        ingest_pdf_bytes(b"%PDF-1.4 garbage", filename="quebrado.pdf")

    assert "PDF" in str(exc.value)


def test_pdf_data_url_rejects_non_pdf_content():
    data_url = "data:application/pdf;base64," + base64.b64encode(b"hello").decode()

    with pytest.raises(PdfValidationError) as exc:
        ingest_pdf_data_url(data_url, filename="falso.pdf")

    assert "não é um PDF válido" in str(exc.value)

def _image_only_pdf_bytes() -> bytes:
    """PDF whose only page is a rendered image (no text layer)."""
    source = fitz.open()
    page = source.new_page()
    page.insert_text((72, 72), "TRILHA PDF TESTE 2026")
    pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
    png = pixmap.tobytes("png")
    source.close()

    doc = fitz.open()
    image_page = doc.new_page()
    image_page.insert_image(image_page.rect, stream=png)
    payload = doc.tobytes()
    doc.close()
    return payload


def test_ocr_text_joins_chunk_pipeline_with_page_citation(monkeypatch):
    monkeypatch.setattr(
        documents_mod,
        "_ocr_png_bytes",
        lambda png: "TRILHA PDF TESTE 2026\nO prazo do documento escaneado e 42 dias.",
    )

    ingested = ingest_pdf_bytes(_image_only_pdf_bytes(), filename="scan.pdf")

    assert ingested.ocr_pages == 1
    assert ingested.text_pages == 1
    assert ingested.visual_pages == []
    page_one = [c for c in ingested.chunks if c.page_number == 1]
    assert page_one
    assert "TRILHA PDF TESTE 2026" in page_one[0].text

    tuples = [
        (ingested.filename, chunk.page_number, chunk.text)
        for chunk in ingested.chunks
    ]
    ranked = rank_chunks(tuples, "Qual é o prazo do documento escaneado?")
    assert ranked
    assert ranked[0].page_number == 1
    assert "42 dias" in ranked[0].excerpt


def test_ocr_short_title_only_page_takes_text_path(monkeypatch):
    # The #123 proof fixture's only text is its 21-char title; it must
    # still be answered from OCR text with a page citation.
    monkeypatch.setattr(
        documents_mod, "_ocr_png_bytes", lambda png: "TRILHA PDF TESTE 2026"
    )

    ingested = ingest_pdf_bytes(_image_only_pdf_bytes(), filename="scan.pdf")

    assert ingested.ocr_pages == 1
    assert ingested.visual_pages == []
    assert any(
        "TRILHA PDF TESTE 2026" in chunk.text for chunk in ingested.chunks
    )


def test_ocr_empty_result_preserves_visual_page(monkeypatch):
    monkeypatch.setattr(documents_mod, "_ocr_png_bytes", lambda png: "")

    ingested = ingest_pdf_bytes(_image_only_pdf_bytes(), filename="scan.pdf")

    assert ingested.ocr_pages == 0
    assert ingested.text_pages == 0
    assert ingested.visual_page_numbers == [1]


def test_ocr_short_result_preserves_visual_page(monkeypatch):
    monkeypatch.setattr(documents_mod, "_ocr_png_bytes", lambda png: "abc")

    ingested = ingest_pdf_bytes(_image_only_pdf_bytes(), filename="scan.pdf")

    assert ingested.ocr_pages == 0
    assert ingested.visual_page_numbers == [1]


def test_short_native_text_page_skips_ocr_and_keeps_visual(monkeypatch):
    # A page with short native text (caption over a figure) must keep
    # the visual path: OCR runs only when there is no text layer (#123).
    def _must_not_run(png):
        raise AssertionError("OCR must not run on a native-text page")

    monkeypatch.setattr(documents_mod, "_ocr_png_bytes", _must_not_run)

    ingested = ingest_pdf_bytes(_pdf_bytes(["Codigo: ABC-123"]), filename="curto.pdf")

    assert ingested.ocr_pages == 0
    assert ingested.visual_page_numbers == [1]
    assert any("ABC-123" in chunk.text for chunk in ingested.chunks)


def test_ocr_missing_binary_returns_empty(monkeypatch):
    monkeypatch.setattr(documents_mod.shutil, "which", lambda name: None)

    assert documents_mod._ocr_png_bytes(b"\x89PNG fake") == ""


def test_rendered_visual_page_respects_dimension_cap():
    ingested = ingest_pdf_bytes(_scanned_pdf_bytes(), filename="scan.pdf")

    data_url = ingested.visual_pages[0].data_url
    png = base64.b64decode(data_url.split(",", 1)[1])
    # PNG IHDR: width/height are big-endian uint32 at bytes 16..24.
    width = int.from_bytes(png[16:20], "big")
    height = int.from_bytes(png[20:24], "big")
    assert max(width, height) <= 1024
    assert width > 0 and height > 0
