# ADR 033: M2-05 Deploy Scope — Backend-Only API to Railway Hobby

## Status
Accepted (2026-12-15)

## Context
M2-05 (Initial Deploy) requires a public link accessible by a stranger (anonymous window). The frontend (React TypeScript SPA) is planned in M2-06/M2-07 but not yet implemented. The backend (FastAPI + LangGraph) is complete through M2-04 (streaming chat, auth, DB schema). The single Docker container (ADR 018) can serve either backend-only or backend + static React assets.

The question for M2-05: deploy backend-only API now and add frontend static assets later, or wait for the frontend before any public deploy?

## Decision
Deploy **backend-only API to Railway Hobby for M2-05**; add frontend static assets to the same container in M2-06/07.

- **M2-05 public link**: backend API only (`/api/auth`, `/api/chat`, `/api/health`); no chat UI yet
- **M2-06/07**: React TypeScript frontend built to static assets, served by FastAPI in the same container (single container per ADR 018)
- **No CORS between services** — same container serves both once frontend is added

## Rationale
- **Source**: CLAUDE.md §8 (Milestones and cuts — Tue 09h nucleus standing: "Link público inicial no ar"); ADR 018 (single Docker container, public URL); finAgent deploy pattern (Dockerfile, docker-compose, /health)
- M2-05 deadline is Tue 09h; delivering a public link now proves the deploy path works without waiting on frontend work
- Backend-only link still satisfies "link público funciona para um estranho" (CLAUDE.md §5 avaliação #1) — anonymous window can hit `/auth`, `/chat`, `/health`
- Two-phase deploy avoids blocking M2-05 on frontend scaffolding (M2-06/M2-07 are independent enough to sequence after)

## Consequences

### Positive
- Public link live before M2-06/07; deploy path proven early
- Railway Hobby public URL works in anonymous window for API smoke test
- Single container; no CORS complexity between services
- Frontend can be added later without changing the deploy target

### Negative
- Stranger test at M2-05 is API-only (no chat UI); full chat stranger test waits for M2-06/07
- Two deploy milestones (M2-05 API, M2-06/07 full app) instead of one
- README public link initially points to API, not chat UI

## Options Considered

### Option A: Deploy backend-only now, frontend later (Chosen)
**Pros**: Public link early; deploy path proven; doesn't block M2-05 on frontend  
**Cons**: Stranger test at M2-05 is API-only; chat UI arrives later

### Option B: Wait for frontend before any deploy
**Pros**: Single public link shows full chat UI from the start  
**Cons**: M2-05 slips past Tue 09h; deploy path unproven until frontend done; higher risk if frontend has issues

### Option C: Deploy frontend on separate host (Vercel/Netlify)
**Pros**: Frontend and backend independent  
**Cons**: CORS between services; two deploy targets; violates ADR 018 single-container principle

## Compliance
- [ ] Railway Hobby public URL reachable in anonymous window
- [ ] `/api/health` returns 200 with all dependencies ok (deep check, ADR 030)
- [ ] Docker HEALTHCHECK passes on single container
- [ ] `/api/auth/login`, `/api/chat/{id}/message`, `/api/chat/{id}/stream` reachable via public link
- [ ] Frontend static assets added to same container in M2-06/07

## Notes
- **Cut if short on time**: keep backend-only deploy; defer frontend to after 11h30 if absolutely necessary
- **Never cut**: public link, `/health`, Docker HEALTHCHECK, anonymous window access
- **Related**: ADR 001 (stack), ADR 018 (deploy platform), ADR 030 (health check), ADR 026 (frontend structure)

## References
- CLAUDE.md §8 (Marcos e gatilhos de corte — M2-05 Initial Deploy)
- CLAUDE.md §5 (Leitura de avaliação — resultado no ar: link público funciona para um estranho)
- ADR 018 (Deploy Platform — Single Docker Container on Railway Hobby)
- ADR 030 (Health Check — Deep Dependency Check)
- ADR 026 (Frontend Structure — SPA + TanStack Query)