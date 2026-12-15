# ADR 027: Concrete Database Schema — Alembic-First Design

## Status
Accepted (2026-12-15)

## Context
Tess challenge requires persistência de usuários, conversas, mensagens, configurações, tools, estados; restart preserva dados; ledger de créditos sem cobrança dupla; auditoria reconstruível a partir de eventos. ADR 012 defined the conceptual data model (relational source of truth + append-only events + rebuildable derivados). ADR 019 chose PostgreSQL + SQLAlchemy async + Alembic. Now we need the concrete schema: table definitions, column types, indexes, constraints, transaction boundaries.

Schema implementation options:
1. **Full SQLAlchemy 2.0 models first** — define models, generate migrations from them; application code drives schema
2. **Simplified models** — fewer entities, application-level validation only; faster but weaker invariants
3. **Alembic-first** — design schema via migration files first, then generate SQLAlchemy models from migrations; schema-driven versioning from day one

## Decision
Use **Alembic-first**: migration files define the schema, SQLAlchemy models are generated/derived from migrations.

- **Migrations directory**: `alembic/versions/` — one migration file per entity group
- **Models**: SQLAlchemy 2.0 `Mapped[mapped_column]` classes derived from migration column definitions (matching finAgent `app/db/models.py` pattern)
- **Async env.py**: matching finAgent `alembic/env.py` pattern (async engine, async migrations)

## Concrete Schema

### 1. users (source of truth)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| email | VARCHAR(255) | UNIQUE, NOT NULL |
| password_hash | VARCHAR(255) | NOT NULL (bcrypt) |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |
| updated_at | TIMESTAMPTZ | NOT NULL, default now() |

**Indexes:**
- `(email)` UNIQUE B-tree
- `(created_at)` B-tree

### 2. conversations (source of truth)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| user_id | UUID | NOT NULL, FK → users.id |
| title | VARCHAR(255) | NOT NULL, default 'Nova conversa' |
| updated_at | TIMESTAMPTZ | NOT NULL, default now() |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |
| is_archived | BOOLEAN | NOT NULL, default false |

**Indexes:**
- `(user_id, updated_at DESC)` B-tree — list user's conversations, most recent first
- `(user_id)` B-tree — FK lookups
- `(is_archived, updated_at DESC)` B-tree — active conversations list

### 3. messages (source of truth)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| conversation_id | UUID | NOT NULL, FK → conversations.id |
| order_number | INTEGER | NOT NULL — monotonic per conversation |
| role | VARCHAR(20) | NOT NULL — CHECK: user/assistant/system/tool |
| content | JSONB | NOT NULL — structured content (text, attachments) |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |
| model | VARCHAR(100) | NULL — model used for assistant turns |
| tokens_in | INTEGER | NULL — input tokens |
| tokens_out | INTEGER | NULL — output tokens |
| credits_charged | INTEGER | NULL — credits deducted |

**Indexes:**
- `(conversation_id, order_number)` B-tree — load timeline in order
- `(conversation_id, created_at)` B-tree — alternative ordering/pagination
- `(role)` B-tree — filter by role
- **Constraint**: `order_number > 0`, unique `(conversation_id, order_number)`

### 4. message_parts (source of truth — attachments)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| message_id | UUID | NOT NULL, FK → messages.id |
| part_type | VARCHAR(20) | NOT NULL — CHECK: text/image/pdf/tool_result |
| content | JSONB | NOT NULL — part payload (text, file_url, page_refs) |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |

**Indexes:**
- `(message_id)` B-tree — attachments per message
- `(part_type)` B-tree — filter by type

### 5. documents (source of truth — uploaded files)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| user_id | UUID | NOT NULL, FK → users.id |
| conversation_id | UUID | NULL, FK → conversations.id |
| file_name | VARCHAR(255) | NOT NULL |
| file_type | VARCHAR(50) | NOT NULL — pdf/image/other |
| file_hash | VARCHAR(64) | NOT NULL — SHA-256 for dedup |
| storage_path | VARCHAR(500) | NOT NULL — object storage path |
| ingestion_status | VARCHAR(20) | NOT NULL — CHECK: pending/completed/failed |
| page_count | INTEGER | NULL — extracted page count |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |

**Indexes:**
- `(user_id)` B-tree — user's documents
- `(conversation_id)` B-tree — documents in a conversation
- `(file_hash)` B-tree — deduplication check
- `(ingestion_status)` B-tree — pending/failed documents

### 6. document_chunks (derivado — rebuildable)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| document_id | UUID | NOT NULL, FK → documents.id |
| page_number | INTEGER | NOT NULL |
| offset | INTEGER | NOT NULL — character offset within page |
| text | TEXT | NOT NULL — chunk text |
| embedding | VECTOR(1536) | NULL — embedding vector (dimensions match ADR 022 model) |
| embedding_model | VARCHAR(100) | NULL — which model produced this |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |

