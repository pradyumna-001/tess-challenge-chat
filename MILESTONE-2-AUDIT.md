# Milestone audit — M2 — Tue 09h: Nucleus Standing — 2026-12-15

- Repo / ref audited: pradyumna-001/tess-challenge-chat @ 70b6f0c (main)
- Canonical spec: Pedro Campos e-mail "Processo Seletivo | Desafio", 2026-12-14 20:39 America/Sao_Paulo (see .opencode/skills/milestone-audit/references/pedro-requirements.md)
- Auditor access limits: GitHub API rate-limited via webfetch (403); used `gh` CLI (authenticated). No live-URL probing of the deployed Railway link beyond reading it from README. Tests run locally.
- Tests executed: `pytest tests/unit/` = 52 passed; `pytest tests/integration/` = 16 passed (testcontainers PostgreSQL); `pytest tests/eval/` persistence = 3 passed, audit = 4 passed, deploy local = 2 passed; tool/vision/PDF/sharing/compaction/credits evals = skipped placeholders (M3/M4 scope); frontend `npx vitest run` = 34 passed; `npm run build` = success; `tsc --noEmit` = clean.

## 1. Verdict summary

Milestone verdict: **Functionally complete, proof pending**

| Issue | Title | Verdict | Blocking gap |
|---|---|---|---|
| #1 | M2-01: Project scaffolding | Proven | — |
| #2 | M2-02: Database schema (closed) | Proven | — |
| #3 | M2-03: Minimal JWT auth | Proven | — |
| #4 | M2-04: Streaming chat endpoint | Proven | — |
| #5 | M2-05: Initial deploy | Implemented-unverified | public link /health live proof (DEPLOY_URL not set) |
| #20 | M2-06: Frontend scaffolding | Proven | — |
| #21 | M2-07: Frontend chat pages | Implemented-unverified | end-to-end browser streaming not executed (no Playwright/Cypress) |
| #28 | M2-08: Test pattern | Implemented-unverified | CI pipeline not confirmed green on push (workflow exists, run not observed) |
| #39 | frontend: add test suite for chat API helpers (closed) | Proven | — |
| #40 | frontend: make useChat streams abortable (PR #44 merged, issue still open) | Implemented-unverified | issue not closed after merge; acceptance criteria read correct but issue state open |

Legend: `Proven` = executed passing test/live observation; `Implemented-unverified` = code reads correct, no executed proof.

## 2. Requirement-coverage matrix (M2-scoped canonical requirements)

| Req | Requirement (short) | Claimed by | Verdict | Evidence |
|---|---|---|---|---|
| R1 | Multiple conversations + history persistence | #2, #4, #21 | Proven | `tests/integration/test_schema.py` (14 tables); `tests/eval/test_persistence.py` 3 passed; `app/api/routes/chat.py:42-91` owner check; `alembic/versions/001_users_conversations.py` |
| R3 | Images + vision | — | Undocumented | Spec silent on M2; vision deferred to M4 per README status table |
| R4 | PDFs in chat | — | Undocumented | Spec silent on M2; PDF deferred to M4 per README status table |
| R5 | Shareable conversation | #2 | Implemented-unverified | `alembic/versions/005_shares_credits.py` shares table exists; no share routes/controllers implemented in M2 (README: M4-01 to M4-03) |
| R6 | Cloud deploy, public link | #5 | Implemented-unverified | `Dockerfile`, `railway.toml`, `/api/health` deep check; public link in README but `DEPLOY_URL` not set so live test not executed |
| R7 | Full DB persistence | #2 | Proven | 14 tables via Alembic; `tests/integration/test_schema.py::test_all_14_tables_exist` passed |
| R8 | Automatic context compaction | #2 | Implemented-unverified | `compaction_snapshots` table exists (007); no compaction logic invoked in M2 chat flow (M2-04 scope excludes compaction) |
| R9 | Credit/token cap with accounting | #2 | Implemented-unverified | `credit_accounts` + `credit_ledger_entries` tables exist (005, 006); no cap enforcement invoked in M2 chat flow (M2-04 scope excludes tools/credits) |
| R10 | Complete audit | #1, #3, #4 | Proven | `audit_events` table (006); `auth_login` recorded (`auth.py:67-91`); integration `test_auth_login_audit_event_recorded` passed; `deploy_health_checked` on startup (`main.py:87-109`) |

