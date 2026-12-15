# ADR 017: Document & RAG Model — Source + Derived Chunks

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires PDFs in chat and web scraping as sources. PDF answers must cite page/trecho; web answers must cite source. Large PDFs can't fit in context; images go directly as VLM input (not through text RAG). Invalid PDFs fail legibly. Documents table is source of truth; document_chunks is derived and rebuildable.

## Decision
documents table (source of truth: file, type, hash, owner, ingestion status, conversation_id). document_chunks table (derived, rebuildable): text, page_number, offset, document_id, embedding reference. Chunks support RAG citation (page/trecho). Images sent as image_url to VLM directly (ADR 002 — VLM supports image input), not through text RAG. Invalid PDF → typed error + document_ingested audit event with status=failure. Web answers cite source URL.

## Rationale
- **Source**: AI Engineering cap. 6 (RAG beyond text — retrieval, citation); Hands-On LLMs cap. 2 (Tokens and Embeddings), cap. 8 (Semantic Search and RAG — dense retrieval, reranking, metrics), cap. 9 (Multimodal LLMs — image is direct input); DDIA cap. 3 (Storage and Retrieval); CLAUDE.md §3 (PDFs row: resposta cita página/trecho; PDF inválido gera erro legível)
- Hands-On LLMs cap. 9: images are multimodal input, not text to be embedded
- PDF provenance (page/trecho) is mandatory per CLAUDE.md

## Consequences

### Positive
- PDF answers cite page/trecho — verifiable by evaluator
- Context window not blown by large documents
- Images handled natively by VLM (better visual understanding than OCR-only)
- Invalid PDFs fail with clear error, not silent garbage
- Chunks are derivados — can be regenerated if embedding model changes

### Negative
- Embedding + retrieval pipeline adds components to maintain
- Chunking strategy requires tuning (chunk size, overlap)

## Options Considered

### Option A: Dump entire document into context
**Pros**: Simplest  
**Cons**: Context window blown; no page citation; expensive per call

### Option B: No RAG — model answers from training only
**Pros**: No retrieval pipeline  
**Cons**: No citations; violates mandatory PDF/web source requirement

### Option C: RAG with chunking + page provenance (Chosen)
**Pros**: Citations, context window management, native image handling  
**Cons**: Pipeline complexity

## Compliance
- [ ] documents table: file_name, file_type, file_hash, owner_user_id, conversation_id, ingestion_status, created_at
- [ ] document_chunks table: document_id, page_number, offset, text, embedding_id (derived)
- [ ] Answers cite page/trecho or admit source limitation
- [ ] Images sent as image_url to VLM, not OCR'd into text
- [ ] Invalid PDF → typed error + document_ingested audit event (status=failure)
- [ ] Web answers cite source URL

## Notes
- **Cut if short on time**: simple keyword-based retrieval instead of embeddings; keep page citation
- **Never cut**: page/trecho citation, invalid PDF error handling, image as VLM input
- **Related**: ADR 002 (VLM model supports images), ADR 006 (tool contract — citation), ADR 012 (documents as source of truth, chunks as derived)

## References
- AI Engineering (Chip Huyen) cap. 6 (RAG and Agents — retrieval, citation)
- Hands-On LLMs (Alammar & Grootendorst) cap. 2 (Tokens and Embeddings)
- Hands-On LLMs cap. 8 (Semantic Search and RAG)
- Hands-On LLMs cap. 9 (Multimodal LLMs — image input)
- CLAUDE.md §3 (map requisito → fontes → prova: PDFs row)
