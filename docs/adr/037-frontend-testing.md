# ADR 037: Frontend Testing — Vitest + React Testing Library + jsdom

## Status
Accepted (2026-12-15)

## Context
The Trilha frontend (Vite + React TS + React Router + TanStack Query, ADR 026) has no test coverage. GitHub issue #39 (frontend tests) requires a runnable, CI-integrated test suite covering login, chat list, chat view, streaming, ProtectedRoute, API client, and hooks. The M2 plan lists frontend tests as a follow-up to the nucleus; they must be fast, cheap, and not depend on the network or real credentials (no credit consumption).

Options:
1. **Vitest + React Testing Library + user-event + jsdom** — Vite-native runner, TS without a build step, fast, jsdom is the standard DOM for RTL.
2. **Jest + React Testing Library** — mature ecosystem but requires babel/TS config on top of Vite; slower startup; extra dependency.
3. **Co-located `*.test.tsx` next to source** — common in React, but inconsistent with the backend `tests/` layout (unit/integration/eval) in this repo.

## Decision
Use **Vitest + React Testing Library + user-event + jsdom**, tests in `frontend/tests/` (`unit/`, `components/`, `hooks/`), with a separate `frontend-test` CI job.

- `frontend/package.json`: add `vitest`, `@testing-library/react`, `@testing-library/user-event`, `@testing-library/jest-dom`, `jsdom` dev dependencies + `test` script.
- `frontend/vite.config.ts`: `test { environment: "jsdom", globals: true, setupFiles: "./tests/setupTests.ts" }`.
- `frontend/tests/setupTests.ts`: imports `@testing-library/jest-dom`.
- `frontend/tests/unit/` — isolated logic (API client token/401, SSE parsing); `fetch` mocked.
- `frontend/tests/components/` — Login, ChatList, ProtectedRoute, App route guards; `apiClient`/`fetch` mocked.
- `frontend/tests/hooks/` — `useChat` (streaming, done/error, streaming guard); `streamChat` mocked.
- `.github/workflows/ci.yml`: separate `frontend-test` job (`npm ci && npm run test -- --run` in `frontend/`), independent of the backend `pytest tests/` job so a frontend failure doesn't block backend CI and vice versa.
- `parseSSEStream` exported from `src/api/client.ts` for direct unit testing (testability change only, no behavior change).

## Rationale
- **Source**: ADR 026 (frontend stack); ADR 032 (layered unit/integration/eval test pattern); ADR 031 (CI pipeline); CLAUDE.md §7 (tests/evals as proof); CLAUDE.md §8 (frontend tests are polish, must not delay Tue 13h30 tools or Tue 19h governance).
- Vitest is the canonical runner for Vite (esbund-native, no babel config, fast); jsdom is the standard DOM with RTL.
- `frontend/tests/` mirrors backend `tests/` (unit/integration/eval) for one convention across the repo, rather than co-locating `*.test.tsx`.
- Separate CI job keeps frontend and backend feedback independent.
- All external calls mocked (`fetch`, `apiClient`, `streamChat`) — no network, no real credentials, no credit consumption.

## Consequences

### Positive
- Fast, deterministic tests; no network dependency; no credit consumption.
- One test convention across frontend + backend (`tests/` layout).
- CI gives independent, fast feedback on frontend regressions.
- 31 tests across 6 files; `npm run build` still passes.

### Negative
- Extra dev dependencies and config to maintain.
- `parseSSEStream` export is a source change motivated solely by testability.
- Pending-stream mocks (e.g. App test) hang `reader.read()` intentionally — acceptable in tests only.

## Options Considered

### Option A: Vitest + RTL + jsdom (Chosen)
**Pros**: Vite-native, fast, TS-native, standard with RTL, matches repo `tests/` convention  
**Cons**: New dependencies; source change to export `parseSSEStream`

### Option B: Jest + RTL
**Pros**: Mature React ecosystem  
**Cons**: Extra babel/TS config on Vite; slower; another dependency

### Option C: Co-located `*.test.tsx`
**Pros**: Common React convention  
**Cons**: Inconsistent with backend `tests/`; two conventions in one repo

## Compliance
- [ ] `frontend/package.json` has test deps + `test` script
- [ ] `frontend/vite.config.ts` has `test { environment: "jsdom" }`
- [ ] `frontend/tests/setupTests.ts` imports `@testing-library/jest-dom`
- [ ] `frontend/tests/unit/`, `components/`, `hooks/` populated
- [ ] All `fetch`/`apiClient`/`streamChat` calls mocked in tests
- [ ] CI `frontend-test` job added to `.github/workflows/ci.yml`
- [ ] `npm run test -- --run` passes (31 tests)
- [ ] `npm run build` passes

## Notes
- **Related**: ADR 026 (frontend structure), ADR 031 (CI pipeline), ADR 032 (test pattern), issue #39 (frontend tests)
- Decision memos were drafted in `.opencode/plan/issue-39-frontend-tests.md` but `.opencode/` is gitignored; this ADR is the committed record.

## References
- GitHub issue #39 (frontend tests)
- PR #41 (frontend test suite)
- CLAUDE.md §3 (decision memo format), §7 (evals/tests as proof), §8 (milestones and cuts)