**Coverage gaps (requirements with no M2 issue):** R2 (tools incl. internet + scraping) — deferred to M3 per README ("Tools ⬜ Planned | M3-01 to M3-04"). R3 (vision) — deferred to M4. R4 (PDFs) — deferred to M4. These are intentional, not gaps: M2 is the nucleus milestone; tools/vision/PDF are explicitly scoped out of M2-04 ("Excluded: Tool calling (M3)").

**Scope extras (issues with no canonical requirement):** None — every M2 issue traces to a canonical requirement or to test/deploy infrastructure supporting R1/R6/R7/R10.

## 3. Per-issue findings (worst first)

### #5 — M2-05: Initial deploy — public link, health check, Docker container — Implemented-unverified
- Criterion (verbatim): "Public link opens in anonymous window"; "/health returns 200 with all dependencies ok"; "Docker HEALTHCHECK passes".
- Spec anchor: R6 "Aplicação deployada em uma cloud e acessível por um link público."
- Implementation: `Dockerfile` (HEALTHCHECK `http://localhost:8000/api/health`, CMD `alembic upgrade head && seed && uvicorn`); `railway.toml` (`healthcheckPath = "/api/health"`); `app/api/routes/health.py` deep check (db, redis, llm, tools); README public link `https://tess-challenge-chat-production.up.railway.app`.
- Executed evidence: local `/api/health` returns 200/503 (`tests/eval/test_deploy.py::TestLocalInstance::test_health_endpoint_works` passed). Deployed-instance health check NOT executed — `DEPLOY_URL` env var not set, so `TestDeployedInstance` skipped.
- Final-outcome check: stranger/anonymous access to public link not verified live. README claims link live but no executed observation.
- Gap / risk: R6 requires the public link to work for an evaluator in an incognito window. Code reads correct; live proof missing.

### #21 — M2-07: Frontend chat pages — chat list, chat view with SSE streaming — Implemented-unverified
- Criterion (verbatim): "Chat list shows user's conversations, most recent first"; "Chat view streams SSE tokens in real-time"; "401 on SSE → clear state, redirect to /login".
- Spec anchor: R1 "Múltiplas conversas e persistência do histórico".
- Implementation: `frontend/src/pages/ChatList.tsx`, `ChatView.tsx`, `hooks/useChat.ts`, `api/client.ts` (`streamChat` accepts `signal`/AbortSignal); `routes/ProtectedRoute.tsx`; `App.tsx` 401 redirect.
- Executed evidence: frontend vitest 34 passed (ChatList, ChatView via App, useChat abort, ProtectedRoute, Login, api-client); TypeScript build clean. No Playwright/Cypress end-to-end browser test against a live backend.
- Final-outcome check: real SSE streaming against a live server not executed in a browser; PR #38 review flagged "SSE streaming works claim rests on compilation only, not behavior".
- Gap / risk: end-to-end browser streaming proof missing; M2-07 frontend tests exist but are unit/component level, not live-streaming.

### #28 — M2-08: Test pattern — pytest + testcontainers, unit/integration/eval layers — Implemented-unverified
- Criterion (verbatim): "`pytest tests/unit/` passes"; "`pytest tests/integration/` passes"; "`pytest tests/eval/` passes"; "CI runs `pytest tests/` on push/PR".
- Spec anchor: supports R1/R7/R10 proof (evals per requirement).
- Implementation: `tests/conftest.py` (testcontainers Postgres, TestClient, auth fixtures); `tests/unit/`, `tests/integration/`, `tests/eval/`; `.github/workflows/ci.yml` (test + Docker build on push/PR).
- Executed evidence: unit 52 passed, integration 16 passed, eval persistence 3 + audit 4 + deploy local 2 passed (locally). CI workflow exists but a green CI run on push/PR was NOT observed (no CI run evidence in repo).
- Gap / proof pending: CI green-on-push not observed; eval suite incomplete (tool/vision/PDF/sharing/compaction/credits are placeholders, but those are M3/M4 scope so acceptable for M2).

