# Deploy — Railway Hobby

Single Docker container on Railway Hobby, with managed PostgreSQL and Redis add-ons.

## Public link

https://tess-challenge-chat-production.up.railway.app

## Architecture on deploy

```
┌─────────────────────────────────────────────────────────────┐
│                    Railway Hobby                            │
│                                                             │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐    │
│  │  tess-chat   │  │   Postgres   │  │    Redis     │    │
│  │ (Docker VM)  │  │  (add-on)    │  │   (add-on)   │    │
│  │ FastAPI +    │  │ 14 tables    │  │ Celery + SSE │    │
│  │ LangGraph    │  │ append-only  │  │ pub/sub      │    │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘    │
│         │                 │                 │             │
│  health: /api/health ─────────┘                 │             │
│                                             │             │
│  Public URL: up.railway.app                 │             │
└─────────────────────────────────────────────────────────────┘
                              │
                    External: NVIDIA NIM, Tavily
```

## Configuration files

| File | Purpose |
|------|---------|
| `Dockerfile` | Multi-stage build; runs `alembic upgrade head && uvicorn` on start |
| `railway.toml` | Docker builder, `/api/health` path, restart policy `on_failure` (max 10 retries) |
| `.env.example` | Placeholder env vars checked into repo (no real secrets) |
| `.env` | Local-only, gitignored |

## Railway services

| Service | Type | Purpose |
|---------|------|---------|
| `tess-challenge-chat` | Docker VM | FastAPI backend + LangGraph agent |
| `Postgres` | Railway add-on | Primary database (14 tables) |
| `Redis` | Railway add-on | Celery + SSE pub/sub |

## Environment variables (Railway dashboard → Settings → Variables)

| Variable | Required | Source |
|----------|----------|--------|
| `DATABASE_URL` | Yes | Railway Postgres add-on (async DSN) |
| `MIGRATION_DATABASE_URL` | Yes | Railway Postgres add-on (sync DSN for Alembic) |
| `SECRET_KEY` | Yes | `openssl rand -hex 32` |
| `NVIDIA_API_KEY` | Yes | https://build.nvidia.com |
| `TAVILY_API_KEY` | Yes | https://tavily.com |
| `REDIS_URL` | Yes | Railway Redis add-on |
| `ENVIRONMENT` | Yes | `production` |
| `NVIDIA_BASE_URL` | No | `https://integrate.api.nvidia.com/v1` |
| `NVIDIA_MODEL` | No | `nvidia/nemotron-3.5-super-vl-120b-a12b` |
| `NVIDIA_FALLBACK_MODEL` | No | NIM VLM with tool calling |

**Never commit real values.** `.env` is gitignored.

## Health check

`GET /api/health` performs a deep dependency check:

- **PostgreSQL** — `SELECT 1`
- **Redis** — `PING`
- **NVIDIA NIM** — `models.list()` (connectivity only, no token cost)
- **Tavily** — API-key presence (full tool reachability validated in M3)

Returns **HTTP 200** when all dependencies are ok, **HTTP 503** when any is unhealthy. Docker `HEALTHCHECK` hits this endpoint every 30s.

## Deploy flow

1. Code is pushed to `main`
2. Railway auto-deploys via Docker build from `Dockerfile`
3. Container starts: `alembic upgrade head` (creates tables) → `uvicorn` (serves app)
4. `railway.toml` configures `/api/health` as the health check path
5. Railway provides public URL on `up.railway.app`

## Migrations

Alembic migrations run automatically on every container start via the Dockerfile CMD:

```
alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Seven migrations create all 14 tables:
- `001_users_conversations`
- `002_messages`
- `003_documents`
- `004_tools`
- `005_shares_credits`
- `006_ledger_audit`
- `007_compaction_settings`

## ADRs

- **ADR 018** — Deploy Platform: Single Docker Container on Railway Hobby
- **ADR 030** — Health Check: Deep Dependency Check
- **ADR 033** — M2-05 Deploy Scope: Backend-Only API to Railway Hobby
- **ADR 034** — M2-05 Deploy Precondition: Provider API Keys in Railway Before Health-Check Proof

## Verification checklist

- [ ] Public link opens in anonymous/incognito window
- [ ] `GET /api/health` returns HTTP 200 with all dependencies `ok`
- [ ] Docker HEALTHCHECK passes (container stays RUNNING, not crash-looping)
- [ ] Alembic migrations ran on startup (visible in deploy logs)
- [ ] No secrets in repo, README, or logs

## Related

- CLAUDE.md §8 — Milestones and cuts (M2-05 Initial Deploy)
- CLAUDE.md §5 — Leitura de avaliação (link público funciona para um estranho)
- `docs/adr/018-` — Deploy platform decision
- `docs/adr/030-` — Health check decision
- `docs/adr/033-` — Deploy scope decision
- `docs/adr/034-` — Deploy precondition decision
