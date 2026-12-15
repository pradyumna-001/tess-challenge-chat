# ADR 024: Eval/Test Harness — pytest + Structured Eval Framework

## Status
Accepted (2026-12-15)

## Context
Tess challenge requires reproducible proof that each mandatory requirement works: persistence, tools (happy/sad path), vision, PDFs, sharing, compaction, credits, audit, deploy. "It runs" is not sufficient — eval must fail if the mental model is wrong. AI Engineering caps. 3–4 define evaluation beyond simple accuracy: AI-as-judge, correlation with humans, cost/latency as quality criteria.

Eval harness options:
1. **pytest + custom probe scripts** — simple, Python-native, matches finAgent test pattern; each probe is a test function; manual test running; no built-in AI-as-judge
2. **pytest + structured eval framework (langchain-evaluate / ragas)** — structured eval framework, built-in metrics, AI-as-judge support; more dependencies; learning curve
3. **Custom harness script (single Python file)** — maximum control, tailored to Trilha's probes, no extra deps; must build everything from scratch

## Decision
Use **pytest + structured eval framework** (langchain-evaluate or ragas) for organized, reproducible evals with built-in metrics and AI-as-judge support, matching finAgent's `tests/` pattern (pytest + pytest-asyncio).

- **Test structure**: `tests/eval/` — one test file per mandatory requirement (test_persistence.py, test_tool_happy.py, test_tool_sad.py, test_vision.py, test_pdf.py, test_sharing.py, test_compaction.py, test_credits.py, test_audit.py, test_deploy.py)
- **AI-as-judge**: LLM-as-judge for open-ended answer quality (citation presence, hallucination, helpfulness)
- **Fixtures**: test DB seeded per test (finAgent `tests/conftest.py` pattern with testcontainers[postgres])
- **Metrics per test**: pass/fail, latency, tokens/cost, source cited, error type
- **Results feed README/video** — every claim backed by an eval result

## Rationale
- **Source**: AI Engineering cap. 3 (Evaluation Methodology — open-ended outputs, AI-as-judge, human correlation), cap. 4 (Evaluate AI Systems — criteria, model selection, cost/latency as quality); CLAUDE.md §7 (evals mínimos); finAgent `tests/` (unit + integration, pytest + pytest-asyncio, testcontainers[postgres], conftest.py with test DB seeding)
- Structured eval framework gives built-in metrics and AI-as-judge without building from scratch
- pytest matches finAgent's proven test pattern
- Per-requirement test files make failures specific and debuggable

## Consequences

### Positive
- Reproducible proof for each mandatory requirement
- Built-in metrics and AI-as-judge (no custom judge to build)
- Test failures pinpoint exactly which requirement is broken
- Results directly feed README and video claims

### Negative
- Additional dependencies (langchain-evaluate or ragas)
- Learning curve for eval framework API
- AI-as-judge adds LLM calls (cost tracked in credit ledger — ADR 013)

## Options Considered

### Option A: pytest + custom probe scripts
**Pros**: Simple, no extra deps, matches finAgent exactly  
**Cons**: No built-in AI-as-judge; must build metrics from scratch

### Option B: pytest + structured eval framework (Chosen)
**Pros**: Built-in metrics, AI-as-judge, structured reporting  
**Cons**: Extra dependencies; learning curve

### Option C: Custom harness script (single file)
**Pros**: Maximum control, tailored to Trilha  
**Cons**: Build everything from scratch; no reusability; more maintenance

## Compliance
- [ ] `tests/eval/` directory with one test file per mandatory requirement
- [ ] Each test has pass/fail + metrics (latency, tokens/cost, source cited, error)
- [ ] AI-as-judge for open-ended answer quality
- [ ] Test DB seeded per test (isolated, no production data)
- [ ] Eval results recorded and feed README/video claims
- [ ] No secrets/PII in test data or results

## Notes
- **Cut if short on time**: reduce to critical path tests (persistence, tool happy/sad, compaction, credits, audit, deploy); keep pytest structure
- **Never cut**: eval for persistence, tools, compaction, credits, audit, deploy
- **Related**: ADR 007 (evaluation strategy), ADR 005 (compaction probes), ADR 008 (credit metrics), ADR 014 (audit reconstruction)

## References
- AI Engineering (Chip Huyen) cap. 3 (Evaluation Methodology)
- AI Engineering (Chip Huyen) cap. 4 (Evaluate AI Systems)
- CLAUDE.md §7 (Evals mínimos antes de declarar pronto)
- finAgent `tests/` (pytest + pytest-asyncio, testcontainers[postgres], conftest.py)