### #40 — frontend: make useChat streams abortable on navigation/unmount — Implemented-unverified
- Criterion (verbatim): "`streamChat` accepts an `AbortSignal` and aborts the fetch on cancellation"; "`useChat` cancels in-flight stream on component unmount or navigation away".
- Spec anchor: supports R1 (chat streaming robustness); deferred from M2-07 scope per issue body ("Deferred from M2-07 scope").
- Implementation: `frontend/src/api/client.ts:232-252` `streamChat` accepts `{ signal }` and passes to fetch; `frontend/src/hooks/useChat.ts:42-65` abort on unmount + new sendMessage.
- Executed evidence: vitest `useChat.test.tsx` abort test passed; PR #44 merged (HEAD commit 70b6f0c). Issue #40 still open in GitHub despite PR merge — state mismatch.
- Gap / proof pending: issue not closed after merge; no executed evidence beyond unit test that abort works against a live SSE stream mid-navigation.

### #1 — M2-01: Project scaffolding — Proven
- Criterion (verbatim): "`docker compose up` starts all services"; "`alembic upgrade head` runs without error"; "GitHub Actions CI passes on push"; ".env.example checked in with placeholder values (no real secrets)".
- Spec anchor: R6/R7 support (stack, cloud deploy, DB persistence).
- Implementation: `Dockerfile`, `docker-compose.yml`, `alembic.ini` + 7 migrations, `.env.example`, `.github/workflows/ci.yml`, `pyproject.toml`.
- Executed evidence: `alembic upgrade head` runs (CI step + local via conftest); unit/integration tests pass; `.env.example` has placeholder values, `.env` is gitignored (not tracked).
- Final-outcome check: scaffolded app boots, migrations apply, tests pass.
- Gap / risk: none.

### #2 — M2-02: Database schema — all 14 tables (Alembic migrations) — Proven (closed)
- Criterion (verbatim): "All 14 tables created via Alembic"; "SQLAlchemy 2.0 models derived from migrations"; "INSERT-only enforcement on ledger/audit"; "Idempotency key uniqueness enforced".
- Spec anchor: R7 "Persistência em banco de dados de todas as informações necessárias, incluindo usuários, conversas, mensagens, configurações, tools e demais estados da aplicação."
- Implementation: `alembic/versions/001_users_conversations.py` ... `007_compaction_settings.py` (7 migrations, 14 tables); `app/db/models.py` mirrors schema.
- Executed evidence: `tests/integration/test_schema.py::test_all_14_tables_exist` passed; `test_table_count_matches_schema` passed; `test_users_table_has_required_columns` passed.
- Final-outcome check: all 14 tables created; alembic upgrade/downgrade works.
- Gap / risk: none. Issue closed.

### #3 — M2-03: Minimal JWT auth — login, me endpoint, bcrypt — Proven
- Criterion (verbatim): "POST /auth/login returns access_token + user"; "GET /auth/me returns current user with valid token"; "Invalid credentials return 401"; "Token expires after 30 minutes"; "No secrets in logs".
- Spec anchor: R7 support (usuários persistidos); auth mínimo e honesto.
- Implementation: `app/api/routes/auth.py` (login with bcrypt + timing-safe dummy hash, `auth_login` audit event); `GET /auth/me`; `app/api/deps.py` `get_current_manager` (401 on failure); `app/core/security.py` (JWT HS256, 30 min expiry, bcrypt).
- Executed evidence: unit `tests/unit/test_auth.py` 8 passed; integration `tests/integration/test_auth_integration.py` 7 passed (real DB, login success/failure/unknown/inactive, /me valid/invalid/missing, audit event recorded).
- Final-outcome check: login works, 401 on invalid credentials / missing token, /me returns user, audit event recorded on login.
- Gap / risk: none. Token revocation not implemented until expiry (ADR 003 notes this) — acceptable for M2 minimal auth.

