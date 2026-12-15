# ADR 036: API Route Prefix — `/api/` for all backend routes

## Status
Accepted (2026-12-15)

## Context
M2-06 frontend scaffolding serves a React SPA from the same FastAPI container (single container, ADR 018 / ADR 026). The SPA uses React Router with client-side routes (`/login`, `/chat/:id`). Backend routes (`/auth/login`, `/auth/me`, `/chat/{id}/message`, `/chat/{id}/stream`, `/health`) would collide with SPA routes — most critically `/chat` (React Router chat view vs API chat message/stream endpoints).

Adding a `/api/` prefix to all backend routers avoids this collision but is a breaking public-API contract change vs. ADR 003, ADR 030, ADR 033 which document unprefixed paths.

Options:
1. **`/api/` prefix on all backend routers** — clear separation; SPA routes at `/`; API at `/api/*`. Requires updating tests, Docker HEALTHCHECK, docker-compose, railway.toml, README, deploy.md, and ADRs 003/030/033.
2. **No prefix; SPA under subpath (e.g. `/app`)** — backend routes stay at root per ADRs; frontend served under `/app`. Avoids contract churn but changes user-facing URL and doesn't resolve `/chat` collision (API `/chat/{id}/message` vs React Router `/chat/:id`).

## Decision
Use **`/api/` prefix on all backend routers** (auth, chat, health).

- `app/main.py`: `app.include_router(router, prefix="/api")` for auth, chat, health
- SPA served at `/` with fallback to `index.html`; `/api/*` paths bypass SPA and hit API routers
- Dev proxy (`vite.config.ts`): `/api` → `http://localhost:8000` (already correct for prefixed routes)
- Tests updated to call `/api/...` paths
- Docker HEALTHCHECK, docker-compose, railway.toml use `/api/health`
- README.md, deploy.md updated to document `/api/health`
- ADRs 003, 030, 033 updated to document `/api/...` paths

## Rationale
- **Source**: ADR 026 (frontend structure — single container, SPA at `/`); ADR 018 (single container); PR #33 review (P0 blocker: prefix change breaks all callers without updates)
- Option (b) doesn't solve `/chat` collision — API `/chat/{id}/message` and React Router `/chat/:id` still collide at root
- Single consistent contract: all API calls go through `/api/`, all frontend routes through `/`
- Easier to reason about: `/api/...` = backend contract, `/...` = SPA routes

## Consequences

### Positive
- No route collision between SPA and API
- Clear contract boundary: `/api/` = machine-readable API, `/` = human-facing SPA
- Dev proxy in Vite already configured for `/api`
- Tests, health checks, and deploy config all consistent

### Negative
- Breaking change vs. ADR 003/030/033 (now updated)
- Touches 8+ files (tests, Dockerfile, docker-compose, railway.toml, README, deploy.md, ADRs, app/main.py)
- All callers must use `/api/` prefix or they 404

## Options Considered

### Option A: `/api/` prefix on all backend routers (Chosen)
**Pros**: Resolves `/chat` collision; clear API/SPA separation; consistent contract  
**Cons**: Breaking change; requires updating tests, deploy config, docs, ADRs

### Option B: No prefix; SPA under `/app` subpath
**Pros**: Backend routes unchanged per ADRs  
**Cons**: Doesn't resolve `/chat` collision; changes user-facing URL; two URL namespaces

## Compliance
- [ ] `app/main.py` includes all routers with `prefix="/api"`
- [ ] Tests call `/api/...` paths (test_auth, test_health, test_chat)
- [ ] Docker HEALTHCHECK probes `/api/health`
- [ ] `docker-compose.yml` healthcheck probes `/api/health`
- [ ] `railway.toml` healthcheckPath = `/api/health`
- [ ] README.md and deploy.md document `/api/health`
- [ ] ADRs 003, 030, 033 document `/api/...` paths
- [ ] `pytest tests/` passes

## Notes
- **Related**: ADR 001 (stack), ADR 003 (auth), ADR 018 (deploy platform), ADR 026 (frontend structure), ADR 030 (health check), ADR 033 (deploy scope)
- **Blocker resolved**: PR #33 P0 blocker — `/api` prefix change now has all callers updated

## References
- PR #33 review (P0 blocker on `/api` prefix without caller updates)
- CLAUDE.md §7 (evals/tests as proof)
- ADR 003 (Auth — JWT), ADR 030 (Health Check — Deep), ADR 033 (Deploy Scope — M2-05), ADR 026 (Frontend Structure)
