# ADR 030: Health Check — Deep Dependency Check

## Status
Accepted (2026-12-15)

## Context
Tess challenge requires public link works in anonymous window; health check or homepage proving service is alive (CLAUDE.md §8); deploy proof for stranger test. finAgent exploration confirmed `GET /health` runs `SELECT 1`, returns `{"status":"ok","db":"ok"}`, 503 on failure, Docker HEALTHCHECK integration — but that's only DB-level. Trilha needs deeper verification for the stranger test.

Health check options:
1. **Simple `GET /health`** — DB connectivity only (SELECT 1); simple, fast, matches finAgent; doesn't verify LLM provider or tools
2. **Deep health check** — DB + LLM provider + Redis + tool endpoints; comprehensive but slower; catches provider outages before users hit them
3. **Liveness + readiness probes** (separate endpoints) — `/health/live` (process alive) + `/health/ready` (DB + deps); Kubernetes-style separation; more complexity than needed for single-container deploy

## Decision
Use **deep health check** (`GET /api/health`):

- **Checks**: PostgreSQL connectivity (SELECT 1), Redis connectivity (PING), NVIDIA NIM provider reachability (lightweight model list or embedding call), tool endpoint reachability (Tavily search HEAD or equivalent)
- **Response**: `{"status": "ok" | "degraded" | "unhealthy", "dependencies": {"db": "...", "redis": "...", "llm": "...", "tools": "..."}, "latency_ms": ...}`
- **Status codes**: 200 = ok, 503 = degraded/unhealthy
- **Docker HEALTHCHECK**: `curl -f http://localhost:8000/api/health || exit 1`
- **Fail behavior**: If LLM provider is down but DB/Redis OK → status "degraded", 503; chat may still work for cached/recent conversations but new LLM calls fail. If DB down → 503 (service unusable).

## Rationale
- **Source**: CLAUDE.md §8 (deploy público: health check ou página inicial que prove que o serviço está vivo); finAgent `GET /health` with `SELECT 1` + Docker HEALTHCHECK; SRE Workbook (health checks, SLOs); AI Engineering cap. 10 (observability)
- Deep health check catches provider/tool outages before users hit them — critical for the stranger test where Pedro may try a tool-based query
- Single endpoint (not separate live/ready) — simpler for single-container deploy (ADR 018)
- "degraded" status gives honest signal without completely blocking the service

## Consequences

### Positive
- Full dependency visibility before users hit issues
- Catches LLM provider and tool outages during eval
- Docker HEALTHCHECK compatible
- Honest "degraded" status vs. complete block

### Negative
- Slower than DB-only check (external dependency calls)
- External dependency failures could mark service unhealthy during eval (mitigated by "degraded" vs "unhealthy" distinction)
- More endpoints/dependencies to monitor

## Options Considered

### Option A: Simple `GET /health` (DB only)
**Pros**: Simple, fast, matches finAgent exactly  
**Cons**: Doesn't verify LLM provider or tools; service could appear healthy while LLM calls fail

### Option B: Deep health check (Chosen)
**Pros**: Full dependency visibility; catches provider/tool outages before users  
**Cons**: Slower; external failures could mark unhealthy during eval

### Option C: Liveness + readiness probes (separate endpoints)
**Pros**: Clear semantics; Kubernetes-style  
**Cons**: Two endpoints; more complexity than needed for single-container

## Compliance
- [ ] `GET /api/health` endpoint returns JSON with status and per-dependency status
- [ ] Checks: PostgreSQL, Redis, NVIDIA NIM provider, tool endpoints
- [ ] 200 = ok, 503 = degraded/unhealthy
- [ ] Docker HEALTHCHECK: `curl -f http://localhost:8000/api/health || exit 1`
- [ ] Latency recorded per check
- [ ] `deploy_health_checked` audit event on startup (ADR 014)

## Notes
- **Cut if short on time**: simplify to DB + LLM provider only; drop Redis/tool checks
- **Never cut**: health check endpoint exists; Docker HEALTHCHECK; honest degraded status
- **Related**: ADR 018 (deploy platform), ADR 019 (database), ADR 014 (audit), ADR 028 (rate limiting)

## References
- CLAUDE.md §8 (Marcos e gatilhos de corte — deploy público)
- finAgent `GET /health` with `SELECT 1` + Docker HEALTHCHECK
- SRE Workbook (Google) — health checks, SLOs
- AI Engineering (Chip Huyen) cap. 10 (AI Engineering Architecture — Observability)
