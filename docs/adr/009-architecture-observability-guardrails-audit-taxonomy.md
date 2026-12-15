# ADR 009: Architecture & Observability — Model Gateway, Guardrails, Audit Taxonomy

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires complete audit of flows/events, guardrails for LLM calls, observability, and a public link that works for strangers. AI Engineering cap. 10 covers guardrails, model gateway, cache, observability, feedback. DDIA caps. 3–4, 10–11 make audit reconstructable from events (append-only, correlation ID, stream processing). CLAUDE.md §6 guardrails define a minimum audit event taxonomy.

Architecture options:
1. **Per-tool ad-hoc logging** — `console.log` scattered; no taxonomy; can't reconstruct a flow
2. **Centralized gateway + fixed audit taxonomy** — all LLM/tool calls through a thin gateway; fixed event types with `correlation_id`; append-only audit table
3. **External observability platform** — Datadog/Honeycomb integration; powerful but overkill and costly for this challenge

## Decision
Use **centralized gateway + fixed audit taxonomy** (option 2):

- **Model gateway**: thin wrapper around all LLM calls; enforces timeout, retry, usage logging; single point for model swap (ADR 002 emergency fallback)
- **Audit event taxonomy** (CLAUDE.md §6.6 minimum): `conversation_created`, `message_sent`, `message_completed`, `tool_call_started`, `tool_call_succeeded`, `tool_call_failed`, `document_ingested`, `image_analyzed`, `compaction_started`, `compaction_completed`, `credit_reserved`, `credit_settled`, `credit_cap_reached`, `share_created`, `share_viewed`, `share_revoked`, `auth_login`, `deploy_health_checked`
- **Correlation ID**: every event carries `correlation_id` so an entire flow (message → tool → compaction → credit → share) can be reconstructed from events alone
- **Event fields**: timestamp, user_id, conversation_id, correlation_id, model/tool, tokens_in/out/credits, latency_ms, status, error_code; PII masked; secrets never logged

## Rationale
- **Source**: AI Engineering cap. 10 (guardrails, model gateway, cache, observability, feedback); DDIA caps. 3–4, 10–11 (events append-only, stream processing); CLAUDE.md §6 (Guardrails — Auditoria taxonomia mínima)
- Cap. 10: guardrails and observability are production requirements, not optional
- DDIA: append-only events with correlation ID enable full flow reconstruction (audit reconstruction requirement)

## Consequences

### Positive
- Entire flow reconstructable from audit events alone (evaluator requirement)
- Single gateway enforces consistent timeouts/retries/usage logging
- No scattered `console.log` — structured, queryable audit table

### Negative
- Gateway adds one hop to every LLM call (negligible latency)
- Audit table grows with usage (append-only by design)

## Options Considered

### Option A: Per-tool ad-hoc logging
**Pros**: Simplest to start  
**Cons**: No taxonomy; can't reconstruct a flow; violates audit requirement

### Option B: External observability platform
**Pros**: Powerful dashboards, alerting  
**Cons**: Overkill for this challenge; cost; setup time

### Option C: Centralized gateway + fixed audit taxonomy (Chosen)
**Pros**: Meets audit requirement; consistent guardrails; simple implementation  
**Cons**: One extra hop per LLM call

## Compliance
- [ ] Audit table with all CLAUDE.md §6.6 event types
- [ ] Every event carries `correlation_id`
- [ ] PII masked; no secrets in audit
- [ ] Audit can reconstruct: who, which conversation, which model/tool, cost, what failed, result
- [ ] `deploy_health_checked` event on startup

## Notes
- **Cut if short on time**: reduce event field set to minimum; keep taxonomy + correlation_id
- **Never cut**: audit taxonomy, correlation_id, reconstructability
- **Related**: ADR 002 (gateway wraps LLM calls), ADR 005 (compaction events), ADR 008 (credit events)

## References
- AI Engineering (Chip Huyen) cap. 10 (AI Engineering Architecture — Guardrails, Observability)
- DDIA (Kleppmann) caps. 3–4, 10–11 (Events, Stream Processing)
- CLAUDE.md §6.6 (Guardrails — Taxonomia mínima de eventos)
- templates-agentes-desafio-tess.md (Especificação de evento de auditoria)
