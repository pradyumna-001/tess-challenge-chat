# ADR 023: Tool Inventory — Tiered Native Core + MCP Differential

## Status
Accepted (2026-12-15)

## Context
Tess challenge requires tools with internet access and web scraping inside chat; source cited; errors treated with fallback; "one impeccable tool beats two broken ones" (CLAUDE.md milestone). Tool contract: validated input, structured output, timeout, max response size, typed error, source citation required; indirect prompt injection treated as untrusted data.

## Decision
Tiered toolkit — small native core first, MCP as differential last:

**Tier 1 — Mandatory native tools (non-negotiable):**
- `web_search` — Tavily Search basic; answer cites title/URL/snippet; irrelevant sources rejected
- `web_scrape` — Tavily Extract basic; clean extracted content with source URL; dead URL/timeout fallback

**Tier 2 — Cheap deterministic tools:**
- `calculator` — safe AST parser allowlist, no raw eval; correct result; division by zero typed error
- `datetime_now` — server time with explicit timezone (America/Sao_Paulo); correct Brasília date/time
- `unit_converter` — optional; local conversion table + formula

**Tier 3 — Product-proof tools (PDF/vision/memory/credit/audit):**
- `document_search` — document_id, page, chunk_id, excerpt, score; correct page cited; absent answer returns not found
- `image_analyze` — visible observations, limits, model, cost; describes only what is visible; cost recorded
- `conversation_search` — same-user/same-conversation scoped snippets with message IDs/timestamps; retrieves earlier fact after restart/compaction; no cross-user leakage
- `credit_balance` — balance, reserved, settled, cap status; explains why call blocked/degraded
- `audit_lookup` — scoped event summary for one conversation; reconstructs messages/tools/costs without secrets/PII

**Tier 4 — MCP extras (differential, one success + one denial):**
- MCP client with persisted tool registry and allowlist
- **MCP Gate 1 (Discovery)**: List available servers/tools via Streamable HTTP `GET /tools` — only registered servers respond
- **MCP Gate 2 (Allowlist)**: Tool must be in enabled allowlist before invocation; unknown tools denied with `tool_call_failed` audit
- **MCP Gate 3 (Permission)**: Tool must match `permission_scope` for current user/conversation; cross-conversation or cross-user denied
- **MCP Gate 4 (Transport)**: All MCP calls via Streamable HTTP `POST /message` with JSON-RPC; stdio transport not permitted
- `mcp_time_now`, `mcp_calculator` — allowed through all 4 gates
- `mcp_filesystem_readonly` — allowed only inside sandbox; deny .., absolute paths outside, secrets (Gate 3 enforcement)
- `mcp_audit_lookup` — allowed only for current user's conversation; other conversation denied (Gate 3 enforcement)
- MCP registry fields: server_id, tool_name, schema_hash, enabled, permission_scope, cost_model, last_health_check, last_error
- MCP output is untrusted evidence — enters prompt only inside delimited evidence envelope with source = MCP server/tool

**Tier 5 — External connector differential (cut if time threatened):**
- Google Drive read-only search/read (recommended first)
- GitHub read-only search
- Gmail read-only search (metadata/snippets only, minimum scope, explicit consent)
- Connector rule: read-only, minimum OAuth scope, token encrypted, revoke path, audit success and denial

## Rationale
- **Source**: CLAUDE.md §3 (tools row — busca/scraping com fonte; falha externa com fallback), §6 (guardrails — tools e scraping), §7 (evals mínimos — tool feliz/triste); AI Engineering cap. 6 (tools, agent failure modes); Release It! (timeouts, circuit breakers); OWASP LLM (indirect prompt injection); finAgent `app/services/tavily.py`, `app/services/yfinance.py` (tool patterns — result dataclasses with DataFlag)
- Tier 1 is the non-negotiable core; MCP must not become a dependency for mandatory path
- Tier 2 deterministic tools are cheap to prove (no external API, no failure mode from network)
- Tier 3 product-proof tools connect to ADR 005 (compaction), ADR 008 (credit), ADR 014 (audit), ADR 017 (documents)
- Tier 4 MCP is differential — one allowed call + one denied call + both audited proves the pattern
- Tier 5 connectors cut first if deadline threatened (CLAUDE.md cut order: differential first)

