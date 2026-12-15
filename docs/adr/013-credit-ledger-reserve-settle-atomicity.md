# ADR 013: Credit Ledger — Reserve/Settle Atomicity, No Double Charge

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires a general credit/token cap with real consumption accounting — not a UI-only number. The cap must block or degrade when exhausted, emit credit_cap_reached, and record real usage per call. credit_ledger_entries is append-only: corrigir é lançar estorno/ajuste, nunca editar o passado. Saldo/cap é derivado do ledger ou mantido transacionalmente com o ledger; nunca é um número solto sem lançamento.

## Decision
credit_accounts (current balance/limit per user/workspace) + credit_ledger_entries (append-only ledger). Reserve before call (check balance), settle after call (deduct actual), emit credit_reserved/credit_settled. On cap exhaustion: block or degrade with credit_cap_reached event. No double charge, no call without balance — atomic reserve+settle per turn (DDIA cap. 7). Accounting per user, per conversation, per model, per tool when applicable.

## Rationale
- **Source**: DDIA cap. 7 (Transactions — invariants, atomicity, ledger of credits); AI Engineering cap. 9 (Inference Optimization — cost per token as quality criteria); LLMOps (cost control, governance); CLAUDE.md §6 (Guardrails — Créditos/tokens)
- DDIA cap. 7: credit ledger is a transactional invariant — atomicity prevents double-charge
- Cap. 9: cost/latency are quality criteria, not afterthoughts

## Consequences

### Positive
- Real, verifiable credit accounting (provider usage, not estimates — ADR 002 verified real usage)
- Cap blocks/degrades with clear message and audit event (not just UI display)
- Model routing optimizes cost for simple turns (ADR 008)
- Atomic reserve+settle prevents double-charge on retry

### Negative
- Routing logic adds complexity
- Reserve/settle requires atomicity care (DDIA cap. 7)

## Options Considered

### Option A: Single model for all turns, estimated tokens
**Pros**: Simplest  
**Cons**: Cap is fake UI number; violates mandatory requirement

### Option B: Per-task model, estimated tokens
**Pros**: Cost routing  
**Cons**: Cap still unverifiable without real usage

### Option C: Per-task model + real credit ledger (Chosen)
**Pros**: Real usage, enforced cap, cost routing  
**Cons**: More implementation complexity

## Compliance
- [ ] credit_accounts table: user_id, balance, limit, updated_at
- [ ] credit_ledger_entries table: user_id, conversation_id, model, tool, tokens_in, tokens_out, credits, status, created_at, idempotency_key
- [ ] credit_reserved before call, credit_settled after, credit_cap_reached on exhaustion
- [ ] Cap blocks new calls when balance exhausted (not just UI display)
- [ ] No double charge: atomic reserve+settle per turn
- [ ] Usage from provider usage field, never estimated

## Notes
- **Cut if short on time**: single model for all turns (skip routing); keep real credit ledger and cap enforcement
- **Never cut**: real usage accounting, cap enforcement, credit_cap_reached event
- **Related**: ADR 002 (LLM provider returns real usage), ADR 009 (audit events), ADR 008 (inference & cost)

## References
- DDIA (Kleppmann) cap. 7 (Transactions)
- AI Engineering (Chip Huyen) cap. 9 (Inference Optimization)
- LLMOps (Abi Aryan) — cost control, governance
- CLAUDE.md §6 (Guardrails — Créditos/tokens)
