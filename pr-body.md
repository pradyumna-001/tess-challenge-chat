## Summary
Implements **M5-13: Delete a conversation from history (owner-only, audited, share links revoked)** per issue #64.

## Changes

### Backend (`app/api/routes/conversations.py`)
- `DELETE /api/conversations/{id}` endpoint
- Owner-only: returns `404` for non-existent or other users' conversations (never `403` to avoid enumeration)
- Hard deletes conversation with cascade to: messages, parts, documents, tool_calls, compaction_snapshots, shares
- Emits `conversation_deleted` audit event with `message_count` and `share_links_revoked` in metadata
- **Credit ledger entries retained** (financial/audit records outlive conversation per requirement)

### Frontend
- `deleteConversation()` API helper in `frontend/src/api/client.ts`
- **ChatList**: Delete button (trash icon) per conversation item
- **ChatView**: Delete button in header (trash icon)
- Confirmation modal with explicit consequences: "O histórico será apagado e links compartilhados deixarão de funcionar."
- Modal animations, danger button variant in design system (`components.css`, `tokens.css`)

### Tests
- **Unit tests** (`tests/unit/test_conversations.py`): 4 new tests
  - `test_delete_conversation_204_owner` - owner can delete
  - `test_delete_conversation_404_not_found` - non-existent returns 404
  - `test_delete_conversation_404_other_user` - other user's conversation returns 404 (not 403)
  - `test_delete_conversation_401_without_token` - unauthenticated returns 401
- **Frontend tests** updated with `deleteConversation` mock - all 50 tests pass

### Documentation
- `docs/decisoes.md` decision memo per Trilha Socratic Delivery requirements

## Acceptance Criteria (from issue #64)
- [x] Owner deletes from UI with confirmation; disappears from list and URL 404s
- [x] Messages gone from DB; share links stop working
- [x] `conversation_deleted` audit event with actor/conversation/count; credit ledger entries remain
- [x] Another user attempting DELETE receives 404 and nothing deleted
- [x] Tests cover all above

## Verification
- Backend unit tests: 58 passed
- Frontend tests: 50 passed
- Frontend build: success

## Cut Note
Per issue: if time collapses, ship backend endpoint + list action without chat-header entry point. Both are implemented here.