## Consequences

### Positive
- Small native core = one impeccable tool pair, not two broken ones
- Each tool has contract: validation, timeout, size limit, typed error, citation
- Tool output is untrusted evidence — never changes permissions, cap, or system instructions
- MCP registry persisted as application state (matches persistence requirement)
- Clear cut order: Tier 5 → Tier 4 → Tier 3 (optional) → Tier 1 (never)

### Negative
- More tools = more contracts to implement and test
- MCP adds complexity (registry, allowlist, permission enforcement)
- Tavily requires API key (env var, never committed)

## Options Considered

### Option A: Web search + web scrape only (Tier 1)
**Pros**: Simplest, one impeccable pair  
**Cons**: No deterministic tools, no product-proof tools, no MCP proof

### Option B: Tier 1 + Tier 2 + Tier 3 + Tier 4 MCP + Tier 5 connector (Chosen)
**Pros**: Complete toolkit proving all themes; differential MCP and connector if time  
**Cons**: More implementation surface; each tool needs contract + audit

### Option C: Web search only (Tier 1 subset)
**Pros**: Absolute minimum  
**Cons**: No scraping — weak for "web scraping" mandatory requirement; no differential proof

## Compliance
- [ ] `web_search`: returns title/URL/snippet; cites source; irrelevant sources rejected
- [x] `web_scrape`: returns clean text with source URL; dead URL/timeout → visible fallback + `tool_call_failed` audit
- [ ] `calculator`: safe AST parser; division by zero typed error
- [ ] `datetime_now`: explicit timezone; America/Sao_Paulo default
- [ ] `document_search`: page/trecho citation; absent answer returns not found
- [ ] `image_analyze`: describes only visible content; cost recorded
- [ ] `conversation_search`: same-user/same-conversation scoped; no cross-user leakage
- [ ] MCP registry persisted: server_id, tool_name, schema_hash, enabled, permission_scope, cost_model, last_health_check, last_error
- [ ] MCP Gate 1 (Discovery): `GET /tools` via Streamable HTTP — only registered servers respond
- [ ] MCP Gate 2 (Allowlist): unknown tools denied with `tool_call_failed` audit
- [ ] MCP Gate 3 (Permission): cross-conversation/cross-user denied
- [ ] MCP Gate 4 (Transport): Streamable HTTP `POST /message` JSON-RPC; stdio not permitted
- [ ] MCP: one allowed call + one denied call + both audited
- [ ] All tool outputs treated as untrusted evidence (delimited envelope with source)
- [ ] Tool audit events: `tool_call_started`, `tool_call_succeeded`, `tool_call_failed`

## Notes
- **Cut if short on time**: cut Tier 5 connectors first; then Tier 4 MCP (simplify gating to Gate 1 + 2 only if needed); then Tier 3 optional tools; keep Tier 1 + calculator + datetime
- **Never cut**: Tier 1 (web_search + web_scrape) with contract, timeout, citation, fallback
- **Related**: ADR 004 (agent graph orchestrates tools), ADR 006 (tool contract), ADR 008 (credit ledger), ADR 014 (audit), ADR 017 (documents), ADR 018 (deploy)

## References
- CLAUDE.md §3 (map requisito → fontes → prova: tools row), §6 (Guardrails — Tools e scraping), §7 (Evals mínimos)
- AI Engineering (Chip Huyen) cap. 6 (RAG and Agents — tools, failure modes)
- Release It! (Nygard) — timeouts, circuit breakers, bulkheads
- OWASP Top 10 for LLM Applications — indirect prompt injection
- finAgent `app/services/tavily.py`, `app/services/yfinance.py`
