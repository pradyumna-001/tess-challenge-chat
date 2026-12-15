# ADR 025: Tracing/Observability — LangSmith

## Status
Accepted (2026-12-15)

## Context
Tess challenge requires observability for the public link during evaluation; cost/latency measured per turn (ADR 008); audit reconstruction (ADR 014). LangSmith is not a mandatory e-mail requirement, but supports governance visibility and debugging. finAgent already uses LangSmith (`LANGCHAIN_API_KEY`, `LANGCHAIN_TRACING_V2` in `app/core/config.py`).

Tracing options:
1. **LangSmith** (finAgent pattern) — rich LLM tracing, call visualization, dataset management, free tier available; external dependency; paid beyond free tier
2. **Simple structured logging + audit events** (ADR 014 already covers this) — free, self-controlled, no external dependency; less rich visualization
3. **OpenTelemetry + open-source backend** — free, self-hosted, standard; more setup; another container to run

## Decision
Use **LangSmith** for LLM tracing and observability, matching finAgent's `app/core/config.py` pattern (`LANGCHAIN_API_KEY`, `LANGCHAIN_TRACING_V2`).

- **Soft degradation**: LangSmith is optional — if it's down or rate-limited, the chat still works; tracing failures do not block the user path
- **API key**: `LANGCHAIN_API_KEY` as env var, never committed (`.env.example` has placeholder, real `.env` gitignored — finAgent pattern)
- **Free tier**: fits "stack free" requirement; monitor usage to stay within free tier during eval window
- **Scope**: trace LLM calls, tool calls, and compaction events; do not trace PII or secrets

## Rationale
- **Source**: AI Engineering cap. 10 (observability, feedback, guardrails); Designing ML Systems cap. 8 (monitoring, observability); finAgent `app/core/config.py:28-29`; CLAUDE.md §6 (Guardrails — observability supports audit but is not mandatory)
- LangSmith gives rich LLM call visualization useful for the video and README
- Matches finAgent code quality bar — same tracing pattern
- Free tier viable for the 1-week evaluation window

## Consequences

### Positive
- Rich LLM tracing visualization for debugging and video
- Matches finAgent's observability pattern
- Free tier available; no cost during eval window
- Soft degradation — chat works even if LangSmith is down

### Negative
- External dependency; another service to manage
- Paid beyond free tier; must monitor usage
- Another API key to manage (env var only, never in repo)

## Options Considered

### Option A: LangSmith (Chosen)
**Pros**: Rich LLM tracing; matches finAgent; free tier; soft degradation  
**Cons**: External dependency; another API key; paid beyond free tier

### Option B: Simple structured logging + audit events (ADR 014)
**Pros**: Free; self-controlled; no external dependency  
**Cons**: Less rich visualization; must build dashboards yourself

### Option C: OpenTelemetry + open-source backend
**Pros**: Free; self-hosted; standard  
**Cons**: More setup; another container; overkill for 1-week eval

## Compliance
- [ ] `LANGCHAIN_API_KEY` as env var, never committed; `.env.example` has placeholder
- [ ] `LANGCHAIN_TRACING_V2=true` in dev/eval; optional in production
- [ ] LangSmith failure does not block chat (soft degradation — try/except around tracing calls)
- [ ] No PII or secrets in LangSmith traces
- [ ] Traces support: LLM calls, tool calls, compaction events, credit events

## Notes
- **Cut if short on time**: disable LangSmith tracing entirely; rely on ADR 014 audit events + structured logging
- **Never cut**: audit events (ADR 014) are mandatory; LangSmith is optional observability
- **Related**: ADR 008 (credit ledger — cost per turn), ADR 014 (audit taxonomy), ADR 009 (observability)

## References
- AI Engineering (Chip Huyen) cap. 10 (AI Engineering Architecture — Observability)
- Designing ML Systems (Chip Huyen) cap. 8 (Data Distribution Shifts and Monitoring)
- finAgent `app/core/config.py:28-29` (`LANGCHAIN_API_KEY`, `LANGCHAIN_TRACING_V2`)
- CLAUDE.md §6 (Guardrails — observability supports audit)
