# ADR 005: Memory & Compaction — Hybrid Preserve+Summarize with Token Trigger

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires auto-compaction of chat history when it hits the LLM context limit, without interrupting the chat. Compaction must preserve critical facts verbatim and be evaluated afterward. Memory is not infinite (Raschka caps. 2–4 — tokens, context window, cost of long sequences).

Compaction options:
1. **Sliding window only** — drop oldest messages when limit reached; simple but loses early facts permanently
2. **Summarization only** — summarize all older messages into one running summary; loses verbatim details (names, numbers, sources)
3. **Hybrid preserve+summarize** — preserve critical facts verbatim; summarize older messages into rolling summary; trigger on token threshold with margin

## Decision
Use **hybrid preserve+summarize compaction**:

- **Trigger**: estimated/measured tokens reach 80% of model context window (margin before hard limit)
- **Preserve verbatim**: decisions, names, numbers, constraints, sources, pending items, user preferences
- **Summarize**: older messages beyond preserve window into rolling summary injected as system context
- **No interruption**: chat continues responding during and after compaction
- **Evaluate**: probe questions about early facts after compaction; emit `compaction_started` and `compaction_completed` audit events with tokens/messages before/after

## Rationale
- **Source**: AI Engineering cap. 6 (Memory section — compaction has trigger, record, loss evaluation); Raschka caps. 2–4 (tokens, context window, why memory is finite); DDIA cap. 4 (encoding/evolution of messages), cap. 10–11 (state reconstruction from events)
- Cap. 6: compaction must have a trigger, a registration, and an evaluation of loss
- Preserving verbatim facts protects the "answers probes about early facts" requirement

## Consequences

### Positive
- Keeps conversation coherent after compaction (probes pass)
- Verbatim preservation protects critical facts (decisions, numbers, sources)
- Audit events record before/after token/message counts

### Negative
- Summarization loses some nuance (acceptable trade-off documented)
- Requires token counting logic (real usage from ADR 002)

## Options Considered

### Option A: Sliding window only
**Pros**: Simple  
**Cons**: Loses early facts permanently; fails probe requirement

### Option B: Summarization only
**Pros**: Compact context  
**Cons**: Loses verbatim details (names, numbers, sources)

### Option C: Hybrid preserve+summarize (Chosen)
**Pros**: Keeps critical facts verbatim + summarizes the rest  
**Cons**: Slightly more complex logic

## Compliance
- [ ] Compaction trigger: 80% of context window (configurable)
- [ ] `compaction_started` / `compaction_completed` audit events with before/after counts
- [ ] Post-compaction probe: questions about early facts still answered correctly
- [ ] Chat continues uninterrupted during compaction

## Notes
- **Cut if short on time**: simplify preserve list to just decisions + numbers + sources; reduce probe count
- **Never cut**: compaction trigger, audit events, post-compaction probe
- **Related**: ADR 004 (agent architecture), ADR 008 (credit ledger)

## References
- AI Engineering (Chip Huyen) cap. 6 (RAG and Agents — Memory section)
- Raschka (Build a LLM From Scratch) caps. 2–4 (tokens, context window, generation)
- DDIA (Kleppmann) cap. 4 (Encoding and Evolution)
