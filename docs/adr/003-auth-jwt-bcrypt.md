# ADR 003: Auth — JWT (HS256) + bcrypt

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires: users persisted in DB, share links that are read-only/revocable/audited, minimal honest auth, no PII/secrets in logs. finAgent already implements JWT (HS256) with `python-jose`, bcrypt password hashing, 30-minute expiry, and `get_current_manager` dependency.

Auth options:
1. **JWT (HS256) + bcrypt** — stateless, short-lived access token, re-login on expiry; matches finAgent `app/core/security.py` and `app/api/deps.py`
2. **No auth for chat creation, auth only for share revocation** — simpler but weaker ownership model (no per-user credit ledger ownership)

## Decision
Use **JWT (HS256) access tokens + bcrypt password hashing**, matching finAgent's pattern. Minimal, stateless auth; no OAuth/social login in v1.

- `app/core/security.py`: `create_access_token` (30 min expiry), `decode_access_token`, `hash_password`/`verify_password` (bcrypt)
- `app/api/routes/auth.py`: `POST /api/auth/login` returns `access_token` + user; `GET /api/auth/me`
- `app/api/deps.py`: `get_current_manager` — validates JWT, loads user from DB, 401 on failure
- Frontend: memory-only token storage, `Authorization: Bearer <token>` header, 401 handler clears state

## Rationale
- **Source**: CLAUDE.md "Hoje à noite — 3 decisões" — auth = mínimo e honesto, compartilhamento revogável desde o desenho; Building Secure and Reliable Systems (sharing, authorization, revocation); DDIA caps. 2, 7, 9; finAgent `app/core/security.py` and `app/api/deps.py`
- Stateless JWT needs no Redis session store — simpler deploy, works with any task queue
- Short expiry (30 min) limits token theft exposure
- Natural evolution path to OAuth/OIDC (OAuth returns JWTs)

## Consequences

### Positive
- Minimal and stateless — fits the challenge's "auth mínimo e honesto" requirement
- ~2 days to implement vs ~3 days for server-side sessions
- Works with Celery workers (pass user_id in task payload)
- No session store to manage

### Negative
- No revocation until expiry (acceptable for the evaluation window)
- Bearer token in memory — XSS-safe but manual refresh needed
- Migration to hybrid (JWT + refresh cookie) required before production

## Options Considered

### Option A: JWT (HS256) + bcrypt (Chosen)
**Pros**: Stateless, minimal, matches finAgent, OAuth-ready, short expiry limits exposure  
**Cons**: No revocation until expiry; migration to hybrid needed before production

### Option B: No auth for chat creation, auth only for share revocation
**Pros**: Simplest, unblocks Day 1  
**Cons**: No real ownership model — cannot tie credit ledger to users; weaker security; not production-ready

## Compliance
- [ ] Backend: `app/core/security.py` with `create_access_token`/`decode_access_token`/`hash_password`
- [ ] Backend: `app/api/routes/auth.py` with `POST /api/auth/login`, `GET /api/auth/me`
- [ ] Backend: `app/api/deps.py` with `get_current_manager` dependency (401 on failure)
- [ ] Frontend: memory-only token storage; `Authorization: Bearer <token>`; 401 clears state, redirects to `/login`; API calls use `/api/...` prefix
- [ ] No secrets, tokens, or PII in logs, README, vídeo, or audit events

## Notes
- **Cut if short on time**: JWT + bcrypt matching finAgent; no OAuth/social login (already the plan)
- **Migration path**: Phase 2 — JWT only (30 min, re-login); Phase 3/4 — Hybrid (15 min JWT + refresh token in httpOnly cookie); Phase 5+ — OAuth/OIDC
- **Related**: ADR 001 (stack), ADR 002 (LLM provider)

## References
- finAgent `app/core/security.py` (JWT HS256, python-jose, bcrypt, 30 min expiry)
- finAgent `app/api/deps.py` (`get_current_manager`, 401 on failure)
- Building Secure and Reliable Systems (Google) — sharing, authorization, revocation
- DDIA (Kleppmann) caps. 2, 7, 9
