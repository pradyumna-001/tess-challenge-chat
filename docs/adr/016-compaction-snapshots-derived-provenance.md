# ADR 016: Compaction Snapshots — Derived with Provenance

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires auto-compaction of chat history at LLM context limit without interrupting chat. Compaction preserves critical facts verbatim and is evaluated afterward. Compaction references the message interval it summarizes; original messages continue existing. Context post-compaction = snapshot valid + messages after snapshot.

## Decision
compaction_snapshots table (summary text, preserved_facts JSONB, interval_start_message_id, interval_end_message_id, token_count_before, token_count_after, version). Original messages continue existing — compaction adds a snapshot layer, doesn't delete history. Context reconstruction: snapshot + messages after snapshot. Emit compaction_started and compaction_completed audit events with before/after token/message counts. Evaluate with probe questions about early facts after compaction.

## Rationale
- **Source**: AI Engineering cap. 6 (Memory section — compaction has trigger, record, loss evaluation); Raschka caps. 2–4 (tokens, context window, why memory is finite); DDIA cap. 4 (Encoding and Evolution — snapshot versioning); CLAUDE.md §6 (Guardrails — Compactação)
- Preserving verbatim facts protects the "answers probes about early facts" requirement
- Original messages preserved = no data loss; snapshot is derived with provenance

## Consequences

### Positive
- Conversation continues coherent after compaction (probes pass)
- Verbatim preservation protects critical facts (decisions, numbers, sources)
- Audit events record before/after token/message counts
- Original messages never deleted — snapshot is additive

### Negative
- Summarization loses some nuance (documented trade-off)
- Requires token counting logic (real usage from ADR 002/008)

## Options Considered

### Option A: Sliding window only (drop oldest messages)
**Pros**: Simple  
**Cons**: Loses early facts permanently; fails probe requirement

### Option B: Summarization only (summarize all older into one)
**Pros**: Compact context  
**Cons**: Loses verbatim details (names, numbers, sources)

### Option C: Hybrid preserve+summarize with snapshots (Chosen)
**Pros**: Keeps critical facts verbatim + summarizes rest + original messages intact  
**Cons**: Slightly more complex logic

## Compliance
- [ ] compaction_snapshots table: summary, preserved_facts JSONB, interval_start/end, token counts before/after, version
- [ ] compaction_started / compaction_completed audit events with before/after counts
- [ ] Post-compaction probe: questions about early facts still answered correctly
- [ ] Chat continues uninterrupted during compaction
- [ ] Original messages never deleted by compaction

## Notes
- **Cut if short on time**: simplify preserve list to decisions + numbers + sources; reduce probe count
- **Never cut**: compaction trigger, audit events, post-compaction probe
- **Related**: ADR 004 (agent checkpointer), ADR 005 (memory/compaction strategy), ADR 014 (audit events)

## References
- AI Engineering (Chip Huyen) cap. 6 (RAG and Agents — Memory section)
- Raschka (Build a LLM From Scratch) caps. 2–4 (tokens, context window)
- DDIA (Kleppmann) cap. 4 (Encoding and Evolution)
- CLAUDE.md §6 (Guardrails — Compactação)
