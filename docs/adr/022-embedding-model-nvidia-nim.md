# ADR 022: Embedding Model — NVIDIA NIM (nvidia/embed-qa-4)

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires PDF/web answers cite page/trecho; retrieval returns relevant chunks; document_chunks derivado is rebuildable. Embedding model needed for dense retrieval over document chunks.

Embedding model options:
1. **NVIDIA NIM embedding model** (nvidia/embed-qa-4) — same provider as LLM (ADR 002), API-based, consistent; verified available on integrate.api.nvidia.com/v1/models
2. **Sentence-transformers (all-MiniLM-L6-v2)** — local, free, 384-dim; different infra from LLM provider
3. **Skip embeddings — keyword search only** — simplest; poor retrieval quality; fails RAG citation requirement

## Decision
Use **NVIDIA NIM embedding model** `nvidia/embed-qa-4` via the same `AsyncOpenAI` client pattern (ADR 002).

- **Provider**: NVIDIA NIM (`https://integrate.api.nvidia.com/v1`)
- **Model**: `nvidia/embed-qa-4` (verified available via /models endpoint)
- **Client**: `AsyncOpenAI(api_key=..., base_url=...)` with `embeddings.create(model=..., input=...)`
- **Dimensions**: verify embedding dimensions match document_chunks storage
- **Usage**: record tokens per embedding call for credit ledger (ADR 013)

## Rationale
- **Source**: Hands-On LLMs cap. 2 (Tokens and Embeddings), cap. 8 (dense retrieval, reranking, metrics); AI Engineering cap. 6 (RAG beyond text); verified via scripts/check_nvidia_models.py (7 embedding models available on NVIDIA NIM)
- Same provider as LLM (ADR 002) — one SDK, one env config, one API key
- Verified available on the hosted endpoint

## Consequences

### Positive
- Single provider for LLM + embeddings (ADR 002 + ADR 022)
- Verified model availability via live API call
- Consistent usage accounting (credit ledger records embedding tokens)
- No additional infra (no local embedding server)

### Negative
- Another API call per document ingestion (latency, cost)
- Rate limits shared with LLM calls (NVIDIA NIM ~40 RPM)
- Model dimensions must match document_chunks vector column

## Options Considered

### Option A: NVIDIA NIM embedding (nvidia/embed-qa-4) (Chosen)
**Pros**: Same provider as LLM; verified available; one SDK; consistent usage  
**Cons**: Another API call; shared rate limits

### Option B: Sentence-transformers (all-MiniLM-L6-v2)
**Pros**: Local, free, no API limits  
**Cons**: Different infra; 384-dim vs NIM; more setup

### Option C: Skip embeddings — keyword search only
**Pros**: Simplest, no embedding infra  
**Cons**: Poor retrieval quality; fails RAG citation requirement

## Compliance
- [ ] scripts/check_nvidia_models.py verified nvidia/embed-qa-4 available
- [ ] Embedding call returns embeddings array + dimensions + usage tokens
- [ ] document_chunks stores embedding vector with matching dimensions
- [ ] Embedding tokens recorded in credit ledger (ADR 013)
- [ ] document_chunks is derivado — rebuildable if embedding model changes (ADR 012)

## Notes
- **Cut if short on time**: skip embeddings, use keyword search; keep document_chunks table structure for future embedding
- **Never cut**: page/trecho citation (ADR 017); retrievable document chunks
- **Related**: ADR 002 (LLM provider), ADR 012 (data model — chunks as derivado), ADR 013 (credit ledger), ADR 017 (documents + chunks)

## References
- Hands-On LLMs (Alammar & Grootendorst) cap. 2 (Tokens and Embeddings)
- Hands-On LLMs cap. 8 (Semantic Search and RAG)
- scripts/check_nvidia_models.py (verified model availability)
- NVIDIA NIM /models endpoint: https://integrate.api.nvidia.com/v1/models
