# ADR 008: Inference & Cost — Per-Task Model Selection, Real Credit Ledger

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires a general credit/token cap with real consumption accounting — not a UI-only number. The cap must block or degrade when exhausted, emit `credit_cap_reached`, and record real usage per call. AI Engineering cap. 9 treats cost/latency as quality criteria, not afterthoughts. DDIA cap. 7 (transactions) gives the ledger invariant: no double charge, no call without balance.

Credit/cost options:
1. **Single model for all turns, estimated tokens** — simple but wasteful; cap is a fake UI number if tokens are estimated
2. **Per-task model selection, real usage from provider** — route simple turns to cheaper model, complex to VLM; real `usage` per call; cap enforced with reserve/settle
3. **Per-task model selection, estimated tokens** — better routing but cap still unverifiable

## Decision
Use **per-task model selection with real credit ledger**:

- **Model routing**: simple conversational turns → cheaper/faster model; complex reasoning/tool/vision turns → `nemotron-3.5-super-vl-120b-a12b` (primary VLM)
- **Real usage**: record `prompt_tokens`/`completion_tokens`/`total_tokens` from provider `usage` per call (no estimation — ADR 002 verified real usage)
- **Credit ledger**: `reserve` before call (check balance), `settle` after call (deduct actual), emit `credit_reserved`/`credit_settled`; on cap exhaustion: block or degrade with `credit_cap_reached` event
- **Invariants** (DDIA cap. 7 transactions): no double charge, no call without balance, atomic reserve+settle per turn
- **Accounting**: per user, per conversation, per model, per tool when applicable

## Rationale
- **Source**: AI Engineering cap. 9 (Inference Optimization — latency, throughput, cache, cost per token as quality criteria); DDIA cap. 7 (Transactions — invariants, atomicity, ledger of credits); LLMOps (cost control, governance)
- Cap. 9: cost/latency are quality criteria, not afterthoughts
- DDIA cap. 7: credit ledger is a transactional invariant — atomicity prevents double-charge

## Consequences

### Positive
- Real, verifiable credit accounting (provider `usage`, not estimates)
- Cap blocks/degrades with clear message and audit event
- Model routing optimizes cost for simple turns

### Negative
- Routing logic adds complexity
- Reserve/settle requires atomicity care (DDIA cap. 7)

## Options Considered

### Option A: Single model, estimated tokens
**Pros**: Simplest  
**Cons**: Cap is fake UI number; violates mandatory requirement

### Option B: Per-task model, estimated tokens
**Pros**: Cost routing  
**Cons**: Cap still unverifiable without real `usage`

### Option C: Per-task model + real credit ledger (Chosen)
**Pros**: Real usage, enforced cap, cost routing  
**Cons**: More implementation complexity

## Compliance
- [ ] Credit ledger table: user_id, conversation_id, model, tool, tokens_in, tokens_out, credits, status, created_at
- [ ] `credit_reserved` before call, `credit_settled` after, `credit_cap_reached` on exhaustion
- [ ] Cap blocks new calls when balance exhausted (not just UI display)
- [ ] No double charge: atomic reserve+settle per turn
- [ ] Usage from provider `usage` field, never estimated

## Notes
- **Cut if short on time**: single model for all turns (skip routing); keep real credit ledger and cap enforcement
- **Never cut**: real usage accounting, cap enforcement, `credit_cap_reached` event
- **Related**: ADR 002 (LLM provider returns real usage), ADR 009 (audit events)

## References
- AI Engineering (Chip Huyen) cap. 9 (Inference Optimization)
- DDIA (Kleppmann) cap. 7 (Transactions)
- LLMOps (Abi Aryan) — cost control, governance
- CLAUDE.md §6 (Guardrails — Créditos/tokens)