**Indexes:**
- `(document_id, page_number)` B-tree — search chunks by document + page (citation)
- `(document_id)` B-tree — chunks per document
- `embedding` IVFFlat — vector similarity search (HNSW/IVFFlat)

### 7. tool_definitions (source/configuração)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| name | VARCHAR(100) | NOT NULL, UNIQUE |
| schema_json | JSONB | NOT NULL — input/output schema |
| description | TEXT | NULL |
| timeout_s | INTEGER | NOT NULL, default 15 |
| max_response_size | INTEGER | NOT NULL, default 50000 |
| enabled | BOOLEAN | NOT NULL, default true |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |

**Indexes:**
- `(name)` UNIQUE B-tree
- `(enabled)` B-tree — look up available tools

### 8. tool_calls (source of truth)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| message_id | UUID | NOT NULL, FK → messages.id |
| conversation_id | UUID | NOT NULL, FK → conversations.id |
| tool_name | VARCHAR(100) | NOT NULL |
| arguments | JSONB | NOT NULL — validated input |
| result | JSONB | NULL — structured output |
| status | VARCHAR(20) | NOT NULL — CHECK: succeeded/failed/timed_out/denied |
| error_code | VARCHAR(50) | NULL |
| error_message | TEXT | NULL |
| latency_ms | INTEGER | NULL |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |

**Indexes:**
- `(conversation_id)` B-tree — tool calls in a conversation
- `(message_id)` B-tree — tool calls per message
- `(tool_name)` B-tree — filter by tool
- `(status)` B-tree — filter by succeeded/failed/timed_out/denied
- `(created_at)` B-tree — time-based queries

### 9. shares (source of truth — read-only revocable links)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| token_hash | VARCHAR(128) | NOT NULL, UNIQUE — SHA-256 of share token |
| conversation_id | UUID | NOT NULL, FK → conversations.id |
| owner_user_id | UUID | NOT NULL, FK → users.id |
| expires_at | TIMESTAMPTZ | NULL — optional expiration |
| revoked | BOOLEAN | NOT NULL, default false |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |
| revoked_at | TIMESTAMPTZ | NULL |

**Indexes:**
- `(token_hash)` UNIQUE B-tree — look up share by token
- `(conversation_id, revoked)` B-tree — active shares for a conversation
- `(owner_user_id)` B-tree — owner's shares
- `(expires_at)` B-tree — expired share cleanup

### 10. credit_accounts (source of truth)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| user_id | UUID | NOT NULL, UNIQUE — one account per user |
| balance | INTEGER | NOT NULL, default 0 — current credit balance |
| limit_amount | INTEGER | NOT NULL — credit cap |
| reserved | INTEGER | NOT NULL, default 0 — currently reserved |
| updated_at | TIMESTAMPTZ | NOT NULL, default now() |

**Indexes:**
- `(user_id)` UNIQUE B-tree — one account per user
- `(balance)` B-tree — low-balance queries

### 11. credit_ledger_entries (source of truth — append-only)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| account_id | UUID | NOT NULL, FK → credit_accounts.id |
| user_id | UUID | NOT NULL, FK → users.id |
| conversation_id | UUID | NULL, FK → conversations.id |
| model | VARCHAR(100) | NULL |
| tool | VARCHAR(100) | NULL |
| tokens_in | INTEGER | NOT NULL, default 0 |
| tokens_out | INTEGER | NOT NULL, default 0 |
| credits | INTEGER | NOT NULL — positive = charge, negative = refund |
| status | VARCHAR(20) | NOT NULL — CHECK: reserved/settled/refunded/cap_reached |
| idempotency_key | VARCHAR(128) | NOT NULL, UNIQUE — prevent double charge |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |

**Indexes:**
- `(account_id, created_at)` B-tree — balance calculation
- `(user_id, created_at)` B-tree — consumption by user over time
- `(conversation_id, created_at)` B-tree — consumption per conversation
- `(idempotency_key)` UNIQUE B-tree — prevent double charge
- `(status, created_at)` B-tree — cap reached events

**Constraint:** INSERT-only (no UPDATE/DELETE — corrections are new entries)

### 12. audit_events (source of truth — append-only)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| event_id | VARCHAR(128) | NOT NULL, UNIQUE |
| correlation_id | VARCHAR(128) | NOT NULL — links flow: message → tool → credit → result |
| user_id | UUID | NULL, FK → users.id |
| conversation_id | UUID | NULL, FK → conversations.id |
| message_id | UUID | NULL, FK → messages.id |
| model | VARCHAR(100) | NULL |
| tool | VARCHAR(100) | NULL |
| event_type | VARCHAR(50) | NOT NULL — see ADR 014 taxonomy |
| status | VARCHAR(20) | NOT NULL — CHECK: success/failure/blocked/degraded |
| error_code | VARCHAR(50) | NULL |
| tokens_in | INTEGER | NOT NULL, default 0 |
| tokens_out | INTEGER | NOT NULL, default 0 |
| credits | INTEGER | NOT NULL, default 0 |
| latency_ms | INTEGER | NULL |
| details | JSONB | NULL — event-specific payload (PII masked) |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |

