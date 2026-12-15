# ADR 021: PDF Library — pymupdf (fitz)

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires PDFs in chat; answer cites page/trecho; invalid PDF generates legible error; PDF preprocessing for NIM VLM (page images + text). pypdf alone cannot render pages to images or handle scanned/image-only PDFs, which breaks ADR 002 (VLM page image input) and ADR 017 (page/trecho citation for scanned PDFs).

PDF library options:
1. **pypdf** — pure Python, text extraction per page; no image rendering; no OCR; fails scanned PDFs
2. **pymupdf (fitz)** — text extraction per page + render pages to images + VLM image input; handles scanned PDFs as images; C extension dependency
3. **pypdf + pypdfium2** — pypdf for text, pypdfium2 for images; two libraries; more complex

## Decision
Use **pymupdf (fitz)** for PDF text extraction per page and page image rendering.

- **Text extraction**: per page, with page number and offset → supports page/trecho citation
- **Image rendering**: render pages to PNG/JPEG → VLM image input for scanned/visual PDFs (ADR 002)
- **One library**: handles both text and images; simpler than pypdf + pypdfium2
- **Invalid PDF**: fails legibly with typed error + `document_ingested` audit event (status=failure)
- **Large PDF**: page limit + per-page processing; doesn't dump entire document into context (ADR 011)

## Rationale
- **Source**: Hands-On LLMs caps. 2, 8, 9 (tokens, retrieval, multimodal — image is direct input); AI Engineering cap. 6 (RAG beyond text); CLAUDE.md §3 (PDFs row: resposta cita página/trecho; PDF inválido gera erro legível); ADR 002 (NIM VLM accepts page images + accompanying text); ADR 017 (page/trecho citation)
- pymupdf is the only single library that does both text extraction per page AND image rendering
- C extension is fine — deployment is single Docker container (ADR 018)

## Consequences

### Positive
- PDF answers cite page/trecho — verifiable by evaluator
- Scanned/image-only PDFs rendered to images for VLM
- One library for both text and images
- Invalid PDFs fail with clear error + audit event

### Negative
- C extension dependency (larger Docker image)
- No OCR for scanned PDFs (images go to VLM directly, which handles vision)

## Options Considered

### Option A: pypdf
**Pros**: Pure Python, simplest  
**Cons**: No image rendering; fails scanned PDFs; cannot supply page images to VLM

### Option B: pymupdf (fitz) (Chosen)
**Pros**: Text per page + image rendering; one library; VLM image input  
**Cons**: C extension; no OCR (VLM handles vision directly)

### Option C: pypdf + pypdfium2
**Pros**: Separation of concerns  
**Cons**: Two libraries; more complex; pypdfium2 text extraction weaker

## Compliance
- [ ] PDF text extracted per page with page numbers
- [ ] Pages rendered to images for VLM input (scanned/visual PDFs)
- [ ] Answers cite page/trecho or admit source limitation
- [ ] Invalid PDF → typed error + `document_ingested` audit event (status=failure)
- [ ] Large PDF: page limit + per-page processing

## Notes
- **Cut if short on time**: reduce page limit for PDF processing; keep text extraction + citation
- **Never cut**: page/trecho citation, invalid PDF error handling, image rendering for VLM
- **Related**: ADR 002 (VLM model), ADR 011 (RAG retrieval), ADR 017 (documents + chunks)

## References
- Hands-On LLMs (Alammar & Grootendorst) cap. 2 (Tokens and Embeddings)
- Hands-On LLMs cap. 8 (Semantic Search and RAG)
- Hands-On LLMs cap. 9 (Multimodal LLMs — image input)
- CLAUDE.md §3 (PDFs row)
- ADR 002 (NVIDIA NIM VLM page image input)
