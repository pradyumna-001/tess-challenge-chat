# ADR 001: Stack — LangGraph + FastAPI + React TypeScript

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires a chat application with: multiple persisted conversations, tools with internet/web scraping, images/vision, PDFs, read-only revocable share links, public cloud deploy, database persistence (users, conversations, messages, settings, tools, states), auto-compaction at LLM context limit, credit/token cap with real accounting, and complete audit of flows/events. MCP and external connectors are differentials.

Backend+frontend stack options:
1. **Next.js (App Router) + Node.js on Vercel** — single repo, native streaming, trivial public deploy; serverless timeout risk for long scraping/PDF jobs
2. **Python FastAPI + lean frontend on Render/Railway** — strong LLM/scraping/PDF ecosystem; two services to keep in sync
3. **Python LangGraph + FastAPI + React TypeScript** — native agent state graph + tool orchestration + checkpoints; typed frontend; two services

## Decision
Use **Python (LangGraph + FastAPI) backend + React TypeScript frontend**, deployed to a public cloud link.

- **LangGraph** — native `StateGraph` agent orchestration, tool calling, and checkpoints that map directly to persistence, compaction, and tool state
- **FastAPI** — async streaming (SSE) for tool calls, vision, and PDF uploads; typed endpoints
- **React TypeScript** — typed chat UI, file upload for images/PDFs, share-link viewing page

Configuration follows finAgent `app/core/config.py` pattern (`pydantic-settings`, `.env.example` checked in, real `.env` gitignored).

## Rationale
- **Source**: CLAUDE.md "Hoje à noite — 3 decisões" — stack = the one Gabriel debugs sleeping; AI Engineering cap. 10 (architecture, guardrails, observability); AI Engineering cap. 6 (agents, memory, tools); DDIA cap. 1 (simplicity, evolvability)
- LangGraph's checkpointer maps directly to conversation persistence and compaction checkpoints (DDIA cap. 3–4: storage/encoding, cap. 11: stream processing/event sourcing)
- FastAPI async streaming matches the "no interruption during compaction" requirement
- React TS keeps the frontend type-safe for tool results, image/PDF previews, and share-link views
- Matches finAgent code quality bar (type hints, pydantic config, structured error handling)

## Consequences

### Positive
- Native agent state graph — persistence, compaction, and tool state expressed natively, not hand-rolled
- Streaming chat feels responsive in the public link demo
- Tools return with sources; files (image/PDF) upload through the React frontend
- Single language (Python) across backend and agent logic

### Negative
- Backend + frontend are two services to keep in sync (CORS, deploy coordination)
- LangGraph learning curve if not already known
- Two deployment targets to manage

## Options Considered

### Option A: Next.js (App Router) + Node.js on Vercel
**Pros**: Single repo, native streaming via API Routes, trivial public deploy  
**Cons**: Serverless timeout risk for long scraping/PDF jobs; Node.js ecosystem weaker for LLM tool orchestration than Python/LangGraph

### Option B: Python FastAPI + lean frontend on Render/Railway
**Pros**: Strong LLM/scraping/PDF ecosystem; clear backend/frontend split  
**Cons**: Two services; no native agent state graph — persistence/compaction/tool state must be hand-rolled on top of stateless FastAPI

### Option C: LangGraph + FastAPI + React TS (Chosen)
**Pros**: Native checkpoints, tool orchestration, and state graph map directly to mandatory requirements  
**Cons**: Two services; LangGraph learning curve

## Compliance
- [ ] Backend: `app/core/config.py` with `pydantic-settings` (`DATABASE_URL`, `NVIDIA_API_KEY`, `SECRET_KEY`, `CORS_ALLOW_ORIGINS`)
- [ ] Backend: `app/main.py` FastAPI entrypoint with CORS, correlation middleware, exception handlers
- [ ] Frontend: React TypeScript chat UI at `http://localhost:5173` (Vite)
- [ ] Deploy: public link works in anonymous window; health check endpoint proves service is alive

## Notes
- **Cut if short on time**: simplify React UI to a single chat page; keep FastAPI + LangGraph core intact
- **Never cut**: audit, credit cap, compaction proof, public-link proof (CLAUDE.md mandatory-beats-differential)
- **Related**: ADR 002 (LLM provider), ADR 003 (auth)

## References
- CLAUDE.md §8 (Milestones and cuts), §9 (README and vídeo)
- AI Engineering (Chip Huyen) cap. 6 (RAG and Agents), cap. 10 (AI Engineering Architecture)
- DDIA (Kleppmann) cap. 1 (Reliable, Scalable, Maintainable Applications)
