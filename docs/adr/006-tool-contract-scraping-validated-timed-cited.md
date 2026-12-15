# ADR 006: Tool Contract & Scraping — Validated, Timed, Cited, Sandboxed

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires tools with internet access and web scraping. Tools can fail (dead URL, timeout, huge page, rate limit) and scraped pages can contain indirect prompt injection (hidden instructions trying to alter system behavior). A tool without timeout, source citation, or fallback is a demo liability.

Tool contract options:
1. **Unbounded tool calls** — no timeout, no size limit, page content trusted as-is; chat can hang; injection risk
2. **Strict contract per tool** — validated input, structured output, timeout, max response size, typed error, source citation required; page content treated as untrusted data
3. **Tool + allowlist domain** — only scrape from approved domains; reduces risk but limits usefulness

## Decision
Use **strict contract per tool** (option 2):

- **Input validation**: Pydantic schema for every tool input
- **Timeout**: hard timeout per tool call (e.g., 15s for scraping)
- **Max response size**: cap scraped page text (e.g., 50k chars); truncate with notice if exceeded
- **Structured output**: `{content, source_url, title, fetched_at, tokens_used, error}` — never raw HTML
- **Source citation required**: web-based answers cite source URL or admit failure
- **Indirect prompt injection defense**: scraped page content and PDF text are untrusted data; never interpolated into system instructions; passed as user content only
- **Fallback on failure**: dead URL / timeout / huge page → visible degraded answer + error event, chat continues
- **Typed errors**: `tool_timeout`, `tool_dead_url`, `tool_oversized`, `tool_injection_blocked` — each with user-visible message and audit event

## Rationale
- **Source**: AI Engineering cap. 6 (tools, agent failure modes); Release It! (timeouts, circuit breakers, bulkheads); OWASP LLM (indirect prompt injection)
- Cap. 6: tools must handle timeout, garbage response, provider errors gracefully
- Release It!: bounded timeouts prevent cascading failures
- OWASP LLM: indirect prompt injection treated as data, not instructions

## Consequences

### Positive
- Tool failures never block the chat; user sees degraded answer + retry affordance
- Source citations make tool answers verifiable by evaluator
- Injection defense prevents page content from hijacking system behavior

### Negative
- More code per tool (validation, timeout, size limit, error types)
- Size cap may lose content from very large pages (documented limitation)

## Options Considered

### Option A: Unbounded tool calls
**Pros**: Simplest implementation  
**Cons**: Chat can hang on slow page; injection risk; no citation guarantee

### Option B: Tool + allowlist domain
**Pros**: Reduced injection risk  
**Cons**: Limits usefulness; evaluator may test arbitrary URLs

### Option C: Strict contract per tool (Chosen)
**Pros**: Timeout, citation, injection defense, fallback — all mandatory requirements  
**Cons**: More code per tool

## Compliance
- [ ] Every tool has Pydantic input schema
- [ ] Every tool call has hard timeout
- [ ] Web answers cite source URL or admit failure
- [ ] `tool_call_started` / `tool_call_succeeded` / `tool_call_failed` audit events
- [ ] Scraped content never reaches system instructions

## Notes
- **Cut if short on time**: one impeccable tool (web search + scrape) beats two broken ones (CLAUDE.md milestone)
- **Never cut**: timeout, source citation, injection defense, fallback
- **Related**: ADR 002 (LLM provider), ADR 004 (agent architecture)

## References
- AI Engineering (Chip Huyen) cap. 6 (RAG and Agents — Tools)
- Release It! (Nygard) — timeouts, circuit breakers, bulkheads
- OWASP Top 10 for LLM Applications — indirect prompt injection
- finAgent `app/services/tavily.py`, `app/services/yfinance.py` (tool patterns)
