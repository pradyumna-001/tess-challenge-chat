# ADR 012: Data Model Core — Relational Source of Truth + Append-Only Events + Rebuildable Derivados

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires database persistence for users, conversations, messages, settings, tools, and states; complete audit of flows/events; auto-compaction without interrupting chat; credit/token cap with real accounting. The data model problem is not "which tables to create" but: what is source of truth, what is derived, which invariants never break, which access patterns must be fast, how events/audit reconstruct state, how the credit ledger avoids double charge, and how schema evolves without breaking old conversations.

## Decision
Relational core as source of truth for users, conversations, messages, tool_calls, credit_accounts, credit_ledger_entries, shares, audit_events, documents, settings, tool_definitions. JSONB for variable payloads (tool arguments, audit details, compaction snapshots, message attachments) — never to hide central relationships. credit_ledger_entries and audit_events are append-only (corrections = new entries, never edit past). Derived (document_chunks, compaction_snapshots, metrics, caches) are rebuildable from source of truth.

## Rationale
- **Source**: DDIA cap. 2 (Data Models — relational vs document vs graph; when to normalize vs embed), cap. 3 (Storage and Retrieval — indexes, OLTP vs OLAP, access patterns), cap. 4 (Encoding and Evolution — forward/backward compatibility, schema versioning), cap. 7 (Transactions — atomicity, isolation, invariants)
- Relational core gives transactional proof for conversations, shares, ledger, audit (DDIA cap. 7)
- JSONB for versioned payloads: tool_calls.arguments, audit_events.details, compaction snapshots, message parts (DDIA cap. 4)
- Append-only history makes audit reconstructable (DDIA caps. 3–4, 10–11)
- Derivados reconstruíveis: se chunks ou snapshots ficarem ruins, regeneram do source of truth

## Consequences

### Positive
- Transactional proof: state + audit in same atomic operation
- Append-only audit/ledger = complete flow reconstruction from events
- Derivados can be deleted and regenerated without data loss
- JSONB flexibility for evolving tool schemas and audit payloads

### Negative
- More tables than a pure document store
- JSONB queries need indexing strategy (GIN on payload fields)
- Derived tables need rebuild jobs if source changes

## Options Considered

### Option A: Pure document store (JSONB everything)
**Pros**: Schema flexibility, fewer tables  
**Cons**: No transactional proof for ledger/audit; harder to enforce invariants; violates DDIA relational guidance for core relationships

### Option B: Relational core + append-only events + rebuildable derivados (Chosen)
**Pros**: Meets all mandatory requirements; audit/ledger provable; derivados safe to rebuild  
**Cons**: More tables; index discipline required

## Compliance
- [ ] users, conversations, messages, tool_calls, credit_accounts, credit_ledger_entries, shares, audit_events, documents, settings, tool_definitions as relational tables
- [ ] JSONB for variable payloads (tool arguments, audit details, snapshots, attachments)
- [ ] credit_ledger_entries and audit_events append-only (no UPDATE, only INSERT)
- [ ] document_chunks and compaction_snapshots marked as derived/rebuildable
- [ ] Idempotency keys on tool_calls and credit ledger entries

## Notes
- **Source of truth vs derived rule**: derivado pode ser apagado e reconstruído; fonte de verdade não depende de derivado para existir
- **Related**: ADR 004 (agent checkpointer maps to conversations), ADR 013 (credit ledger), ADR 014 (audit taxonomy), ADR 015 (sharing), ADR 016 (compaction snapshots), ADR 017 (documents + chunks)

## References
- DDIA (Kleppmann) cap. 2 (Data Models and Query Languages)
- DDIA (Kleppmann) cap. 3 (Storage and Retrieval)
- DDIA (Kleppmann) cap. 4 (Encoding and Evolution)
- DDIA (Kleppmann) cap. 7 (Transactions)
- CLAUDE.md §3 (map requisito → fontes → prova: persistência row)