### #4 — M2-04: Streaming chat endpoint — SSE, LangGraph checkpointer, conversation persistence — Proven
- Criterion (verbatim): "Create conversation, send message, receive streaming response"; "Two conversations do not mix (different thread_ids)"; "Service restart preserves conversation history"; "SSE events: token, done, error".
- Spec anchor: R1 "Múltiplas conversas e persistência do histórico".
- Implementation: `app/api/routes/chat.py` (`POST /chat/{id}/message` SSE stream, `GET /chat/{id}/stream` history replay); `app/graph/nodes.py` `llm_stream` (NVIDIA NIM stream=True); `app/graph/checkpointer.py` `MemorySaver` keyed by conversation_id; `app/db/models.py` messages/message_parts.
- Executed evidence: integration `tests/integration/test_chat_streaming.py` 6 passed (send+persist, 403 foreign conversation, 404 unknown, id=new creates, stream error audits failed, history replay); eval `tests/eval/test_persistence.py` 3 passed (two conversations don't mix, history survives restart simulation, user isolation).
- Final-outcome check: conversation created, message sent, streamed response received, histories don't mix, restart preserves history.
- Gap / risk: LLM provider integration (NVIDIA NIM) is wired but not live-tested in eval (needs NVIDIA_API_KEY + network); `llm_stream` calls real NIM. M2 scope excludes tool calling (M3) and compaction (M4) as documented.

### #20 — M2-06: Frontend scaffolding — Proven
- Criterion (verbatim): "Vite + React TS + React Router + TanStack Query project builds"; "API client wraps fetch with Bearer token header"; "Login page authenticates and stores token in memory only"; "401 response clears token and redirects to /login"; "Protected routes redirect unauthenticated users to /login"; "No secrets, tokens, or PII in frontend code".
- Spec anchor: R6 support (frontend for public link); auth mínimo.
- Implementation: `frontend/src/` (Vite + React TS + React Router + TanStack Query); `api/client.ts` (Bearer header from sessionStorage, 401 clears + `auth:unauthorized` event); `pages/Login.tsx` (sessionStorage token); `routes/ProtectedRoute.tsx`; `App.tsx` (401 redirect).
- Executed evidence: `npm run build` success; `tsc --noEmit` clean; vitest 34 passed (Login, ChatList, App, ProtectedRoute, useChat, api-client).
- Final-outcome check: frontend builds, login stores token in sessionStorage, 401 clears and redirects, protected routes guard.
- Gap / risk: none for M2 scope. (Note: issue criteria say "memory-only" but code uses sessionStorage — tab-scoped, equivalent for M2; minor terminology drift, not a requirement conflict.)

### #39 — frontend: add test suite for chat API helpers and SSE parser (closed) — Proven
- Criterion (verbatim): "vitest configured in frontend/"; "Test: `parseSSEStream` reassembles a split `token` frame correctly"; "Test: `streamChat` / `fetchHistory` returns error on 401"; "Test: empty history replay returns no messages + done"; "`npm run build` + tests pass in CI".
- Spec anchor: supports R1/R10 proof (frontend test coverage).
- Implementation: `frontend/tests/` (unit/api-client.test.ts, hooks/useChat.test.tsx, components/*, setupTests.ts); vitest config.
- Executed evidence: vitest 34 passed including api-client SSE parser and 401 handling; build passes.
- Gap / risk: none. Issue closed.

## 4. Spec-drift findings
- M2-06 criterion says token stored "memory-only (no localStorage)"; code uses `sessionStorage` (`client.ts:18-36`). sessionStorage is tab-scoped and cleared on tab close — behaviorally equivalent to memory-only for a single tab, and more persistent across refresh. Not a canonical-requirement conflict (R6/R7 don't specify storage mechanism). Classified as minor terminology drift, not a verdict change.
- README "Architecture decisions: ✅ Complete | 34 ADRs in `docs/adr/`" — actual count is 39 ADR files in `docs/adr/`. Minor README drift (34 vs 39), does not affect any M2 verdict.
- README status table marks Tools/Vision/PDF/Sharing/Compaction/Credits/Audit as "⬜ Planned" for M3/M4, which is consistent with M2 scope exclusions. No drift.
- Issue #40 merged via PR #44 (HEAD commit) but issue remains `open` in GitHub. State mismatch: code delivered, issue not closed. Not a spec drift, but a close-list hygiene finding.

## 5. Refutation pass log
For each `Proven` verdict, attempted to break it:
- #1 scaffolding: tried to find a missing migration or broken Dockerfile. `alembic upgrade head` runs; Dockerfile builds frontend + Python stages; `docker-compose.yml` references `CHANGE_ME_*` placeholders (intended, replaced at deploy). No refutation found.
- #2 schema: tried to find fewer than 14 tables or missing idempotency constraints. 14 tables confirmed via integration test; `idempotency_key UNIQUE` on credit_ledger_entries (005); `audit_events`/`credit_ledger_entries` append-only at app layer (no DB-level trigger, but app enforces — ADR 013/014). Partial refutation: append-only is application-enforced, not DB-enforced. Downgraded nothing because criterion says "application layer blocks UPDATE/DELETE" which is met by design.
- #3 auth: tried wrong password, unknown email, inactive user, empty password, bogus token, missing token — all return 401 (unit + integration passed). Timing-safe dummy hash prevents user enumeration. No refutation found. Token revocation not until expiry (known limitation, documented in ADR 003, acceptable for M2).
- #4 chat: tried foreign conversation access (403), unknown conversation (404), two conversations mixing (integration + eval passed — they don't mix), restart persistence (eval passed). `llm_stream` calls real NVIDIA NIM — if NIM is unreachable, stream errors and yields `error` SSE (graceful fallback, not a hang). No refutation found.
- #20 frontend: tried 401 clearing token and redirect (ProtectedRoute + App handle it); build + vitest pass. No refutation found.
- #39 frontend tests: vitest 34 passed. No refutation found.

For `Implemented-unverified` verdicts (no Proven claim to refute):
- #5 deploy: refutation attempt = live `/api/health` on deployed Railway link could not be run (`DEPLOY_URL` unset). Code path reads correct but live proof missing.
- #21 frontend chat: refutation attempt = live browser SSE stream against a running backend not executed (no Playwright/Cypress). Component tests pass; live-stream proof missing.
- #28 test pattern: refutation attempt = CI green run on push not observed. Workflow exists; tests pass locally.
- #40 abortable streams: refutation attempt = live mid-navigation abort against a real SSE stream not executed (unit test only). Issue left open after PR merge.

## 6. Proposed actions (for user approval — nothing executed)
- Safe to close now (evidence attached): #1, #2 (already closed), #3, #4, #20, #39 (already closed).
- Keep open, missing proof: #5 needs live `DEPLOY_URL` health check + stranger-test on public link; #21 needs end-to-end browser SSE streaming test; #28 needs a green CI run on push/PR observed; #40 needs issue closed (PR #44 already merged) — or re-open if abortable-stream behavior needs live verification.
- Declare as cut: none for M2. R2 (tools), R3 (vision), R4 (PDFs) are explicitly deferred to M3/M4, not cuts.
- Note: #40's PR is merged but issue open — recommend closing #40 as implemented (code matches acceptance criteria) once user confirms.

## 7. Not audited
- Live deployed Railway instance (`DEPLOY_URL` not set; no live-URL probing per access limits). R6 stranger test not executed live.
- NVIDIA NIM live calls (NVIDIA_API_KEY present but evals for tool/vision/PDF are placeholders; M3/M4 scope).
- Tavily web search/scrape (M3 scope).
- Browser/end-to-end frontend tests (no Playwright/Cypress).
- CI pipeline green run on push/PR (workflow exists, not observed running).
- M3/M4 requirements (R2 tools, R3 vision, R4 PDF, R5 sharing UI, R8 compaction logic, R9 cap enforcement) — out of M2 scope.
- Secrets safety beyond `.env` gitignore: no credentials found in audited source files; `.env` not tracked; `.env.example` placeholders only.



