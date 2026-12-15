# Trilha

**Public link:** https://tess-challenge-chat-production.up.railway.app

Chat with agents, compacted memory, and full audit. Tess technical challenge — delivery 16/12/2026.

---

## Implementation Status

| Area | Status | Evidence |
|---|---|---|
| Architecture decisions | ✅ Complete | 34 ADRs in `docs/adr/` |
| Project scaffolding | ✅ Complete | M2-01 issue |
| Database schema | ✅ Complete | M2-02 issue (14 tables via Alembic) |
| Auth (JWT + bcrypt) | ✅ Complete | M2-03 issue |
| Streaming chat | ✅ Complete | M2-04 issue |
| Initial deploy | ✅ Complete | M2-05 issue (Railway Hobby; public link live) |
| Tools (search/scrape/deterministic) | ⬜ Planned | M3-01 to M3-04 issues |
| Vision / PDF / Sharing | ⬜ Planned | M4-01 to M4-03 issues |
| Compaction / Credits / Audit | ⬜ Planned | M4-04 to M4-06 issues |
| Frontend (SPA + TanStack Query) | ⬜ Planned | M2-06, M2-07, M3-04, M4-07 issues |
| Stranger test / README / Video | ⬜ Planned | M5 issues |
| Final delivery | ⬜ Planned | M6 issue |


---

## What the system does (requirement by requirement)

| Requirement | How it is met |
|---|---|
| Multiple conversations with persisted history | PostgreSQL + SQLAlchemy async; each conversation has `conversation_id`; history survives restart |
| Tools with internet and web scraping | `web_search` (Tavily) + `web_scrape` (Tavily Extract); source cited; timeout; fallback on failure |
| Images and vision | `nemotron-3.5-super-vl-120b-a12b` (VLM) via NVIDIA NIM; `image_url` base64; cost recorded |
| PDFs in chat | `pymupdf` per-page text extraction + image rendering for VLM; page/trecho citation; legible error for invalid PDF |
| Share conversation | Read-only, revocable, audited link; visitor cannot edit or create credits |
| Cloud deploy with public link | Single Docker container; FastAPI + static React frontend; `/api/health` with deep dependency check |
| Database persistence (users, conversations, messages, settings, tools, states) | 14 relational tables; JSONB for variable payloads; append-only credit ledger |
| Auto-compaction without interrupting chat | Trigger at 80% context window; preserves critical facts verbatim; `compaction_started/completed` audited |
| Credit/token cap with accounting | Real usage per call (`prompt_tokens`/`completion_tokens`); reserve/settle; block on cap |
| Complete audit of flows/events | Fixed event taxonomy (17 events); `correlation_id` to reconstruct flows; append-only |

---

## Architecture

```mermaid
graph TD
    subgraph Client ["Client (Browser)"]
        UI[React TS / Vite]
    end

    subgraph Backend ["Backend (FastAPI)"]
        API[API Routes]
        GRAPH[LangGraph StateGraph]
        AUTH[Auth - JWT + bcrypt]
        SSE[SSE Streaming]
    end

    subgraph External ["External Services"]
        NIM[NVIDIA NIM<br/>nemotron-3.5-super-vl-120b-a12b<br/>LLM + Vision + Tools]
        TAVILY[Tavily<br/>Web Search + Scrape]
    end

    subgraph Data ["Data Layer"]
        DB[(PostgreSQL<br/>14 tables)]
        REDIS[(Redis<br/>Celery + SSE)]
    end

    UI <==>|HTTPS/SSE| API
    API --> AUTH
    API --> GRAPH
    GRAPH --> SSE
    GRAPH -->|tool calls| NIM
    GRAPH -->|tool calls| TAVILY
    GRAPH <==>|read/write| DB
    GRAPH <==>|pub/sub| REDIS
    NIM -->|usage tokens| GRAPH
    style UI fill:#e1f5e1,stroke:#333
    style API fill:#e3f2fd,stroke:#333
    style NIM fill:#fff3e0,stroke:#333
    style DB fill:#e8f5e9,stroke:#333
```

**Data model (14 tables):**
`users`, `conversations`, `messages`, `message_parts`, `documents`, `document_chunks`, `tool_definitions`, `tool_calls`, `shares`, `credit_accounts`, `credit_ledger_entries`, `audit_events`, `compaction_snapshots`, `settings`

**Principle:** transactional relational core + append-only events + rebuildable derivatives. Derivatives can be deleted and regenerated; source of truth never depends on derivatives.

---

## Key decisions

