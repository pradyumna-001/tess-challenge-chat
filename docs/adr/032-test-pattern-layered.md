# ADR 032: Test Pattern — Layered Unit / Integration / Eval

## Status
Accepted (2026-12-15)

## Context
Tess challenge requires reproducible proof that each mandatory requirement works. Tests must cover unit logic, integration with the database and external services, and end-to-end evals per requirement. finAgent uses pytest + pytest-asyncio + testcontainers[postgres] with conftest.py (416 lines) for test DB seeding.

Test pattern options:
1. **Flat structure** (`tests/test_*.py`) — all tests in one directory, factory_boy for data, mock LLM for unit tests; simple but grows unwieldy
2. **Layered structure** (`tests/unit/`, `tests/integration/`, `tests/eval/`) — separated by concern, testcontainers for integration/eval, mocks for unit; clearer organization, matches ADR 024 eval map
3. **Eval only** (`tests/eval/` only) — minimal, fastest to start; no unit or regression coverage for logic

## Decision
Use **layered test structure**:

- `tests/unit/` — isolated logic (tool math, credit calculations, prompt parsing, schema validation); no database; LLM calls mocked
- `tests/integration/` — DB + app interactions (Alembic migrations, auth flow, chat streaming, tool calls); testcontainers[postgres] for isolated DB; LLM calls mocked
- `tests/eval/` — one test file per mandatory requirement (ADR 024): persistence, tool happy/sad, vision, PDF, sharing, compaction, credits, audit, deploy, cost/latency; testcontainers[postgres]; real LLM calls (tracked in credit ledger)
- `tests/conftest.py` — shared fixtures: test DB seeding, FastAPI TestClient, auth fixtures (finAgent pattern)

**Test runner:** pytest + pytest-asyncio

**CI:** `pytest tests/` on push/PR (ADR 031)

## Rationale
- **Source:** AI Engineering cap. 3–4 (Evaluation Methodology, Evaluate AI Systems); CLAUDE.md §7 (evals mínimos); finAgent `tests/` (pytest + pytest-asyncio + testcontainers[postgres], conftest.py); ADR 024 (eval harness); ADR 031 (CI pipeline)
- Layered structure matches the eval map in ADR 024 — one test file per mandatory requirement in `tests/eval/`
- testcontainers[postgres] gives isolated, per-test database (no production data, no shared state)
- Mocking LLM in unit/integration tests avoids consuming credits and avoids network dependency in CI
- Real LLM calls in eval tests verify actual provider behavior (verified in scripts/test_nvidia_provider.py)

## Consequences

### Positive
- Clear separation of concerns — unit tests are fast, integration tests catch DB bugs, eval tests prove requirements
- testcontainers[postgres] isolates tests from each other and from production data
- Mocked LLM in CI avoids credit consumption and network failures
- Real LLM calls in eval tests prove the mandatory requirements actually work

### Negative
- More directories and files to maintain
- testcontainers adds startup time to integration/eval tests
- Real LLM calls in eval consume credits (tracked in credit ledger)

## Options Considered

### Option A: Flat structure (tests/test_*.py)
**Pros:** Simple, fewer directories  
**Cons:** Grows unwieldy; no clear separation of unit vs integration vs eval

### Option B: Layered structure (Chosen)
**Pros:** Clear separation; testcontainers isolation; matches ADR 024 eval map  
**Cons:** More directories; testcontainers overhead

### Option C: Eval only
**Pros:** Fastest to start; minimal code  
**Cons:** No unit/regression coverage; regressions in logic won't be caught early

## Compliance
- [ ] `tests/conftest.py` — shared fixtures (test DB, TestClient, auth)
- [ ] `tests/unit/` — one test file per logical unit (calculator, datetime, credit math, schema validation)
- [ ] `tests/integration/` — one test file per integration concern (migrations, auth, chat streaming, tool calls)
- [ ] `tests/eval/` — one test file per mandatory requirement (ADR 024)
- [ ] LLM calls mocked in unit/integration tests
- [ ] Real LLM calls in eval tests (tracked in credit ledger)
- [ ] `pytest tests/` passes on push/PR (CI, ADR 031)

## Notes
- **Cut if short on time**: reduce eval suite to critical path (persistence, tool happy/sad, compaction, credits, audit, deploy)
- **Never cut**: eval for persistence, tools, compaction, credits, audit, deploy
- **Related**: ADR 024 (eval harness), ADR 031 (CI pipeline), ADR 027 (database schema)
- **Test data**: use factory functions or fixtures; no hardcoded PII in test data

## References
- AI Engineering (Chip Huyen) cap. 3 (Evaluation Methodology)
- AI Engineering (Chip Huyen) cap. 4 (Evaluate AI Systems)
- CLAUDE.md §7 (Evals mínimos antes de declarar pronto)
- ADR 024 (Evaluation — Offline Probes + Online, AI-as-Judge, Per-Requirement Probes)
- ADR 031 (CI Pipeline — GitHub Actions + pytest + testcontainers)
- finAgent `tests/` (pytest + pytest-asyncio + testcontainers[postgres]); `tests/conftest.py`
