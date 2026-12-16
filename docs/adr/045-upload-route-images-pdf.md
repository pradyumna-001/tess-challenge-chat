# ADR 045: Authenticated Upload Route for Images and PDFs

## Status
Accepted (2026-12-16)

## Context
Issue #84 found a live 405 because the frontend posts `POST /api/upload`, while the FastAPI app exposed no `/api/upload` route. Upload failures appeared as raw status codes and could not reach vision/PDF flows.

## Decision
Add a small authenticated `POST /api/upload` FastAPI route with:
- a 10 MB server-side limit;
- allowlist for PNG, JPEG, WEBP, GIF, and PDF;
- explicit 400/413/415 JSON errors;
- a base64 data URL in the response for the existing frontend attachment flow;
- a `document_uploaded` audit event with size and content type.

The frontend keeps the local preview and no longer fakes a successful upload on 404.

## Decision Memo
- Decisão: implementar o endpoint mínimo já contratado pelo frontend, sem adicionar armazenamento ou OCR nesta fatia.
- Fonte consultada: `Hands-On Large Language Models`, caps. 2 e 9 (uploads, imagens e documentos); issue #84; FastAPI multipart via `python-multipart`.
- Trade-off: o upload é validado e auditado, mas o payload ainda não é associado a uma conversa nem persistido no modelo `Document`.
- Modo de falha evitado: 405, falso sucesso em 404 e respostas genéricas para arquivo vazio, grande ou tipo não suportado.
- Teste/eval que prova: testes unitários do endpoint cobrem PNG, PDF, tipo inválido, arquivo vazio e limite de 10 MB; o teste frontend cobre o contrato `POST` e ausência de falso sucesso.
- Evento de auditoria registrado: `document_uploaded`, com sucesso/falha, tamanho, tipo e correlation ID.
- Impacto em custo/latência: nenhum custo de LLM nesta etapa; leitura em memória limitada a 10 MB.
- Corte se faltar tempo: não implementar OCR, chunks, embedding ou visão/PDF completo nesta issue; isso exige outra fatia vertical.

## Consequences
- The live 405 is replaced by an implemented route and legible errors.
- The existing frontend can attach and preview files, but vision/PDF message analysis remains a separate requirement and must not be claimed complete by this endpoint alone.

## References
- Issue #84: https://github.com/pradyumna-001/tess-challenge-chat/issues/84
- ADR 017: Document RAG model
- ADR 021: PDF library PyMuPDF
