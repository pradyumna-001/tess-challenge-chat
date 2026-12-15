# ADR 026: Frontend Structure — SPA + TanStack Query + React Router

## Status
Accepted (2026-12-15)

## Context
Tess challenge requires chat UI that works in anonymous window; multiple conversations visible; file upload (image/PDF); share link view; login; credit/audit surfaces visible to user. Frontend is React TypeScript (ADR 001), served by FastAPI static files (ADR 018).

Frontend structure options:
1. **SPA with Vite + React Router** — multiple pages (chat list, chat view, share view, login), client-side routing, API client wrapper; full navigation; more routes to build
2. **Single chat page only** — no routing, one conversation at a time, simplest; fastest to build; can't show multiple conversations or share links in UI
3. **SPA + TanStack Query** — adds server-state caching, automatic refetch, loading/error states; better UX; extra dependency

## Decision
Use **SPA with Vite + React Router + TanStack Query**:

- **Vite**: dev server + build to static assets (served by FastAPI, ADR 018)
- **React Router**: pages — chat list (`/`), chat view (`/chat/:id`), share view (`/share/:token`), login (`/login`)
- **TanStack Query**: server-state caching, automatic refetch, loading/error states, retry on failure
- **API client**: fetch/axios wrapper with `Authorization: Bearer <token>` header; 401 handler clears state, redirects to `/login`
- **State**: React Query for server state; React state (useState/useReducer) for local UI state; memory-only token storage (ADR 003)

## Rationale
- **Source**: CLAUDE.md §1 (stack = React TypeScript), §9 (README — link público, chat persistido); AI Engineering cap. 10 (architecture, user feedback); Designing ML Systems cap. 11 (UX, responsibility, human side); finAgent CORS defaults point to `http://localhost:5173` (Vite/React dev server)
- React Router enables multiple conversations and share links in UI (mandatory: multiple persisted conversations, read-only share links)
- TanStack Query gives loading states, retries, cache — better UX and honest error handling (ADR 006 fallback pattern)
- Memory-only token storage matches ADR 003 (JWT stateless, no localStorage secrets)

## Consequences

### Positive
- Multiple conversations visible and switchable (evaluator can see persistence)
- Share link page works for anonymous visitors (read-only, ADR 015)
- Loading/error states prevent "spinner forever" failures
- TanStack Query retry handles transient API failures gracefully
- Static build served by FastAPI = single deploy container (ADR 018)

### Negative
- More routes to build and test than single-page
- TanStack Query adds a dependency
- Client-side state management complexity

## Options Considered

### Option A: SPA + Vite + React Router (no TanStack Query)
**Pros**: Simpler, fewer dependencies  
**Cons**: No automatic refetch; manual loading/error state management; more boilerplate

### Option B: Single chat page only
**Pros**: Fastest to build, one page to test  
**Cons**: Can't show multiple conversations or share links; weaker demo

### Option C: SPA + React Router + TanStack Query (Chosen)
**Pros**: Full navigation, server-state caching, honest error states  
**Cons**: More routes; extra dependency

## Compliance
- [ ] Vite build output served by FastAPI static files (ADR 018)
- [ ] React Router pages: `/`, `/chat/:id`, `/share/:token`, `/login`
- [ ] TanStack Query for API calls: loading, error, retry states
- [ ] API client with `Authorization: Bearer <token>` header; 401 → clear state → `/login`
- [ ] Memory-only token storage (no localStorage secrets — ADR 003)
- [ ] Share view is read-only (no message creation from visitor — ADR 015)

## Notes
- **Cut if short on time**: reduce to chat list + chat view pages; keep TanStack Query for error handling
- **Never cut**: multiple conversations visible; share link read-only view; honest error states
- **Related**: ADR 001 (stack), ADR 003 (auth), ADR 015 (sharing), ADR 018 (deploy)

## References
- CLAUDE.md §1 (stack), §9 (README)
- AI Engineering (Chip Huyen) cap. 10 (AI Engineering Architecture — User Feedback)
- Designing ML Systems (Chip Huyen) cap. 11 (The Human Side of ML)
- finAgent CORS origins: `http://localhost:5173` (Vite/React)