**Indexes:**
- `(correlation_id)` B-tree — **reconstruct flow: message → tool → credit → result**
- `(conversation_id)` B-tree — audit per conversation
- `(user_id, created_at)` B-tree — audit per user over time
- `(event_type, created_at)` B-tree — audit by type + time
- `(created_at)` B-tree — time-range queries

**Constraint:** INSERT-only (append-only)

### 13. compaction_snapshots (derivado — with provenance)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| conversation_id | UUID | NOT NULL, FK → conversations.id |
| interval_start_message_id | UUID | NULL, FK → messages.id |
| interval_end_message_id | UUID | NULL, FK → messages.id |
| summary | TEXT | NOT NULL — compacted summary |
| preserved_facts | JSONB | NOT NULL — verbatim facts (decisions, names, numbers, sources) |
| token_count_before | INTEGER | NOT NULL |
| token_count_after | INTEGER | NOT NULL |
| version | INTEGER | NOT NULL, default 1 |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |

**Indexes:**
- `(conversation_id, created_at DESC)` B-tree — snapshots per conversation, latest first
- `(conversation_id, interval_start_message_id)` B-tree — interval coverage

### 14. settings (source/configuração)
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY, default gen_random_uuid() |
| user_id | UUID | NULL, FK → users.id — NULL for system settings |
| setting_key | VARCHAR(100) | NOT NULL |
| setting_value | JSONB | NOT NULL |
| created_at | TIMESTAMPTZ | NOT NULL, default now() |
| updated_at | TIMESTAMPTZ | NOT NULL, default now() |

**Indexes:**
- `(user_id, setting_key)` UNIQUE B-tree — user setting lookup
- `(setting_key)` B-tree — system setting lookup

## GIN Indexes (JSONB query inside payload)

| Table | Column | Purpose |
|---|---|---|
| audit_events | details | Query inside audit payload |
| tool_calls | arguments | Query inside tool arguments |
| compaction_snapshots | preserved_facts | Query inside preserved facts |
| message_parts | content | Query inside message content |
| documents | — | (not needed — file_hash is exact match) |

## Transaction Boundaries

| Operation | Tables touched | Atomicity requirement |
|---|---|---|
| Create conversation | conversations | Single INSERT |
| Send message | messages, message_parts, credit_ledger_entries (reserve), audit_events | Single transaction — message + credit reserve + audit |
| Tool call result | tool_calls, credit_ledger_entries (settle), audit_events | Single transaction — result + credit settle + audit |
| Compaction | compaction_snapshots, audit_events | Single transaction — snapshot + audit events |
| Credit cap reached | credit_ledger_entries, audit_events | Single transaction — entry + audit |
| Create share | shares, audit_events | Single transaction — share + audit |
| Revoke share | shares, audit_events | Single transaction — revoke + audit |

## Compliance

- [ ] All 14 tables defined in Alembic migration files
- [ ] JSONB for variable payloads (tool arguments, audit details, snapshots, attachments, settings)
- [ ] credit_ledger_entries and audit_events are INSERT-only (append-only)
- [ ] Idempotency keys on credit_ledger_entries (prevent double charge)
- [ ] Indexes on: conversations(user_id, updated_at), messages(conversation_id, order_number), document_chunks(document_id, page_number), shares(token_hash), credit_ledger_entries(account_id, created_at), audit_events(correlation_id)
- [ ] GIN indexes on JSONB columns for payload querying
- [ ] Constraints: message order monotonic, tool_call status CHECK, credit_ledger INSERT-only, shares read-only flag
- [ ] Async Alembic env.py (finAgent pattern)
- [ ] SQLAlchemy 2.0 Mapped[mapped_column] models derived from migrations

## Notes

- **Cut if short on time**: reduce index set to minimum access patterns; keep core entities + Alembic + critical indexes (correlation_id, conversation list, share token, page chunks)
- **Never cut**: Alembic migrations; DB-level constraints for ledger/shares/audit; async env.py; INSERT-only on ledger/audit
- **Related**: ADR 012 (data model core), ADR 013 (credit ledger), ADR 014 (audit), ADR 015 (sharing), ADR 016 (compaction), ADR 017 (documents), ADR 019 (database technology)

## References

- DDIA (Kleppmann) cap. 2 (Data Models and Query Languages)
- DDIA (Kleppmann) cap. 3 (Storage and Retrieval)
- DDIA (Kleppmann) cap. 4 (Encoding and Evolution)
- DDIA (Kleppmann) cap. 7 (Transactions)
- finAgent `alembic/` (migration files, async env.py, merge heads); `app/db/models.py`
