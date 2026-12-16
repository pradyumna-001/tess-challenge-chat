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

---

## 2026-12-16: M3-02 — Web scraping com Tavily Extract (Tier 1)

### Decisão
Implementar `web_scrape` (Tavily Extract API) como Tier 1 obrigatório, emparelhado com `web_search` já entregue em m3-01. Mesma assinatura de contrato: Pydantic `WebScrapeInput(url)`, saída estruturada `{results, source_url, title, fetched_at, tokens_used, error}`, timeout 15s, teto 50k chars com aviso de truncamento, erros tipados `tool_timeout`/`tool_provider_error`/`tool_no_results`/`tool_configuration_error`, conteúdo tratado como dado não confiável (apenas conteúdo de usuário, nunca instrução de sistema). Registrado em `TOOLS`, `_TOOL_NAME_TO_FN`, `_TOOL_RUNNERS` e exportado em `app/tools/__init__.py`.

### Fonte Consultada
- **ADR 023** (Tool Inventory — Tier 1): `web_scrape` nunca é cortado; compliance item agora concluído
- **ADR 006** (tool contract: input validado, saída estruturada, timeout, limite de tamanho, erro tipado, citação obrigatória; dados não confiáveis)
- **CLAUDE.md §3** (mapa requisito → prova: tools row — "busca/scraping com fonte; falha externa com fallback")
- **CLAUDE.md §6** (guardrails: tools e scraping)
- **Release It!** (timeouts, circuit breakers); **OWASP LLM** (indirect prompt injection)

### Trade-off
- **Tavily Extract vs self-built fetch**: escolhido Tavily Extract por reusar `TAVILY_API_KEY` já existente e o mesmo padrão de falha tratado de `web_search`. Trade-off: depende de chave terceirizada, mas é o slice mais rápido e previsível (evita bot-detection, charset, 403/429 próprios).
- **Assíncrono via tool loop padrão**: não adiciona novo caminho de execução; reaproveita `llm_stream` → `tool_execute` → resposta final já existente.

### Modo de Falha Evitado
- URL morta/timeout/página gigante trava o chat (timeout 15s + teto 50k + erro tipado + chat continua degradado)
- Conteúdo da página injetado como instrução de sistema (saída vai apenas como conteúdo de usuário)
- Falha não auditada (`tool_call_failed` + `ToolCall` persistido)

### Teste/Eval que Prova
- **`tests/unit/test_tool_web_scrape.py`**: título/URL/conteúdo, truncamento >50k, `tool_timeout`, `tool_provider_error`, `tool_no_results`, `tool_configuration_error`, validação de URL
- **`tests/integration/test_tool_web_scrape.py`**: loop LLM → tool → resposta cita fonte; erro → chat continua + `tool_call_failed` auditado; `ToolCall` persistido com `tool_name == "web_scrape"`

### Evento de Auditoria Registrado
`tool_call_started` → `tool_call_succeeded` (ou `tool_call_failed`), com `tool_name="web_scrape"`, `source_url`, `title`, correlação por `correlation_id`.

### Impacto em Custo/Latência
- **Backend**: uma chamada POST ao Tavily Extract por tool call (~1–3s), sem tokens de LLM extras. Latência incluída no `latency_ms` do `done`.
- **Bundle**: nenhuma mudança no frontend.

### Corte se Faltar Tempo
- Manter apenas `web_search` (m3-01) e cortar `web_scrape` — mas ADR 023 classifica `web_scrape` como "never cut" do Tier 1; cortes só em último recurso.

---

---

## 2026-12-16: M5-15 — Auto-title Conversations from First Message (LLM-generated)

### Decisão
Implementar geração automática de título de conversa (3–6 palavras) a partir da primeira troca de mensagens, usando o modelo mais barato da NVIDIA NIM (`nvidia/nemotron-3.5-lightning-30b-a3b`). Título provisório é definido imediatamente na criação da conversa (truncamento de ~40 chars do primeiro mensagem do usuário). Título gerado chega de forma assíncrona após a primeira resposta da assistente, sem bloquear o chat. Título manual nunca é sobrescrito. Custo registrado no ledger de créditos. Eventos de auditoria: `conversation_titled`, `conversation_renamed`.

