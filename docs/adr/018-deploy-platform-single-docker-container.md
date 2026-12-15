# ADR 018: Deploy Platform — Single Docker Container

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires: application deployed in a cloud and accessible by a public link; link works in anonymous window/conta nova; health check or homepage proving service is alive; link stays up for evaluation window (max 1 week post-delivery); stack free.

Deploy options:
1. **Render free tier + Vercel free tier** — two services, backend spins down after inactivity, cold start ~30s; CORS between services
2. **Railway** — single platform, easy deploy, but not truly free after trial
3. **Single Docker container** — one service, FastAPI serves backend API + static frontend, simplest deploy, no cost, no CORS between services

## Decision
Use **single Docker container** running FastAPI (backend API + static React frontend build), deployed to a free cloud tier with a public link.

- **Backend**: FastAPI serves API routes + static files from React build
- **Frontend**: React TypeScript built to static assets, served by FastAPI
- **Database**: PostgreSQL (separate service or same container — see ADR 019)
- **Health check**: `GET /health` running `SELECT 1` against DB (finAgent pattern)
- **Secrets**: env vars, never committed; `.env.example` checked in (finAgent pattern)

## Rationale
- **Source**: CLAUDE.md §8 (deploy público, link funciona em janela anônima; health check); AI Engineering cap. 10 (architecture, observability, deploy); Designing ML Systems cap. 7 (deployment, prediction service); SRE Workbook (SLOs, health checks)
- Single container = one deploy target, no CORS between services, no cold start from spinning down
- Matches finAgent deploy pattern (Dockerfile, docker-compose, /health with SELECT 1) but simplified to one container
- Zero cost — fits "stack free" requirement

## Consequences

### Positive
- Simplest deploy: `docker build` + `docker run` (or `docker-compose up`)
- No CORS issues between frontend and backend
- Single health check endpoint proves service + DB alive
- No cost

### Negative
- Single point of failure (acceptable for evaluation window)
- Frontend and backend coupled in one deploy (acceptable for this challenge)
- Need to serve static files from FastAPI (minor config)

## Options Considered

### Option A: Render free + Vercel free
**Pros**: Separate concerns, familiar platforms  
**Cons**: Render spins down (cold start), two services, CORS, two repos to sync

### Option B: Railway
**Pros**: Single platform, easy  
**Cons**: Not truly free after trial period

### Option C: Single Docker container (Chosen)
**Pros**: Simplest, no cost, no CORS, one deploy target  
**Cons**: Single point of failure (acceptable for 1-week evaluation window)

## Compliance
- [ ] Dockerfile at repo root building FastAPI + React static
- [ ] `GET /health` returns `{"status":"ok","db":"ok"}` or 503 on failure
- [ ] Health check runs `SELECT 1` against database (finAgent pattern)
- [ ] Public link works in anonymous window (stranger test)
- [ ] Secrets as env vars, never in repo
- [ ] `.env.example` checked in with placeholder values

## Notes
- **Cut if short on time**: deploy to any free tier that accepts Docker; keep /health and public link
- **Never cut**: public link, health check, anonymous window access
- **Related**: ADR 001 (stack), ADR 003 (auth), ADR 019 (database specifics)

## References
- CLAUDE.md §8 (Marcos e gatilhos de corte — deploy público)
- CLAUDE.md §9 (README e vídeo — link público no topo)
- AI Engineering (Chip Huyen) cap. 10 (AI Engineering Architecture)
- Designing ML Systems (Chip Huyen) cap. 7 (Model Deployment)
- SRE Workbook (Google) — health checks, SLOs
- finAgent: docker-compose.yml, Dockerfile, `GET /health` with `SELECT 1`
