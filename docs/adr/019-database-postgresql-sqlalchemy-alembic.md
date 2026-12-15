# ADR 019: Database — PostgreSQL + SQLAlchemy Async + Alembic

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires persistência em banco de dados de usuários, conversas, mensagens, configurações, tools e estados; restart preserva dados; estados de tools/configurações são recuperáveis; auditoria reconstruível a partir de eventos. The data model is relational core + append-only events + rebuildable derivados (ADR 012).

Database options:
1. **PostgreSQL + SQLAlchemy async + Alembic** (finAgent pattern) — production-grade, async for streaming chat, JSONB for payloads, migrations managed; matches finAgent code quality
2. **SQLite + SQLAlchemy** — zero infra, single file; not a real production database; no concurrent writes; harder to prove multi-user persistence
3. **PostgreSQL + SQLAlchemy sync** — simpler than async; blocks on DB calls; doesn't fit streaming chat well

## Decision
Use **PostgreSQL + SQLAlchemy async + Alembic**, matching finAgent `app/db/session.py` and `app/db/models.py` patterns.

- **Engine**: lazy singleton async engine, `get_session()` / `get_read_session()` dependencies (finAgent pattern)
- **Models**: users, conversations, messages, message_parts, documents, document_chunks, tool_definitions, tool_calls, shares, credit_accounts, credit_ledger_entries, audit_events, compaction_snapshots, settings
- **JSONB**: variable payloads (tool arguments, audit details, compaction snapshots, message attachments)
- **Migrations**: Alembic, versioned, checked into repo
- **Indexes**: driven by access patterns (ADR 012): user+updated_at, conversation+order, correlation_id, share token hash, document+page, ledger by account+time

## Rationale
- **Source**: DDIA cap. 2 (relational vs document — relational for core relationships), cap. 3 (indexes, OLTP access patterns), cap. 4 (schema versioning via JSONB), cap. 7 (transactions — ledger invariants); AI Engineering cap. 10 (architecture); finAgent `app/db/session.py` (async engine, session deps), `app/db/models.py` (8 models, JSONB, indexes), `alembic/` (20+ migrations)
- Async fits streaming chat (non-blocking DB calls during LLM streaming)
- PostgreSQL is free-tier available on most cloud platforms
- Alembic migrations = schema evolution without breaking old conversations (DDIA cap. 4)

## Consequences

### Positive
- Production-grade, matches finAgent code quality bar
- Async = non-blocking during streaming responses
- JSONB = flexible payloads for evolving tool schemas
- Alembic = managed schema evolution
- Indexes driven by access patterns, not intuition

### Negative
- Separate DB container (or same container as ADR 018)
- More setup than SQLite
- Async session management requires care (lazy singleton pattern)

## Options Considered

### Option A: PostgreSQL + SQLAlchemy async + Alembic (Chosen)
**Pros**: Production-grade, async for streaming, JSONB, migrations, matches finAgent  
**Cons**: More setup, separate DB concern

### Option B: SQLite + SQLAlchemy
**Pros**: Zero infra, simplest  
**Cons**: Not production-grade; no concurrent writes; hard to prove multi-user persistence

### Option C: PostgreSQL + SQLAlchemy sync
**Pros**: Simpler than async  
**Cons**: Blocks on DB calls; doesn't fit streaming chat

## Compliance
- [ ] Async SQLAlchemy engine, lazy singleton (finAgent `app/db/session.py`)
- [ ] `get_session()` / `get_read_session()` FastAPI dependencies
- [ ] All 11 entities from ADR 012 as SQLAlchemy models
- [ ] JSONB columns for variable payloads
- [ ] Alembic migrations directory, versioned
- [ ] Indexes on: user_id+updated_at, conversation_id+order, correlation_id, share token_hash, document_id+page_number, ledger account_id+created_at
- [ ] Restart preserves data (survives container restart)

## Notes
- **Cut if short on time**: reduce index set to minimum access patterns; keep core models + Alembic
- **Never cut**: async session, JSONB payloads, Alembic migrations, restart persistence
- **Related**: ADR 012 (data model core), ADR 013 (credit ledger), ADR 014 (audit), ADR 015 (sharing), ADR 016 (compaction), ADR 017 (documents)

## References
- DDIA (Kleppmann) cap. 2 (Data Models and Query Languages)
- DDIA (Kleppmann) cap. 3 (Storage and Retrieval)
- DDIA (Kleppmann) cap. 4 (Encoding and Evolution)
- DDIA (Kleppmann) cap. 7 (Transactions)
- finAgent `app/db/session.py`, `app/db/models.py`, `alembic/`
- CLAUDE.md §3 (persistência row)