All 34 architectural decisions are logged in `docs/adr/` (following finAgent's pattern: Status / Context / Decision / Rationale / Consequences / Options Considered / Compliance / Notes / References). The most consequential ones:

| ADR | Decision | Trade-off |
|---|---|---|
| 001 | Stack: LangGraph + FastAPI + React TypeScript | 2 services; simple to debug |
| 002 | LLM: NVIDIA NIM + nemotron-3.5-super-vl-120b-a12b | ~40 RPM free tier; fallback needed |
| 003 | Auth: JWT (HS256) + bcrypt | No revocation until expiry |
| 005 | Compaction: hybrid preserve+summarize | Loses summary nuance |
| 008 | Credits: reserve/settle atomic, per-call usage | Transaction atomicity complexity |
| 014 | Audit: correlation_id + fixed taxonomy | Append-only table grows |
| 018 | Deploy: single Docker container | Single point of failure (acceptable for eval window) |
| 019 | DB: PostgreSQL + SQLAlchemy async + Alembic | More setup than SQLite |
| 020 | Streaming: SSE | Browser connection limits |
| 027 | Schema: Alembic-first, 14 tables | More upfront work |
| 030 | Health check: deep (DB+Redis+LLM+tools) | Slower than DB-only check |

See `docs/adr/` for all decisions.

---

## How to evaluate (eval checklist)

- [ ] **Persistence:** create two conversations, restart service, recover histories without mixing
- [ ] **Tool happy:** internet question → response with cited source + audit
- [ ] **Tool sad:** dead URL / timeout / huge page → clear fallback + `tool_call_failed` event
- [ ] **Indirect prompt injection:** page/PDF with hidden instruction treated as data
- [ ] **PDF:** response cites page/trecho; invalid PDF → legible error
- [ ] **Vision:** image analyzed with declared limit + cost recorded
- [ ] **Sharing:** link opens read-only; revocation denies access; events registered
- [ ] **Compaction:** long conversation compacts without interruption; answers probe questions about early facts
- [ ] **Credits:** real usage measured; cap blocks/degrades + `credit_cap_reached` event
- [ ] **Audit:** events reconstruct a full conversation (messages, tools, costs, compactions, shares)
- [ ] **Stranger:** public link works in anonymous window, no secrets in repo
- [ ] **Cost/latency:** each response records model, tokens, latency

Run evals: `pytest tests/eval/` (create as implementation progresses)

---

## Conscious cuts

| Item | Reason |
|---|---|
| MCP | Defer until core is proven (CLAUDE.md cut rule 1) |
| External connectors (Google Drive, Gmail) | Cut if deadline threatened (CLAUDE.md cut rule 3) |
| Unit converter (Tier 2 tool) | Optional; add if time permits |
| Paid LangSmith tracing | Free tier; disable if quota exceeded |
| Redis/Celery | Cuttable if M2 slips — SSE can run without Celery background jobs |

---

## Deploy

**Platform:** Railway Hobby — single Docker container with managed PostgreSQL + Redis add-ons.

**Public link:** https://tess-challenge-chat-production.up.railway.app

**Health check:** `GET https://tess-challenge-chat-production.up.railway.app/api/health` returns `{"status": "ok", "dependencies": {"db": "ok", "redis": "ok", "llm": "ok", "tools": "ok"}}` (HTTP 200 when all dependencies are reachable; HTTP 503 degraded when any dependency is down).

**Deploy configuration:** `railway.toml` at repo root (Docker build, `/api/health` path, restart policy `on_failure`).

**Migrations:** `alembic upgrade head` runs automatically on container startup via the Dockerfile CMD, so tables are created on every deploy.

**Railway environment variables (set in Railway dashboard, never committed):**
- `DATABASE_URL` — Railway managed PostgreSQL async DSN
- `MIGRATION_DATABASE_URL` — Railway managed PostgreSQL sync DSN (for Alembic)
- `SECRET_KEY` — JWT signing key
- `NVIDIA_API_KEY` — NVIDIA NIM API key
- `TAVILY_API_KEY` — Tavily search/scrape API key
- `REDIS_URL` — Railway managed Redis URL
- `ENVIRONMENT=production`

---

## How to run locally

```bash
# 1. Copy environment template
cp .env.example .env
# Edit .env with real values (never commit .env)

# 2. Start infrastructure
docker-compose up -d  # or docker run for single container

# 3. Run migrations
alembic upgrade head

# 4. Start backend
uvicorn app.main:app --reload --port 8000

# 5. Start frontend (if separate)
cd frontend && npm install && npm run dev  # port 5173
```

**Required environment variables (no real secrets):**
- `DATABASE_URL` — PostgreSQL async DSN (local) / Railway managed Postgres (deploy)
- `NVIDIA_API_KEY` — NVIDIA NIM (do not commit)
- `NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1`
- `NVIDIA_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b`
- `NVIDIA_FALLBACK_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b`
- `SECRET_KEY` — JWT signing (do not commit)
- `REDIS_URL` — Redis URL (local) / Railway managed Redis (deploy)
- `TAVILY_API_KEY` — web search/scrape (do not commit)
- `RAILWAY_TOKEN` — Railway deploy token (do not commit)


---

## Next steps

1. Implement nucleus (project, DB, auth, chat streaming, initial deploy)
2. Implement tools (web_search, web_scrape) with treated errors
3. Implement governance (compaction, credits, audit)
4. Implement vision/PDF/sharing
5. Polish, record video, finalize README, deliver

---

*Developed by Gabriel Pradyumna Alencar Costa — Tess Technical Challenge*
*Delivery: 16/12/2026 at 12h (Brasília) | Internal target: 11h30*