# Decisões de Arquitetura — Trilha (Desafio Tess)

Este arquivo registra decisões relevantes tomadas durante o desenvolvimento, seguindo o formato de decision memo da skill `trilha-socratic-delivery`.

---

## 2026-12-15: M5-13 — Delete Conversation (Owner-Only, Audited, Share Links Revoked)

### Decisão
Implementar `DELETE /api/conversations/{id}` com hard-delete em cascata, auditoria `conversation_deleted`, e revogação automática de share links. Frontend: botão de exclusão na lista de conversas e no header do chat, com modal de confirmação.

### Fonte Consultada
- **Issue #64** (GitHub): especificação completa do requisito M5-13
- **ADR 003**: Auth — JWT (ownership enforced server-side)
- **ADR 004**: Data model — append-only audit/ledger
- **ADR 015**: Sharing Model — read-only revocable links
- **CLAUDE.md §6**: Guardrails — Compartilhamento (link somente-leitura, revogável, auditado)
- **DDIA caps. 2, 7, 9**: data models, transactions, consistency

### Trade-off
- **Hard-delete vs soft-delete**: Escolhido hard-delete com auditoria completa (mais honesto, sem "undo" falso). Soft-delete com restore declarado como trabalho futuro.
- **404 vs 403 para usuário não dono**: 404 evita enumeração de usuários/conversas (security by obscurity mínima).
- **Credit ledger entries retidos**: Registros financeiros/auditoria sobrevivem à conversa (requisito do issue).

### Modo de Falha Evitado
- Conversa de outro usuário deletada acidentalmente (owner check server-side)
- Share links órfãos funcionando após exclusão (cascata + auditoria)
- Auditoria incompleta (evento `conversation_deleted` com message_count e share_links_revoked)
- UI sem confirmação (modal explícito com consequências)

### Teste/Eval que Prova
- **Unit tests** (`tests/unit/test_conversations.py`): 4 novos testes cobrem owner delete (204), 404 não encontrado, 404 outro usuário, 401 sem token
- **Frontend tests** (`frontend/tests/components/ChatList.test.tsx`): 4 testes existentes passam com mock de `deleteConversation`
- **Backend endpoint**: `DELETE /api/conversations/{id}` retorna 204, deleta em cascata (messages, parts, documents, tool_calls, compaction_snapshots, shares), emite `conversation_deleted` com metadata
- **Frontend**: Botão delete na lista + header do chat, modal de confirmação com texto "O histórico será apagado e links compartilhados deixarão de funcionar."

### Evento de Auditoria Registrado
```json
{
  "event_name": "conversation_deleted",
  "user_id": "<actor>",
  "conversation_id": "<id>",
  "correlation_id": "<request-id>",
  "status": "succeeded",
  "event_metadata": {
    "message_count": 3,
    "share_links_revoked": 1
  }
}
```

### Impacto em Custo/Latência
- **Backend**: 3 queries adicionais (conversation lookup, message count, share count) + 1 delete + 1 audit insert. Negligível (<5ms).
- **Frontend**: Modal de confirmação adiciona 1 interação do usuário. Bundle size +~2KB (CSS modal + SVG icon).

### Corte se Faltar Tempo
- **Backend endpoint + list action**: mínimo viável (já implementado)
- **Chat header delete button**: pode ser cortado se tempo crítico (declara no decision memo / video script)
- **Modal animação**: simplificar para `alert()` nativo se necessário (não recomendado)

---

## Próximas Decisões Pendentes
- M5-14: Bulk delete (excluído do escopo atual)
- Soft-delete com restore/undo (trabalho futuro declarado)
- Admin deletion of other users' conversations (excluído)