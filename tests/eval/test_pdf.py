"""Eval test for PDF in chat (issue #10).

Proves the deterministic citation contract: a question about content on
page 3 retrieves the page-3 chunk, the model context carries that page
label, and the citation footer names page + trecho. Invalid PDFs fail with
a legible typed error.
"""

import fitz
import pytest

from app.api.routes.chat import _document_citation_footer, _document_context_message
from app.services.documents import PdfValidationError, ingest_pdf_bytes, rank_chunks


def _pdf_bytes() -> bytes:
    doc = fitz.open()
    for text in [
        "Pagina um sobre introducao geral do documento.",
        "Pagina dois sobre prazos secundarios e anexos.",
        "Pagina tres: o codigo de verificacao e TRILHA-310 e o prazo final e 42 dias.",
    ]:
        page = doc.new_page()
        page.insert_text((72, 72), text)
    payload = doc.tobytes()
    doc.close()
    return payload


def test_pdf_answer_context_cites_page_three_trecho():
    ingested = ingest_pdf_bytes(_pdf_bytes(), filename="contrato.pdf")
    ranked = rank_chunks(
        [
            (ingested.filename, chunk.page_number, chunk.text)
            for chunk in ingested.chunks
        ],
        "Qual é o código de verificação?",
    )

    context = _document_context_message(ranked, [])
    footer = _document_citation_footer(ranked, [])

    assert ranked[0].page_number == 3
    assert context is not None
    assert "[contrato.pdf, p. 3]" in context["content"]
    assert "TRILHA-310" in context["content"]
    assert "contrato.pdf, p. 3" in footer
    assert "TRILHA-310" in footer


def test_invalid_pdf_raises_legible_error():
    with pytest.raises(PdfValidationError) as exc:
        ingest_pdf_bytes(b"%PDF-1.4 garbage", filename="quebrado.pdf")

    assert "PDF" in str(exc.value)