### Fonte Consultada
- **Issue #67** (GitHub): M5-15 — Auto-title conversations from the first message
- **ADR 002**: LLM Provider — NVIDIA NIM (config `NVIDIA_TITLE_MODEL`)
- **ADR 008**: Inference Cost — real credit ledger, per-task cost accounting
- **CLAUDE.md §6**: Guardrails — Créditos/tokens (contabilização por chamada, nunca número fake no UI)
- **AI Engineering cap. 9**: custo/latência como critérios de qualidade
- **DDIA cap. 7**: transações — ledger de créditos, sem cobrança dupla

### Trade-off
- **Modelo para título**: `nemotron-3.5-lightning-30b-a3b` (texto-only, barato) em vez do modelo VLM primário. Trade-off: títulos simples são bem resolvidos pelo modelo leve; economia de custo/latência significativa.
- **Assíncrono vs síncrono**: título gerado após a resposta, não bloqueia o first-reply latency. Trade-off: o usuário vê título provisório primeiro, depois o gerado substitui (swap in-place sem reload).
- **Falha silenciosa**: se a geração falhar, o título provisório permanece. Trade-off: nenhuma conversa fica "sem título", mas o título gerado pode não chegar.

### Modo de Falha Evitado
- Conversa sem título após a primeira troca (sempre há um título provisório)
- First-reply delay por causa da geração de título (assíncrono, fire-and-forget)
- Título manual sobrescrito pela geração automática (title_source='manual' é imutável)
- Custo de título invisível (registrado no ledger como `credit_settled`)

### Teste/Eval que Prova
- **`tests/unit/test_title_service.py`**: 11 testes — `provisional_title` (truncamento, limite, vazio), `generate_llm_title` (sucesso, timeout, vazio), `apply_title_after_first_reply` (gerado persiste, manual não sobrescrito, falha mantém provisório, conversa não encontrada), crédito (ledger entry + audit)
- **`tests/unit/test_conversation_titles.py`**: 7 testes — POST com/sem título, GET inclui title_source, PATCH rename (200, 404, 401, empty title)
- **Route-level**: `POST /conversations` retorna `title_source`; `GET /conversations` inclui `title_source`; `PATCH /conversations/{id}/title` renomeia e define `title_source='manual'`
- **Audit events**: `conversation_titled` (source, model, tokens, word_count), `conversation_renamed` (actor, title)

### Evento de Auditoria Registrado
```json
{
  "event_name": "conversation_titled",
  "user_id": "<user>",
  "conversation_id": "<id>",
  "correlation_id": "<request-id>",
  "status": "succeeded",
  "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
  "event_metadata": {
    "source": "generated",
    "word_count": 3
  }
}
```

```json
{
  "event_name": "conversation_renamed",
  "user_id": "<actor>",
  "conversation_id": "<id>",
  "correlation_id": "<request-id>",
  "status": "succeeded",
  "event_metadata": {
    "title": "<novo título>"
  }
}
```

### Impacto em Custo/Latência
- **Backend**: título provisório é string manipulation (zero custo). Título gerado: ~10–40 tokens no modelo leve (~0.01 USD), ~1–2s de latência assíncrona (não afeta o first reply).
- **DB**: 2 colunas novas (`title_source`, `title_model`) + 1 index. Migração `008_conversation_title_source`.
- **Frontend**: lista mostra `title_source`; swap in-place quando o título gerado chega.

### Corte se Faltar Tempo
- **Geração de título por LLM**: pode ser cortada; manter apenas título provisório (truncamento de ~40 chars) — ainda melhor que "Conversa sem título" em toda a lista.
- **Endpoint de rename manual**: pode ser cortado se crítico (título gerado já resolve o requisito principal).