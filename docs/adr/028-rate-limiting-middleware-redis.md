# ADR 028: Rate Limiting — Middleware + Redis

## Status
Accepted (2026-12-15)

## Context
Tess challenge requires abuse prevention beyond credit cap — public link doesn't get flooded; scraping tools don't overwhelm external sources; chat remains available under load. finAgent exploration confirmed **no rate limiting exists** — only auth_context and correlation middleware; Celery settings provide loose bulkheading.

Rate limiting options:
1. **Middleware-based rate limiting** (SlowAPI / fastapi-limiter + Redis) — per-IP or per-user request limits; sliding windows; distributed across instances; protects against abuse; requires Redis
2. **Simple in-memory rate limiter** (token bucket per IP, in-process) — no external dependency; simple; not distributed; resets on restart
3. **No rate limiting** (rely on credit cap only) — simplest; no extra infra; credit cap is per-user authenticated; anonymous/unauthenticated endpoints could be abused

## Decision
Use **middleware-based rate limiting with Redis** (SlowAPI or fastapi-limiter pattern):

- **Backend rate limits**: per-IP sliding window on `/chat` endpoints (e.g., 30 requests/minute per IP)
- **Authenticated rate limits**: per-user on tool-calling endpoints (e.g., 60 tool calls/minute per user)
- **Redis-backed**: distributed across instances; shared state; matches finAgent's existing Redis usage (Celery + SSE, ADR 019)
- **Soft degradation**: if Redis is down, rate limiting fails open (chat still works) but logs a warning — chat availability takes priority over rate limiting
- **Rate limit response**: 429 with Retry-After header and user-visible message; event audited as `rate_limit_exceeded`

## Rationale
- **Source**: Release It! (bulkheads, circuit breakers, timeouts, stability patterns); CLAUDE.md §6 (Guardrails — tools have timeout, scraping doesn't block chat); AI Engineering cap. 10 (architecture, guardrails, observability); finAgent already uses Redis for Celery + SSE (no new infra dependency beyond existing)
- Redis-backed = distributed rate limiting; works if we scale beyond one instance
- Fails open on Redis failure — chat availability prioritized over rate limiting (matches "scraping doesn't block chat" principle)
- Protects against anonymous abuse (credit cap only covers authenticated users)

## Consequences

### Positive
- Distributed rate limiting across instances
- Per-IP and per-user limits protect both anonymous and authenticated paths
- Redis already in stack (ADR 019 — Celery + SSE); no new infra
- 429 + Retry-After gives honest user feedback + retry affordance
- `rate_limit_exceeded` audit event for traceability

### Negative
- Redis dependency (already in stack, but another failure point)
- Config tuning needed (window size, request limits)
- Fails open on Redis outage — potential abuse window during outage

## Options Considered

### Option A: Middleware + Redis (Chosen)
**Pros**: Distributed; per-IP + per-user; matches existing Redis stack; honest 429 responses  
**Cons**: Redis dependency; config tuning; fails open on outage

### Option B: In-memory token bucket
**Pros**: No external dependency; simplest  
**Cons**: Not distributed; resets on restart; per-instance only

### Option C: No rate limiting
**Pros**: Zero infra; simplest  
**Cons**: Anonymous abuse possible; no protection beyond credit cap; violates stability principles

## Compliance
- [ ] Rate limit middleware on chat endpoints (per-IP sliding window)
- [ ] Per-user rate limits on tool-calling endpoints
- [ ] Redis-backed (shared state, distributed)
- [ ] 429 + Retry-After header on limit exceeded
- [ ] `rate_limit_exceeded` audit event (ADR 014 taxonomy)
- [ ] Fails open if Redis down (chat still works; warning logged)
- [ ] Rate limits configurable via env vars

## Notes
- **Cut if short on time**: reduce to per-IP limits only; keep per-user tool limits
- **Never cut**: rate limiting on public endpoints; 429 response with Retry-After; audit event
- **Related**: ADR 006 (tool contract timeout), ADR 008 (credit cap), ADR 014 (audit), ADR 019 (Redis)

## References
- Release It! (Nygard) — bulkheads, circuit breakers, timeouts, stability
- CLAUDE.md §6 (Guardrails — Tools e scraping)
- AI Engineering (Chip Huyen) cap. 10 (AI Engineering Architecture — Guardrails, Observability)
- finAgent `app/core/config.py` (`REDIS_URL`); Redis used for Celery + SSE
