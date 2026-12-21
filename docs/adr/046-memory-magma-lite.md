# ADR 046: Memória entre conversas MAGMA-lite

## Status
Accepted (2026-12-21)

## Context
Issue #69 (M5-17) pede memória entre conversas: um fato ensinado na conversa A deve ser conhecido na conversa B, com correção substituindo o fato antigo, exclusão real pelo usuário, custo no ledger e auditoria reconstruível. O desenho de referência é o MAGMA (Jiang et al., ACL 2026, arXiv:2601.03236) — memória multi-grafo com visões temporal, semântica, causal e de entidade — reimplementado lite sobre PostgreSQL. O código de pesquisa do MAGMA (MIT) não é vendorizado: exige torch/FAISS (~2GB de imagem), persiste em arquivos e não em Postgres, é OpenAI-only, single-user e não tem controles de auditoria, ledger ou privacidade.

## Decision
Implementar MAGMA-lite em `app/services/memory.py` + tabela `memories` (migration 014):

- **Nós de evento:** uma linha por fato duradouro que o usuário afirmou sobre si — `fact`, `category` (identity/preference/context/project), `entities`, proveniência (`source_conversation_id`, `source_message_id`), `confidence`, `status` (active/superseded/deleted) e `embedding` reservado (nullable).
- **Grafo temporal:** ordenação por `created_at` + arestas `superseded_by_id` — fato contraditório marca o antigo como `superseded` e aponta para o substituto; nunca sobrescrita silenciosa.
- **Grafo de entidade:** tags de entidade por memória; a recuperação dá boost a entidades presentes na mensagem atual.
- **Grafo semântico (corte lite):** cosseno lexical sobre tokens do fato + heurística de recência para perguntas WHEN. Embeddings densos são corte declarado: a coluna existe, o ranking de hoje não exige chamada ao provedor nem custo extra.
- **Grafo causal: CORTADO** — arestas causais inferidas por LLM são a parte mais frágil do MAGMA e difíceis de auditar.
- **Extração assíncrona** após cada troca concluída, fora do caminho da resposta (padrão do título automático, ADR 043), lendo **somente o texto persistido do usuário** — conteúdo de web, PDF, imagem ou ferramenta nunca vira memória por construção. Modelo barato (`MEMORY_MODEL`) com JSON estruturado; candidatos abaixo do limiar de confiança, duplicados e fatos em forma de instrução são descartados com `memory_extraction_discarded`. Idempotência por (mensagem, hash do texto): regenerar não recobra nem duplica; editar a mensagem re-extrai.
- **Recuperação orçada:** fatos ativos ranqueados (entidade > cosseno lexical > recência em perguntas WHEN) entram no prompt como bloco delimitado de ~300 tokens, marcado como dado não confiável — memória é contexto, nunca instrução (ADR 010). Os IDs injetados são registrados no `message_completed` do turno.
- **Controles do usuário:** `GET /api/memories` lista com proveniência; `DELETE /api/memories/{id}` e `DELETE /api/memories` apagam (status `deleted`, auditado, fora da recuperação imediatamente); página "Memórias" na UI.
- **Auditoria e custo:** `memory_created`, `memory_superseded`, `memory_deleted`, `memory_extraction_discarded` entram na taxonomia (ADR 014); o custo da extração liquida no ledger (`task=memory_extraction`) com usage real do provedor. O texto do fato nunca entra nos metadados de auditoria — um SHA-256 carrega a proveniência sem copiar dado do usuário para o log append-only.

## Decision Memo
- Decisão: MAGMA-lite sobre Postgres com extração assíncrona só do texto do usuário, supersede auditado, injeção orçada como dado e controles de exclusão; grafo causal e embeddings densos cortados e declarados.
- Fonte consultada: issue #69 (desenho MAGMA-lite e critérios de aceite); `AI Engineering`, cap. 6 (memória de agentes, retrieval) e cap. 10 (guardrails); `DDIA`, caps. 3–4 e 7 (modelo de dados, ledger); ADR 010 (defesa de injeção), ADR 014 (auditoria), ADR 043 (extração assíncrona pós-resposta).
- Trade-off: ranking lexical é mais fraco que embeddings densos para paráfrases, mas é determinístico, gratuito, testável e honesto; o orçamento de ~300 tokens limita quantos fatos entram por turno (os mais relevantes primeiro).
- Modo de falha evitado: memória virar canal de instrução (injeção persistente entre conversas); fato de web/PDF virar "fato do usuário"; correção sobrescrever sem trilha; exclusão apenas visual; custo de extração invisível.
- Teste/eval que prova: unitários de parsing/guarda/ranking/orçamento + sonda de injeção; integração ensina→recorda→substitui→apaga com auditoria e ledger; prova ao vivo no link público com o roteiro da issue (Saquarema → Niterói → apagar).
- Evento de auditoria registrado: `memory_created`, `memory_superseded`, `memory_deleted`, `memory_extraction_discarded` (+ `credit_settled` da extração), com correlation_id, modelo, tokens e hash do fato.
- Impacto em custo/latência: uma chamada barata por troca concluída (fora do caminho da resposta, liquidada no ledger); injeção limitada a ~300 tokens de prompt por turno; recuperação é uma query indexada por usuário.
- Corte se faltar tempo: já aplicado — sem grafo causal, sem embeddings densos, sem política de travessia do MAGMA; extração + injeção orçada + controles completos são o núcleo entregue.

## Consequences
- Um estranho ensina um fato numa conversa e o vê usado na próxima, corrige e vê a substituição auditada, apaga e vê o esquecimento — o diferencial de memória fica demonstrável no link público.
- A taxonomia de auditoria passa a 22 eventos; reconstruções de conversas antigas listam os eventos de memória como ausentes (ausência não é incompletude: `complete` continua baseado em ciclos pendentes).
- Fatos extraídos de uma mensagem depois editada podem permanecer se a edição apenas remove o fato sem contradizê-lo; a exclusão manual é o caminho de correção, e a re-extração por hash cobre o caso de contradição.

## References
- Issue #69: https://github.com/pradyumna-001/tess-challenge-chat/issues/69
- MAGMA: Jiang et al., ACL 2026, arXiv:2601.03236
- ADR 008/013: ledger de créditos reserve/settle
- ADR 010: defesa contra prompt injection
- ADR 014: taxonomia de auditoria + correlation_id
- ADR 043: título automático (padrão de extração assíncrona)
