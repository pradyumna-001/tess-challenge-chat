# ADR 011: RAG & Document Retrieval — Chunking, Embedding, Citation, Page Provenance

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires PDFs in chat and web scraping as sources. PDF answers must cite page/trecho; web answers must cite source. Large PDFs can't fit in context; images go directly as VLM input (not through text RAG). Invalid PDFs fail legibly.

RAG options:
1. **Dump entire document into context** — simple but blows context window; expensive; no page citation
2. **RAG with chunking, embedding, reranking, page provenance** — extract text per page, chunk with page metadata, embed, retrieve, rerank, cite page/trecho
3. **No RAG — model answers from training only** — no citations; violates PDF/web source requirement

## Decision
Use **RAG with chunking, embedding, reranking, and page provenance**:

- **PDF**: extract text per page (`pypdf`/`pymupdf`), render pages to images for scanned/visual PDFs (`pypdfium2`), chunk with page metadata, embed, retrieve with reranking
- **Citation**: answers cite page/trecho (e.g., "p. 3, §2.1") or admit when source doesn't contain the answer
- **Images**: direct VLM input via `image_url` (base64), not through text RAG (ADR 002 — VLM supports image input)
- **Invalid PDF**: fails legibly with typed error and audit event
- **Web**: scrape → extract text → chunk with URL metadata → cite source URL

## Rationale
- **Source**: AI Engineering cap. 6 (RAG beyond text — retrieval, citation); Hands-On LLMs cap. 2 (tokens/embeddings), cap. 8 (dense retrieval, reranking, metrics), cap. 9 (multimodal — image is direct input)
- Cap. 6: RAG answers must be citable; retrieval quality matters
- Hands-On LLMs cap. 9: images are multimodal input, not text to be embedded
- PDF provenance (page/trecho) is mandatory per CLAUDE.md §3

## Consequences

### Positive
- PDF answers cite page/trecho — verifiable by evaluator
- Context window not blown by large documents
- Images handled natively by VLM (better visual understanding than OCR-only)
- Invalid PDFs fail with clear error, not silent garbage

### Negative
- Embedding + retrieval pipeline adds components to maintain
- Chunking strategy requires tuning (chunk size, overlap)

## Options Considered

### Option A: Dump entire document into context
**Pros**: Simplest  
**Cons**: Context window blown; no page citation; expensive per call

### Option B: No RAG
**Pros**: No retrieval pipeline  
**Cons**: No citations; violates mandatory PDF/web source requirement

### Option C: RAG with chunking + page provenance (Chosen)
**Pros**: Citations, context window management, native image handling  
**Cons**: Pipeline complexity

## Compliance
- [ ] PDF text extracted per page with page numbers
- [ ] Answers cite page/trecho or admit source limitation
- [ ] Images sent as `image_url` to VLM, not OCR'd into text
- [ ] Invalid PDF → typed error + `document_ingested` audit event with status=failure
- [ ] Web answers cite source URL

## Notes
- **Cut if short on time**: simple keyword-based retrieval instead of embeddings; keep page citation
- **Never cut**: page/trecho citation, invalid PDF error handling, image as VLM input
- **Related**: ADR 002 (VLM model supports images), ADR 006 (tool contract — citation)

## References
- AI Engineering (Chip Huyen) cap. 6 (RAG and Agents — retrieval, citation)
- Hands-On LLMs (Alammar & Grootendorst) cap. 2 (Tokens and Embeddings)
- Hands-On LLMs cap. 8 (Semantic Search and RAG — dense retrieval, reranking)
- Hands-On LLMs cap. 9 (Multimodal LLMs — image input)
- CLAUDE.md §3 (Map requisito → fontes → prova — PDFs row)
