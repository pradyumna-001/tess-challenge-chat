# ADR 020: Streaming — SSE (Server-Sent Events)

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires streaming chat that feels responsive; tool call deltas stream as they arrive; public link works end-to-end in anonymous window. Streaming connection management must handle timeouts and drops gracefully.

Streaming options:
1. **SSE (Server-Sent Events)** (finAgent pattern) — simple HTTP, auto-reconnect, works through proxies, `data: {json}\n\n` format, FastAPI StreamingResponse; one-way server→client; connection limits per browser
2. **WebSocket** — bidirectional, binary support, lower overhead after handshake; more complex connection management, proxy issues, harder to debug
3. **HTTP long polling** — simplest, works everywhere; inefficient, high latency, not true streaming

## Decision
Use **SSE (Server-Sent Events)** matching finAgent `app/services/sse.py` pattern: SSEService with asyncio.Queue per conversation/run_id, `data: {json}\n\n` event format, consumed via FastAPI `StreamingResponse`.

- **Event format**: `data: {json}\n\n` with event types: `token`, `tool_call_started`, `tool_call_succeeded`, `tool_call_failed`, `tool_result`, `compaction_started`, `compaction_completed`, `credit_reserved`, `credit_settled`, `credit_cap_reached`, `done`, `error`
- **Connection**: one SSE stream per conversation; auto-reconnect on drop
- **Timeout**: idle connection timeout; tool call timeout within stream (ADR 006)
- **Backpressure**: asyncio.Queue with max size; drop old events if queue full

## Rationale
- **Source**: AI Engineering cap. 6 (agents — streaming responses), cap. 10 (architecture, observability); Release It! (timeouts, bulkheads — streaming connection management); finAgent `app/services/sse.py` (SSEService, asyncio.Queue per pipeline_run_id, `data: {json}\n\n`), `app/api/routes/morning_notes.py:66` (SSE endpoint consumption)
- SSE is simple HTTP — works through proxies, auto-reconnect, easy to implement with FastAPI
- Matches finAgent's proven streaming pattern
- One-way server→client is sufficient for chat (client sends via POST, server streams via SSE)

## Consequences

### Positive
- Simple HTTP implementation, works through proxies/load balancers
- Auto-reconnect on connection drop
- Easy to debug (plain text events)
- Matches finAgent code quality bar

### Negative
- Connection limits per browser (typically 6 per domain)
- One-way only (client→server uses separate POST endpoint)
- No binary support (not needed for text chat)

## Options Considered

### Option A: SSE (Server-Sent Events) (Chosen)
**Pros**: Simple, auto-reconnect, works through proxies, matches finAgent  
**Cons**: Connection limits per browser; one-way only

### Option B: WebSocket
**Pros**: Bidirectional, binary support  
**Cons**: More complex; connection management; proxy/load balancer issues

### Option C: HTTP long polling
**Pros**: Works everywhere  
**Cons**: Inefficient; high latency; not true streaming

## Compliance
- [ ] `GET /api/chat/{conversation_id}/stream` SSE endpoint
- [ ] Event format: `data: {json}\n\n`
- [ ] Event types: token, tool_call_started/succeeded/failed, tool_result, compaction_started/completed, credit_reserved/settled/cap_reached, done, error
- [ ] Tool call timeout within stream (ADR 006)
- [ ] Connection drop handled gracefully; user sees error + retry affordance
- [ ] Audit events emitted for stream start/end/drop

## Notes
- **Cut if short on time**: reduce event types to token + done + error; keep SSE transport
- **Never cut**: streaming transport, tool call timeout within stream, error handling on drop
- **Related**: ADR 004 (agent graph streams tokens), ADR 006 (tool contract timeout), ADR 008 (credit events during stream), ADR 009 (audit events during stream)

## References
- AI Engineering (Chip Huyen) cap. 6 (RAG and Agents — streaming)
- AI Engineering (Chip Huyen) cap. 10 (AI Engineering Architecture)
- Release It! (Nygard) — timeouts, bulkheads
- finAgent `app/services/sse.py`, `app/api/routes/morning_notes.py:66`
