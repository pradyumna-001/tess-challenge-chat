# Trilha

**Public link:** https://tess-challenge-chat-production.up.railway.app

Chat with agents, compacted memory, and full audit. Tess technical challenge — delivery 16/12/2026.

---

## Implementation Status

| Area | Status | Evidence |
|---|---|---|
| Architecture decisions | ✅ Complete | 46 ADRs in `docs/adr/` |
| Database schema | ✅ Complete | 14 tables via Alembic |
| Auth (JWT + bcrypt) | ✅ Complete | Seeded evaluator account (see delivery note) |
| Streaming chat (SSE) | ✅ Complete | Live on public link; markdown renders during streaming, identical after reload |
| Frontend (React TS) | ✅ Complete | Conversations list, welcome state, not-found states, stop generation |
| Tools: calculator + datetime | ✅ Complete | Calculator proven live (17×23+5 = 396) with audit events |
| Tools: web search (Tavily) | ✅ Complete | Fires only for time-sensitive questions; audit shows `web_search` events; declares when sources do not support an answer |
| Tools: web scraping (Tavily Extract) | ⚠️ Implemented, citation not reliable yet | Tool fires and audits live; extracted-content citation not consistently used in answers |
| Audit trail UI | ✅ Complete | "Auditoria" button per conversation: events, tokens, cost, latency |
| Credit accounting | ✅ Complete | Real per-call usage (prompt/completion tokens) recorded and shown in audit panel |
| Credit cap enforcement | ⚠️ Implemented, blocking not demonstrated | Reserve/settle in ledger; cap-block proof not run in eval window |
| File upload (image/PDF) | ✅ Complete | `POST /api/upload` live: PNG/PDF attach with preview, validated and audited |
| Vision / PDF analysis | ❌ Declared cut | Uploaded payload not yet passed to the model; analysis is the next slice |
| Conversation sharing | ❌ Declared cut | Schema (`shares`) exists; read-only link flow not completed |
| Auto-compaction | ❌ Declared cut | Schema (`compaction_snapshots`) exists; trigger/probe proof not run |
| Auto-title | ⚠️ Implemented, not firing live | PR #73 merged; title generation not observed on public link |
| Cloud deploy | ✅ Complete | Railway Hobby, single Docker container, public link live |
| MCP / external connectors | ❌ Declared cut | Differentials deferred until mandatory core is proven (cut rule) |

## What the system does (requirement by requirement)

| Requirement | How it is met |
|---|---|
| Multiple conversations with persisted history | PostgreSQL + SQLAlchemy async; conversations list, rename, delete; history survives reload |
| Tools with internet access | `web_search` (Tavily): the model selects search only for time-sensitive questions; every call is audited; when sources do not support an answer, the model says so instead of inventing. Deterministic tools (calculator, datetime) share the same tool contract |
| Web scraping | `web_scrape` (Tavily Extract) merged and firing live with audit events; answers do not yet consistently cite the extracted content — declared as implemented, not fully proven |
| Images and vision | Upload endpoint live (validated, audited, preview in UI); the payload is not yet passed to the VLM (`nemotron-3.5-super-vl-120b-a12b`) — analysis declared as next slice |
| PDFs in chat | Same upload path live; PDF extraction/analysis not yet wired to the model — declared cut |
| Share conversation | Declared cut: schema ready, flow not completed |
| Cloud deploy with public link | Single Docker container; FastAPI serves API + React frontend; `/api/health` deep check (DB, Redis, LLM, tools) |
| Database persistence | 14 relational tables; JSONB for variable payloads; append-only credit ledger and audit events |
| Auto-compaction | Declared cut: snapshots table exists; compaction trigger not proven |
| Credit/token cap with accounting | Real usage per call recorded in the ledger and visible per message in the audit panel (e.g. entrada 1016 · saída 33 · total 1049 · $0.0030); cap blocking implemented, not demonstrated live |
| Complete audit of flows/events | Append-only `audit_events` with `correlation_id`; the in-app "Auditoria" panel reconstructs a conversation turn by turn (message, tool calls, tokens, cost, latency) |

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

- [x] **Persistence:** two conversations created; histories recover after reload without mixing
- [x] **Tool happy (deterministic):** "Quanto é 17 * 23 + 5?" → 396, with `tool_call_started/succeeded` in audit
- [x] **Tool selection:** time-sensitive question triggers `web_search`; timeless question ("capital da França") answers directly with zero tool calls
- [x] **Tool honesty:** when search results do not support an answer, the model declares it instead of inventing
- [x] **Scraping fires:** `web_scrape` tool events recorded in audit for URL requests
- [ ] **Scraping citation:** extracted content not yet consistently cited in answers
- [x] **Upload:** PNG and PDF attach with preview, no error; upload validated server-side
- [ ] **PDF / Vision analysis:** payload not yet passed to the model — declared cut
- [ ] **Sharing / Compaction:** declared cuts (schema ready)
- [x] **Credits accounting:** per-message tokens and cost visible in audit panel; conversation totals shown
- [ ] **Credits cap blocking:** implemented, not demonstrated
- [x] **Audit:** audit panel reconstructs a full conversation (messages, tools, tokens, cost)
- [x] **Stranger:** public link works in anonymous window with seeded account; no secrets in repo

## Conscious cuts

| Item | Reason |
|---|---|
| Vision / PDF analysis | Upload endpoint live; model analysis wiring is the next vertical slice |
| Scraping citation quality | Tool fires and audits; answers do not yet consistently cite extracted content |
| Sharing, auto-compaction | Schema ready; flows not completed in the 2-day window |
| Credit cap blocking proof | Accounting proven; blocking demonstration deferred |
| MCP, external connectors (Drive/Gmail) | Differentials deferred until mandatory core is proven |
| Self-registration | Seeded evaluator account for this delivery; registration is the next feature |
| Cross-conversation memory | Designed (issue #69), never a requirement |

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

1. Pass uploaded payloads to the model → vision + PDF proofs
2. Make scraping answers cite extracted content; dead-URL fallback proof
3. Sharing flow + compaction trigger with probe evals
4. Demonstrate credit cap blocking; global audit view
5. Self-registration; MCP/connectors as differentials

