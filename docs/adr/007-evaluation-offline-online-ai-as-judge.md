# ADR 007: Evaluation — Offline Probes + Online, AI-as-Judge, Per-Requirement Probes

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires proof that each mandatory requirement works: persistence, tools, vision, PDFs, sharing, compaction, credits, audit, deploy. "It runs" is not sufficient proof — evaluation must fail if the mental model is wrong. AI Engineering caps. 3–4 define evaluation beyond simple accuracy: AI-as-judge, correlation with humans, cost/latency as quality criteria.

Evaluation options:
1. **Manual testing only** — click through the app; not reproducible, no record
2. **Accuracy-only metric** — % correct answers; misses cost, latency, citation, error handling
3. **Offline probes + online + AI-as-judge** — scripted probes per requirement, AI-as-judge for open-ended quality, latency/tokens/cost per turn recorded

## Decision
Use **offline probes + online evaluation + AI-as-judge**:

- **Offline probes** (4–10 lines each, scripted): one per mandatory requirement — tool happy path, tool sad path (dead URL/timeout/huge page), vision, PDF page provenance, compaction continuation, cap block, share create/view/revoke, audit reconstruction
- **Online evaluation**: public link tested end-to-end in anonymous window (stranger test)
- **AI-as-judge**: judge open-ended answers for citation presence, hallucination, helpfulness
- **Metrics per turn**: latency, input/output tokens, cost, tool calls, errors
- **Eval results feed the video and README** — every claim in the video is backed by an eval result

## Rationale
- **Source**: AI Engineering cap. 3 (Evaluation Methodology — open-ended outputs, AI-as-judge, human correlation); AI Engineering cap. 4 (Evaluate AI Systems — criteria, model selection, cost/latency as quality); DDIA cap. 10–11 (batch/stream processing for evaluation aggregation)
- Cap. 3–4: eval must go beyond accuracy — cost/latency are quality criteria
- Probes that fail if the mental model is wrong (verification ladder step 2)

## Consequences

### Positive
- Reproducible proof for each mandatory requirement
- Video claims backed by eval results, not hand-waving
- Cost/latency measured per turn (supports ADR 008 credit ledger)

### Negative
- Eval suite requires maintenance as features change
- AI-as-judge adds LLM calls (cost tracked in credit ledger)

## Options Considered

### Option A: Manual testing only
**Pros**: Zero code  
**Cons**: Not reproducible; "works on my machine" is not proof

### Option B: Accuracy-only metric
**Pros**: Simple number  
**Cons**: Misses citation, latency, cost, error handling — key evaluator criteria

### Option C: Offline probes + online + AI-as-judge (Chosen)
**Pros**: Covers all mandatory requirements; measurable; video-ready  
**Cons**: More upfront work

## Compliance
- [ ] One scripted probe per mandatory requirement (CLAUDE.md §7 evals mínimos)
- [ ] Eval results recorded with pass/fail + metrics
- [ ] Public link tested in anonymous window (stranger test)
- [ ] AI-as-judge for open-ended answer quality

## Notes
- **Cut if short on time**: reduce probe count to the critical path (tool happy/sad, compaction, cap block, share revoke)
- **Never cut**: eval for persistence, tools, compaction, credits, audit, deploy
- **Related**: ADR 005 (compaction probes), ADR 008 (credit metrics), ADR 009 (audit reconstruction)

## References
- AI Engineering (Chip Huyen) cap. 3 (Evaluation Methodology)
- AI Engineering (Chip Huyen) cap. 4 (Evaluate AI Systems)
- CLAUDE.md §7 (Evals mínimos antes de declarar pronto)
- templates-agentes-desafio-tess.md (Relatório de eval)
