# ADR 018: Deploy Platform — Single Docker Container on Railway Hobby

## Status
Accepted (2026-12-15)

## Context
Tess challenge requires: application deployed in a cloud and accessible by a public link; link works in anonymous window/conta nova; health check or homepage proving service is alive; link stays up for evaluation window (max 1 week post-delivery); stack free.

The stack decision (ADR 001) chose a single Docker container. The remaining question is **which cloud host** runs that container, and where Postgres/Redis live.

Deploy host options:
1. **Railway Hobby** — Docker support, easy deploy, managed Postgres/Redis add-ons, public URL; Hobby tier avoids Free-plan sleep/credit exhaustion during Pedro's evaluation window
2. **Render paid** — Docker support, managed Postgres, public URL; fallback if Railway Hobby hits limits during eval
3. **Fly.io** — Docker support, free tier; more complex config, free tier limits
4. **Google Cloud Run** — Docker-native, free tier (2M requests/month); more complex setup, need GCP account

## Decision
Use **single Docker container** on **Railway Hobby** as the deploy host, with **Render paid** as fallback.

- **Deploy host**: Railway Hobby — single Docker container, public URL, managed Postgres/Redis add-ons
- **Fallback host**: Render paid — if Railway Hobby hits limits during evaluator traffic
- **Database**: Railway managed PostgreSQL add-on (separate service from container)
- **Cache/queue**: Railway managed Redis add-on (Celery + SSE)
- **Frontend**: React TypeScript built to static assets, served by FastAPI in the same container
- **Health check**: `GET /health` running `SELECT 1` against DB + Redis + NVIDIA NIM + tool endpoints (ADR 030 deep check)
- **Secrets**: env vars via Railway dashboard, never committed; `.env.example` checked in (finAgent pattern)

## Rationale
- **Source**: CLAUDE.md §8 (deploy público, link funciona em janela anônima; health check); AI Engineering cap. 10 (architecture, observability, deploy); Designing ML Systems cap. 7 (deployment, prediction service); SRE Workbook (SLOs, health checks)
- **Railway Hobby** avoids Free-plan sleep and credit exhaustion — critical for the stranger test where Pedro may test over an extended period
- **Managed Postgres/Redis** via Railway add-ons — no separate VM to manage, backups handled
- **Single container** = one deploy target, no CORS between services
- **Render paid** fallback — if Railway Hobby rate limits or exhausts during evaluator traffic, swap deploy target without code change
- Matches finAgent deploy pattern (Dockerfile, docker-compose, `/health` with `SELECT 1`) but simplified to one container on Railway

## Consequences

### Positive
- Hobby tier avoids sleep/credit exhaustion during evaluation window
- Managed Postgres/Redis — no separate VM, backups handled by Railway
- Public URL provided by Railway — no custom domain setup
- Single container deploy — `docker build` + `docker push` to Railway
- No CORS between frontend and backend (same container)

### Negative
- Railway Hobby is paid (~$5/month) — small cost but within "stack free" spirit for eval window
- Vendor lock-in to Railway for hosting — mitigated by Docker container portability
- Render paid fallback adds cost if needed

## Options Considered

### Option A: Railway Hobby (Chosen)
**Pros**: Docker support, managed Postgres/Redis, easy deploy, no sleep/cold start, public URL  
**Cons**: Paid (~$5/month), vendor lock-in

### Option B: Render paid (fallback)
**Pros**: Docker support, managed Postgres, public URL  
**Cons**: Paid, fallback only if Railway fails

### Option C: Fly.io
**Pros**: Docker support, free tier  
**Cons**: More complex config, free tier limits

### Option D: Google Cloud Run
**Pros**: Docker-native, generous free tier  
**Cons**: More complex setup, need GCP account

## Compliance
- [ ] Dockerfile at repo root building FastAPI + React static
- [ ] `docker-compose.yml` for local development (PostgreSQL + Redis + app)
- [ ] Railway Hobby as deploy host with public URL
- [ ] Railway managed PostgreSQL add-on for DB
- [ ] Railway managed Redis add-on for Celery + SSE
- [ ] `GET /health` returns `{"status":"ok","db":"ok","redis":"ok","llm":"ok","tools":"ok"}` or 503 on failure
- [ ] Health check runs deep dependency checks (ADR 030)
- [ ] Public link works in anonymous window (stranger test)
- [ ] Secrets as env vars in Railway dashboard, never in repo
- [ ] `.env.example` checked in with placeholder values

## Notes
- **Cut if short on time**: deploy to any Docker-capable host; keep /health and public link
- **Never cut**: public link, health check, anonymous window access, deep dependency check
- **Deploy host fallback**: Render paid if Railway Hobby hits limits during eval
- **Related**: ADR 001 (stack), ADR 003 (auth), ADR 019 (database), ADR 028 (rate limiting), ADR 030 (health check)

## References
- CLAUDE.md §8 (Marcos e gatilhos de corte — deploy público)
- CLAUDE.md §9 (README e vídeo — link público no topo)
- AI Engineering (Chip Huyen) cap. 10 (AI Engineering Architecture)
- Designing ML Systems (Chip Huyen) cap. 7 (Model Deployment)
- SRE Workbook (Google) — health checks, SLOs
- finAgent: docker-compose.yml, Dockerfile, `GET /health` with `SELECT 1`
