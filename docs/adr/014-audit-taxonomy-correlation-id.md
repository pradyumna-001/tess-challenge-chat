# ADR 014: Audit Taxonomy & Correlation ID

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires complete audit of flows/events. Events alone must reconstruct messages, tools, costs, compaction, and sharing. CLAUDE.md §6.6 defines a minimum audit event taxonomy. Every event carries correlation_id so an entire flow (message → model → tool → credit → result) can be reconstructed from events alone.

## Decision
Fixed event taxonomy from CLAUDE.md §6.6: conversation_created, message_sent, message_completed, tool_call_started, tool_call_succeeded, tool_call_failed, document_ingested, image_analyzed, compaction_started, compaction_completed, credit_reserved, credit_settled, credit_cap_reached, share_created, share_viewed, share_revoked, auth_login, deploy_health_checked. Every event carries: timestamp, user_id, conversation_id, correlation_id, model/tool (when applicable), tokens_in/out/credits (when applicable), latency_ms, status (success/failure/blocked/degraded), error_code (when applicable), created_at. PII masked; secrets never logged. Append-only audit table.

## Rationale
- **Source**: CLAUDE.md §6.6 (Guardrails — taxonomia mínima de eventos); DDIA caps. 3–4, 10–11 (events append-only, stream processing, state reconstruction); AI Engineering cap. 10 (observability, guardrails)
- Cap. 10: guardrails and observability are production requirements
- DDIA: append-only events with correlation_id enable full flow reconstruction (audit reconstruction requirement)

## Consequences

### Positive
- Entire flow reconstructable from audit events alone (evaluator requirement)
- Single audit table enforces consistent event structure
- No scattered console.log — structured, queryable audit table
- Correlation ID links message → model → tool → credit → result

### Negative
- Audit table grows with usage (append-only by design — intended)
- Every code path must emit audit events (discipline required)

## Options Considered

### Option A: Per-tool ad-hoc logging (console.log scattered)
**Pros**: Simplest to start  
**Cons**: No taxonomy; can't reconstruct a flow; violates audit requirement

### Option B: External observability platform (Datadog/Honeycomb)
**Pros**: Powerful dashboards, alerting  
**Cons**: Overkill for this challenge; cost; setup time

### Option C: Centralized audit table + fixed taxonomy + correlation_id (Chosen)
**Pros**: Meets audit requirement; consistent guardrails; simple implementation  
**Cons**: One extra table write per event

## Compliance
- [ ] audit_events table with all CLAUDE.md §6.6 event types
- [ ] Every event carries correlation_id
- [ ] PII masked; no secrets in audit
- [ ] Audit can reconstruct: who, which conversation, which model/tool, cost, what failed, result
- [ ] deploy_health_checked event on startup
- [ ] Event fields: timestamp, user_id, conversation_id, correlation_id, model/tool, tokens_in/out/credits, latency_ms, status, error_code, created_at

## Notes
- **Cut if short on time**: reduce event field set to minimum; keep taxonomy + correlation_id
- **Never cut**: audit taxonomy, correlation_id, reconstructability
- **Related**: ADR 002 (gateway wraps LLM calls), ADR 005 (compaction events), ADR 008 (credit events), ADR 006 (tool call events)

## References
- CLAUDE.md §6.6 (Guardrails — Taxonomia mínima de eventos)
- DDIA (Kleppmann) caps. 3–4, 10–11 (Events, Stream Processing)
- AI Engineering (Chip Huyen) cap. 10 (AI Engineering Architecture — Guardrails, Observability)
- templates-agentes-desafio-tess.md (Especificação de evento de auditoria)
