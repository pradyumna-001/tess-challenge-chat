# ADR 043: Conversation Auto-Title (M5-15)

## Status
Proposed (2026-12-16)

## Context
Issue #67 requires auto-generating conversation titles from the first message exchange, similar to ChatGPT/Claude. Currently every conversation shows "Conversa sem título" with a timestamp — the history list is hard to scan.

Requirements:
- 3-6 word title, same language as the conversation, generated from the first exchange
- Provisional title immediately (first ~40 chars, word-boundary truncated)
- LLM-generated title arrives asynchronously after the first reply (never blocks)
- Manual rename never overwritten by generation
- Cost recorded in credit ledger (never free/invisible)
- Failure: provisional title stands, no conversation left untitled
- Audit: `conversation_titled`, `conversation_renamed`

## Decision
Generate conversation titles using `nvidia/nemotron-3.5-lightning-30b-a3b` (configured as `NVIDIA_TITLE_MODEL`), a cheap text-only NIM model.

Flow:
1. `POST /chat/{id}/message` with `conversation_id="new"` → creates conversation with `title_source="provisional"` and title = first ~40 chars of user message
2. After assistant reply completes → FastAPI `BackgroundTasks` schedules `apply_title_after_first_reply(...)`; the title job uses a fresh database session so it does not rely on the request session
3. On success → `conversation.title` updated, `title_source="generated"`, `title_model` set, credit ledger entry + `conversation_titled` audit event
4. On failure → provisional title kept, `conversation_titled` with `status="failed"`
5. `PATCH /conversations/{id}/title` → manual rename, `title_source="manual"` (immutable — service layer skips generation for manual titles)

## Rationale
- **Model choice**: `nemotron-3.5-lightning-30b-a3b` is text-only, cheap, fast — ideal for title generation. The VLM primary model would be overkill and costlier (ADR 002, AI Engineering cap. 9).
- **Async generation**: Never blocks first-reply latency. FastAPI `BackgroundTasks` keeps a strong reference to the job and, unlike a bare fire-and-forget task, works reliably with the application lifecycle.
- **Provisional title**: Guarantees no conversation is ever "sem título" (issue #67 failure path).
- **Manual title immutability**: `title_source="manual"` is checked in `_run_title_flow` before generation.
- **Credit ledger**: Small fixed cost (1 cent), recorded via `CreditLedgerEntry` + `credit_settled` audit event (ADR 008).

## Consequences

### Positive
- List of conversations is scannable (titles instead of timestamps)
- No first-reply latency impact (async)
- Cost is real and auditable (not a fake UI number)
- Manual titles are respected forever

### Negative
- Provisional title may be suboptimal until generated title arrives
- Small additional cost per conversation (~$0.01)
- Background task may not complete if the process crashes (acceptable — provisional title stands)

## Options Considered

### Option A: `nemotron-3.5-lightning-30b-a3b` for titling (Chosen)
**Pros**: Cheap, fast, text-only (titles are text), reliable  
**Cons**: Titles are simple (no creativity)

### Option B: Primary VLM model (`nemotron-3.5-super-vl-120b-a12b`)
**Pros**: More capable titles  
**Cons**: Costlier, higher latency, overkill for 3-6 word titles

### Option C: No LLM, only provisional truncation
**Pros**: Zero cost, zero latency  
**Cons**: Titles are just truncated user messages, not descriptive

## Verification
- `tests/unit/test_title_service.py`: 11 unit tests covering all paths
- `tests/unit/test_conversation_titles.py`: 7 route-level tests
- Existing `tests/unit/test_conversations.py` and `test_conversations_create.py` updated for `title_source`

## References
- Issue #67: https://github.com/pradyumna-001/tess-challenge-chat/issues/67
- ADR 002: LLM Provider — NVIDIA NIM
- ADR 008: Inference Cost — Per-Task Model Selection, Real Credit Ledger
- CLAUDE.md §6 (Guardrails — Créditos/tokens)
- AI Engineering (Chip Huyen) cap. 9 (Inference Optimization)
- DDIA (Kleppmann) cap. 7 (Transactions)