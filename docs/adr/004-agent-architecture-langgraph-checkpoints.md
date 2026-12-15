# ADR 004: Agent Architecture — LangGraph State Graph with Checkpoints

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires a chat agent supporting multiple persisted conversations, tools with internet/scraping, vision, PDFs, compaction at LLM context limit, credit cap, and audit. The agent must be stateful: conversations survive restart, compaction preserves context, tool calls are orchestrated within turns.

Agent orchestration options:
1. **Stateless function-calling loop** — each turn is standalone `chat.completions.create` with tools; no native persistence or compaction checkpoints
2. **Multi-agent swarm** — specialized agents (web, PDF, vision) coordinated by a router
3. **LangGraph `StateGraph` with checkpoints** — single stateful graph: observe → reason → act → observe, with persistent checkpointer mapping to conversation state

## Decision
Model the chat agent as a **LangGraph `StateGraph` with persistent checkpoints** (matching finAgent `app/graph/pipeline.py` pattern). Single graph with tool nodes; state carried across turns via checkpointer.

- **State**: `AgentState` TypedDict (messages, conversation_id, user_id, tool results, credits remaining, compaction flag)
- **Checkpointer**: PostgreSQL-backed, keyed by `conversation_id` as `thread_id`
- **Nodes**: `llm_reason` (decide tool or answer), `tool_execute` (run validated tool), `compact` (trigger compaction if near context limit), `respond` (stream final answer)
- **Edges**: conditional routing based on `tool_calls` presence and compaction trigger

## Rationale
- **Source**: AI Engineering cap. 6 (RAG and Agents — agent architecture, tools, planning, memory, failure modes); AI Engineering cap. 10 (architecture, guardrails, observability); DDIA cap. 3–4 (storage/encoding)
- Cap. 6 treats the agent as a stateful loop; LangGraph's checkpointer maps directly to conversation persistence and compaction checkpoints
- Single graph is simpler than multi-agent swarm (cap. 6 warns against unnecessary agent complexity)
- Matches finAgent code quality bar (TypedDict state, `Annotated` reducers, graph compile)

## Consequences

### Positive
- Native agent state graph — persistence, compaction, and tool state expressed natively, not hand-rolled
- Streaming chat feels responsive in public link demo
- Single language (Python) across backend and agent logic

### Negative
- LangGraph learning curve if not already known
- Graph complexity grows with more tool nodes; must avoid accidental complexity (DDIA cap. 1 simplicity)

## Options Considered

### Option A: Stateless function-calling loop
**Pros**: Simple to start  
**Cons**: No native persistence/compaction — must hand-roll on top

### Option B: Multi-agent swarm
**Pros**: Separation of concerns per tool type  
**Cons**: Overkill for this challenge; harder to debug; more failure surface

### Option C: LangGraph `StateGraph` with checkpoints (Chosen)
**Pros**: Native checkpoints, tool orchestration, state graph map directly to mandatory requirements  
**Cons**: Learning curve; graph complexity

## Compliance
- [ ] `app/graph/state.py`: `AgentState` TypedDict with `Annotated` reducers
- [ ] `app/graph/pipeline.py`: `StateGraph` compile with checkpointer
- [ ] Checkpointer keyed by `conversation_id` as `thread_id`
- [ ] Two conversations do not mix (different `thread_id`)

## Notes
- **Cut if short on time**: reduce node count (merge `compact` into `respond`); keep `llm_reason` → `tool_execute` → `respond` core
- **Never cut**: checkpointer persistence, compaction trigger, audit on tool calls
- **Related**: ADR 001 (stack), ADR 005 (memory/compaction), ADR 006 (tool contract)

## References
- AI Engineering (Chip Huyen) cap. 6 (RAG and Agents)
- AI Engineering (Chip Huyen) cap. 10 (AI Engineering Architecture)
- DDIA (Kleppmann) cap. 3–4 (Storage and Retrieval, Encoding and Evolution)
- finAgent `app/graph/pipeline.py`, `app/graph/state.py`
