# ADR 015: Sharing Model — Read-Only Revocable Links

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires sharing a conversation so another person can view it. Link is read-only, revocable, audited. Create/view/revoke are auditable events. Revocation must deny access immediately in tests.

## Decision
shares table with token hash, conversation_id, expiration, revoked flag, owner user_id. Visitor can only read — never create message, tool_call, or credit entry. Revocation is immediate and audited (share_created/share_viewed/share_revoked). Share link is read-only by default. No editable links.

## Rationale
- **Source**: CLAUDE.md §6 (Guardrails — Compartilhamento: link somente-leitura, revogável, auditado; criar/visualizar/revogar são eventos auditáveis); Building Secure and Reliable Systems (authorization, revocation, secure access model); DDIA caps. 2, 7, 9 (data models, transactions, consistency)
- Share link readonly by default prevents unauthorized writes
- Token hash (not plaintext token) stored for security
- Expiration optional but welcome for demo safety

## Consequences

### Positive
- Visitor cannot modify conversation or spend credits
- Revocation denies access immediately (testable)
- All share actions audited (share_created/share_viewed/share_revoked)
- Owner controls sharing; visitor is ephemeral

### Negative
- Visitor has no identity (no personalization on shared view)
- Share token must be unguessable (use cryptographically random tokens)

## Options Considered

### Option A: Editable share links
**Pros**: Visitor can collaborate  
**Cons**: Violates read-only requirement; security risk

### Option B: No expiration, no revocation
**Pros**: Simplest  
**Cons**: Violates revocable requirement; link persists forever

### Option C: Read-only, revocable, expiring links with audit (Chosen)
**Pros**: Meets all sharing requirements; audited; secure  
**Cons**: Visitor is ephemeral; token management needed

## Compliance
- [ ] shares table: token_hash, conversation_id, owner_user_id, expires_at, revoked, created_at
- [ ] Visitor can only GET conversation messages — no POST/PUT/DELETE
- [ ] Revocation immediate: share_revoked event + revoked flag checked on every view
- [ ] share_created, share_viewed, share_revoked audit events
- [ ] Token stored as hash; raw token only shown once at creation

## Notes
- **Cut if short on time**: remove expiration (keep revocation); keep read-only + audited
- **Never cut**: read-only, revocable, audited
- **Related**: ADR 014 (audit events), ADR 003 (auth — owner identity), ADR 001 (frontend share page)

## References
- CLAUDE.md §6 (Guardrails — Compartilhamento)
- Building Secure and Reliable Systems (Google) — authorization, revocation
- DDIA (Kleppmann) caps. 2, 7, 9
