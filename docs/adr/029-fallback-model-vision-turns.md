# ADR 029: Fallback Model for Vision Turns — NIM VLM + Degrade Gracefully

## Status
Accepted (2026-12-15)

## Context
Tess challenge requires vision/images work reliably; if primary VLM fails, image turns degrade gracefully without breaking chat. ADR 002 established `nvidia/nemotron-3.5-super-vl-120b-a12b` as primary VLM (confirmed vision + tool calling + real usage via scripts/test_nvidia_provider.py). `nemotron-3-ultra-550b-a55b` is text-only and cannot serve as fallback for image turns.

Fallback model options:
1. **Another NIM VLM as fallback** (e.g., `nvidia/nemotron-3.5-lightning-30b-a3b`) — image turns still work if primary fails; same provider, same SDK; must verify vision + tool calling
2. **Degrade gracefully: strip images, fall back to text-only model** — chat continues for text turns; images rejected with honest message; image turns fail when primary is down
3. **No fallback for vision turns** — simplest; if primary VLM is down, vision completely unavailable

## Decision
Use **Option A: another NIM VLM as fallback, with Option B as safety net**:

- **Primary**: `nvidia/nemotron-3.5-super-vl-120b-a12b` (verified VLM + tool calling + real usage)
- **Fallback candidate**: `nvidia/nemotron-3.5-lightning-30b-a3b` — another Nemotron 3.5 model from the same provider; **needs verification** for vision + tool calling via probe
- **If fallback verification fails**: degrade to Option B — strip images from turn, fall back to text-only model (`nemotron-3-ultra-550b-a55b`), return honest message "image analysis temporarily unavailable"
- **Fallback logic**: matches finAgent `summarize()` pattern — try primary, on `(APIConnectionError, APITimeoutError, RateLimitError)` try fallback
- **Vision turns only**: fallback applies to turns containing `image_url`; text-only turns can use `nemotron-3-ultra-550b-a55b` as fallback
- **Audit**: `model_fallback_used` event with primary → fallback model transition

## Rationale
- **Source**: ADR 002 (NVIDIA NIM + nemotron-3.5-super-vl-120b-a12b; nemotron-3-ultra-550b-a55b is text-only); AI Engineering cap. 6 (agent failure modes — tools timeout, return garbage, provider errors); Release It! (fallbacks, circuit breakers); finAgent `app/services/llm.py:36-48` (primary + fallback on infra errors)
- Same provider (NVIDIA NIM) = same SDK, same env config, same API key
- Vision turns need a VLM fallback — `nemotron-3-ultra-550b-a55b` cannot serve this role (text-only)
- Degrade gracefully safety net ensures chat never breaks for image uploads

## Consequences

### Positive
- Image turns continue working if primary VLM fails
- Same provider, same SDK — minimal integration complexity
- Graceful degradation safety net prevents total vision failure
- Audit event tracks fallback usage for observability

### Negative
- Fallback model (`nvidia/nemotron-3.5-lightning-30b-a3b`) needs verification for vision + tool calling
- If both primary and fallback fail, image turns degrade to text-only (user loses vision temporarily)
- Additional model config to manage

## Options Considered

### Option A: Another NIM VLM as fallback (Chosen, with safety net)
**Pros**: Image turns work if primary fails; same provider/SDK; graceful degradation  
**Cons**: Fallback model needs verification; additional config

### Option B: Degrade gracefully (strip images, text-only fallback)
**Pros**: Chat continues for text; honest message to user  
**Cons**: Image turns fail when primary is down; no vision capability

### Option C: No fallback for vision turns
**Pros**: Simplest; no extra model config  
**Cons**: If primary VLM down, vision completely unavailable; chat breaks for image uploads

## Compliance
- [ ] Primary model: `nvidia/nemotron-3.5-super-vl-120b-a12b` (verified VLM + tool calling)
- [ ] Fallback candidate: `nvidia/nemotron-3.5-lightning-30b-a3b` (needs verification probe)
- [ ] Fallback logic: try primary, on infra error try fallback (finAgent pattern)
- [ ] Vision turns: fallback must be VLM-capable; text turns can use text-only fallback
- [ ] `model_fallback_used` audit event with primary → fallback transition
- [ ] If fallback fails: strip images, honest message, chat continues

## Notes
- **Cut if short on time**: skip fallback verification; use Option B (degrade gracefully) only
- **Never cut**: vision turns must not crash the chat; honest degradation message; audit fallback usage
- **Related**: ADR 002 (LLM provider), ADR 006 (tool contract timeout), ADR 020 (streaming)

## References
- scripts/check_nvidia_models.py (verified model availability on NVIDIA NIM)
- scripts/test_nvidia_provider.py (verified primary model VLM + tool calling + usage)
- ADR 002 (NVIDIA NIM + nemotron-3.5-super-vl-120b-a12b)
- finAgent `app/services/llm.py:36-48` (primary + fallback pattern)
- Release It! (Nygard) — fallbacks, circuit breakers
