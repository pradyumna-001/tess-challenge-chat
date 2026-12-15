# ADR 031: CI Pipeline — GitHub Actions + pytest + testcontainers

## Status
Accepted (2026-12-15)

## Context
Tess challenge requires reproducible proof that each mandatory requirement works. CI pipeline must run evals automatically on push/PR so "it works on my machine" is never acceptable. finAgent uses pytest + pytest-asyncio + testcontainers[postgres] with conftest.py (416 lines) for test DB seeding.

CI options:
1. **GitHub Actions** — pytest + testcontainers[postgres] on push/PR; Docker build test for deploy proof; free for public repos; matches finAgent test pattern
2. **GitLab CI** — same benefits as A; different platform than finAgent; learning curve
3. **No CI pipeline** — manual testing only; zero setup; no reproducibility; "works on my machine" risk

## Decision
Use **GitHub Actions** with pytest + testcontainers[postgres]:

- **Trigger**: push/PR to main
- **Jobs**:
  - `test`: install deps, start PostgreSQL via testcontainers, run `pytest tests/eval/`
  - `build`: Docker build test (verify single container builds per ADR 018)
  - `deploy-preview`: optional deploy to preview environment (if time permits)
- **Test suite**: `tests/eval/` — one test file per mandatory requirement (persistence, tool happy/sad, vision, PDF, sharing, compaction, credits, audit, deploy, cost/latency)
- **Fixtures**: test DB seeded per test (finAgent `tests/conftest.py` pattern)
- **Secrets**: NVIDIA_API_KEY, TAVILY_API_KEY as GitHub secrets (never in repo)

## Rationale
- **Source**: AI Engineering caps. 3–4 (evaluation methodology, pipeline of evaluation); CLAUDE.md §7 (evals mínimos); finAgent `tests/` (pytest + pytest-asyncio + testcontainers[postgres]); Release It! (CI/CD stability)
- GitHub Actions is free for public repos, matches finAgent's test stack, and integrates with the repo
- testcontainers[postgres] gives isolated, per-test database (no production data)
- Docker build test verifies the deploy container works (ADR 018)

## Consequences

### Positive
- Reproducible eval suite on every push/PR
- Docker build test proves deploy container works
- Matches finAgent's proven test pattern (pytest + testcontainers)
- Free for public repos; no additional infra cost

### Negative
- GitHub Actions config to maintain
- Docker-in-GitHub-Actions can be slow; may need caching
- NVIDIA API calls in CI consume credits (track in credit ledger)

## Options Considered

### Option A: GitHub Actions + pytest + testcontainers (Chosen)
**Pros**: Reproducible evals; matches finAgent; free; Docker build test  
**Cons**: Config maintenance; CI minutes; API credit consumption

### Option B: GitLab CI
**Pros**: Same benefits as A  
**Cons**: Different platform; learning curve; not finAgent's stack

### Option C: No CI pipeline
**Pros**: Zero setup; fastest now  
**Cons**: No reproducibility; "works on my machine" risk; evaluator can't verify evals

## Compliance
- [ ] `.github/workflows/ci.yml` with test + build jobs
- [ ] `tests/eval/` with one test file per mandatory requirement
- [ ] testcontainers[postgres] for isolated test DB
- [ ] `pytest tests/eval/` runs on push/PR
- [ ] Docker build test verifies container builds
- [ ] API keys as GitHub secrets (never in repo)
- [ ] CI failure blocks merge (evals must pass)

## Notes
- **Cut if short on time**: reduce eval suite to critical path (persistence, tool happy/sad, compaction, credits, audit, deploy)
- **Never cut**: CI pipeline exists; evals run on every push; Docker build test
- **Related**: ADR 007 (evaluation strategy), ADR 018 (deploy platform), ADR 019 (database), ADR 027 (schema)

## References
- AI Engineering (Chip Huyen) cap. 3 (Evaluation Methodology)
- AI Engineering (Chip Huyen) cap. 4 (Evaluate AI Systems)
- CLAUDE.md §7 (Evals mínimos antes de declarar pronto)
- finAgent `tests/` (pytest + pytest-asyncio + testcontainers[postgres]); `tests/conftest.py`
