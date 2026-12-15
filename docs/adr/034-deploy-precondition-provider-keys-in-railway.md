# ADR 034: M2-05 Deploy Precondition — Provider API Keys in Railway Before Health-Check Proof

## Status
Accepted (2026-12-15)

## Context
ADR 030 (deep health check) requires `GET /health` to check PostgreSQL, Redis, NVIDIA NIM provider, and tool endpoints, returning 503 if any dependency is unreachable. Option A (strict deep health, aligned with ADR 030) means `/health` returns 503 until `NVIDIA_API_KEY` and `TAVILY_API_KEY` are configured in the Railway environment. M2-05 acceptance criteria require `/health` returns 200 with all dependencies ok and the public link works in an anonymous window.

The question: when must provider keys be configured in Railway relative to the M2-05 health-check proof?

## Decision
Configure `NVIDIA_API_KEY` and `TAVILY_API_KEY` in the Railway dashboard **before** the M2-05 `/health` verification. The public link and deep health check are only considered proven once all dependencies return ok (200).

- Keys are set as Railway environment variables (never committed; `.env` is gitignored)
- Real provider traffic during the evaluation window consumes NVIDIA/Tavily credits — accepted trade-off
- Credit cap (ADR 008) must be live before deploy proof to prevent quota exhaustion from breaking the stranger test

## Rationale
- **Source**: ADR 030 (deep health check — 503 on degraded/unhealthy); CLAUDE.md §5 (link público precisa funcionar para avaliação); CLAUDE.md §6 (Guardrails — cap de créditos não é só um número na UI; bloqueia/degrada com evento `credit_cap_reached`)
- A 503 `/health` would fail the "public link works" stranger proof at M2-05
- Configuring keys before proof means dependencies are genuinely ok, not degraded
- Real usage accounting (per-call tokens from NVIDIA NIM, ADR 002) means credit cap is measured against real consumption, not estimates

## Consequences

### Positive
- `/health` returns 200 with all dependencies ok at M2-05 proof
- Stranger test sees a fully operational service (LLM + tools + DB + Redis)
- Real token usage measured from the first call — credit accounting is honest
- Credit cap prevents quota exhaustion from silently breaking eval

### Negative
- Real NVIDIA/Tavily credits consumed during Pedro's evaluation window (max one week post-delivery)
- Keys must be manually set in Railway dashboard before deploy proof (operational step, not code)
- If credit cap isn't live before deploy, quota exhaustion could 503 the service mid-eval

## Options Considered

### Option A: Keys in Railway before /health proof (Chosen)
**Pros**: Honest 200; dependencies truly ok; stranger test passes  
**Cons**: Real credits consumed during eval; credit cap must be live before deploy proof

### Option B: Deploy without keys; /health returns 503 until keys added later
**Pros**: No provider traffic before proof  
**Cons**: Fails M2-05 acceptance criteria ("`/health` returns 200 with all dependencies ok"); stranger sees 503; deploy path unproven

### Option C: Mock/stub LLM and tool responses for health check
**Pros**: No real provider traffic; `/health` returns 200  
**Cons**: Dishonest signal; violates CLAUDE.md "Não invente API, limite, preço, comportamento de provedor"; health check would lie about dependency state

## Compliance
- [ ] `NVIDIA_API_KEY` set in Railway dashboard (never in repo)
- [ ] `TAVILY_API_KEY` set in Railway dashboard (never in repo)
- [ ] `/health` returns 200 with all dependencies ok before M2-05 is declared done
- [ ] Credit cap (ADR 008) live and enforced before deploy proof
- [ ] Real per-call token usage recorded in credit ledger (no estimation)
- [ ] `credit_cap_reached` audit event emitted on cap exhaustion

## Notes
- **Cross-cutting dependency**: credits/governance (M4-04 to M4-06) effectively pulls forward ahead of full M4 timeline because cap must be live at M2-05 deploy proof
- **Cut if short on time**: reduce Railway plan scope but keep keys configured + cap live
- **Never cut**: public link, `/health` 200, credit cap enforcement, anonymous window access
- **Related**: ADR 002 (LLM provider), ADR 006 (tool contract), ADR 008 (credit ledger), ADR 030 (health check)

## References
- ADR 002 (LLM Provider — NVIDIA NIM + nemotron-3.5-super-vl-120b-a12b)
- ADR 006 (Tool Contract — validated, timed, cited)
- ADR 008 (Credit Ledger — reserve/settle atomicity)
- ADR 030 (Health Check — Deep Dependency Check)
- CLAUDE.md §5 (Leitura de avaliação), §6 (Guardrails — Créditos/tokens)