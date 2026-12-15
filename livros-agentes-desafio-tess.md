# Livros principais para agentes consultarem no desafio Tess

Contexto: desafio técnico da Tess com entrega em **quarta, 16/12/2026, às 12h (Brasília)**. Gabriel implementa; os agentes consultam esta biblioteca para decisões de arquitetura, cortes de escopo, testes/evals, README e roteiro de demonstração. Isto não é código do desafio: é a base de consulta para desenvolver com critério.

## Biblioteca mínima (ordem de prioridade)

### 1. AI Engineering — Chip Huyen
**Papel no desafio:** livro principal. É a referência para construir aplicações com foundation models sem cair em demo frágil.

Consultar principalmente:
- **Cap. 3 — Evaluation Methodology:** como avaliar saídas abertas, AI-as-judge, correlação com avaliação humana.
- **Cap. 4 — Evaluate AI Systems:** critérios de avaliação, seleção de modelo, pipeline de avaliação, custo/latência como critério.
- **Cap. 5 — Prompt Engineering:** estrutura de prompts, decomposição, defesa contra prompt injection, versionamento de prompts.
- **Cap. 6 — RAG and Agents:** arquitetura RAG, retrieval, tools, planejamento, modos de falha de agentes, avaliação de agentes e memória.
- **Cap. 9 — Inference Optimization:** latência, throughput, cache, custo por token e trade-offs de inferência.
- **Cap. 10 — AI Engineering Architecture and User Feedback:** guardrails, gateway de modelos, cache, observabilidade e feedback.

Usar para decidir: prompt vs RAG vs agente; como avaliar o chat; como desenhar tools; como compactar memória; como medir custo/latência; como narrar decisões no README.

Não usar para: detalhes atuais de API de provedor. Para API, valem as docs oficiais do provedor/framework.

### 2. Designing Machine Learning Systems — Chip Huyen
**Papel no desafio:** produção e operação. Evita que o projeto seja só um protótipo bonito.

Consultar principalmente:
- **Cap. 3 — Data Engineering Fundamentals:** fontes, formatos, modelos de dados, armazenamento e fluxo de dados.
- **Cap. 6 — Model Development and Offline Evaluation:** baselines, métodos de avaliação e versionamento de experimentos.
- **Cap. 7 — Model Deployment and Prediction Service:** padrões de deployment e serviço de predição.
- **Cap. 8 — Data Distribution Shifts and Monitoring:** monitoramento, observabilidade, falhas e degradação em produção.
- **Cap. 9 — Continual Learning and Test in Production:** testes em produção, shadow/canary/A-B quando fizer sentido.
- **Cap. 10 — Infrastructure and Tooling for MLOps:** plataforma, ferramentas e operação.
- **Cap. 11 — The Human Side of Machine Learning:** UX, responsabilidade e impacto humano.

Usar para decidir: deploy público, health checks, monitoramento mínimo, logs úteis, testes como usuário estranho, critérios de aceite e o que registrar para avaliação posterior.

### 3. Designing Data-Intensive Applications — Martin Kleppmann
**Papel no desafio:** base de dados e rastreabilidade. É o livro que sustenta persistência, auditoria, ledger de créditos e estado da conversa.

Consultar por tema:
- **Modelos de dados e linguagens de consulta:** entidades do chat, relações, padrões de acesso.
- **Armazenamento e recuperação:** índices, leitura/escrita, trade-offs de persistência.
- **Codificação e evolução:** versionamento de eventos, mensagens, configurações e estados de ferramentas.
- **Transações:** invariantes do ledger de créditos e operações que não podem ficar pela metade.
- **Consistência e consenso:** quando leitura precisa refletir escrita imediatamente e quando pode tolerar atraso.
- **Processamento em lote e em fluxo:** reconstrução de estado, agregações de uso, auditoria e relatórios.

Usar para decidir: schema conceitual, eventos append-only, correlação entre mensagens/tools/auditoria, reconstrução de conversa após compactação, revogação de links compartilhados e contabilidade de créditos.

### 4. Hands-On Large Language Models — Jay Alammar & Maarten Grootendorst
**Papel no desafio:** intuição prática de tokens, embeddings, busca semântica, RAG e multimodalidade.

Consultar principalmente:
- **Cap. 2 — Tokens and Embeddings:** tokenização, embeddings de texto/documentos e limites práticos de contexto.
- **Cap. 6 — Prompt Engineering:** uso prático de prompts em aplicações.
- **Cap. 7 — Advanced Text Generation Techniques and Tools:** geração avançada e ferramentas.
- **Cap. 8 — Semantic Search and Retrieval-Augmented Generation:** dense retrieval, reranking, métricas de retrieval e RAG fundamentado.
- **Cap. 9 — Multimodal Large Language Models:** base para imagem/vision e entrada multimodal.

Usar para decidir: como tratar PDFs e páginas web como fontes recuperáveis; quando usar embeddings; como citar trechos; como avaliar retrieval; como lidar com imagens sem perder proveniência.

### 5. LLMOps: Managing Large Language Models in Production — Abi Aryan
**Papel no desafio:** governança operacional de LLM: monitoramento, avaliação, auditoria de segurança, custo e bagunça real de agentes/RAG/prompts em produção.

Usar para decidir: quais métricas acompanhar além de “funcionou na demo”; como registrar falhas de agentes; como auditar segurança; como controlar custo; como pensar maturidade operacional do sistema.

Combinar com: docs oficiais de observabilidade do provedor e do framework escolhido.

### 6. Build a Large Language Model (From Scratch) — Sebastian Raschka
**Papel no desafio:** entendimento do modelo por dentro, especialmente tokens, atenção, geração e limites de contexto.

Usar para decidir: por que compactação perde informação; por que contagem de tokens não é detalhe; como explicar no README que o sistema respeita janela de contexto sem fingir memória infinita.

Não usar para: arquitetura de produto. Ele explica o modelo, não o sistema completo.

### 7. Release It! — Michael T. Nygard + Site Reliability Workbook — Google
**Papel no desafio:** resiliência e operação sob falha.

Usar para decidir: timeouts em scraping/tools, retries com limite, circuit breakers, bulkheads, SLOs mínimos, alertas e comportamento quando uma fonte externa cai.

Esses livros evitam o erro clássico do desafio: tool externa trava, o chat inteiro trava junto.

### Apoio pontual
- **Prompt Engineering for LLMs** — Berryman & Ziegler: saídas estruturadas, tool calling e desenho de prompts robustos.
- **Building Secure and Reliable Systems** — Google: compartilhamento de conversas, autorização, links revogáveis e design seguro.
- **Designing Large Language Model Applications** — Suhas Pai: padrões de arquitetura LLM e modos de falha.
- **Docs oficiais MCP/provedores/frameworks:** obrigatórias para qualquer detalhe de API, autenticação, limites e formatos atuais.

## Mapa requisito → fontes que o agente deve consultar

| Requisito do desafio | Fontes primárias | Perguntas que o agente deve responder antes de propor solução |
|---|---|---|
| Múltiplas conversas com histórico persistido | DDIA; Designing ML Systems cap. 3; AI Engineering cap. 10 | Quais entidades e invariantes existem? Como reconstruir o estado da conversa? O que é append-only? |
| Tools com internet e scraping | AI Engineering cap. 6; Hands-On LLMs caps. 7–8; Release It! | Qual é o contrato da tool? Timeout? Fonte citada? Fallback? Como tratar prompt injection vindo da página? |
| Imagens e vision | Hands-On LLMs cap. 9; AI Engineering cap. 6 (RAG beyond texts); docs do provedor | A imagem vira entrada multimodal ou descrição indexável? Como citar o que foi visto? Qual o custo em tokens? |
| PDFs no chat | Hands-On LLMs caps. 2, 8 e 9; DDIA (armazenamento/evolução) | Extração por página? OCR quando necessário? Chunk com página? Resposta cita página/trecho? |
| Compartilhar conversa | DDIA; Building Secure and Reliable Systems; Designing ML Systems cap. 11 | Link é só leitura? Revogável? Expira? Quem pode revogar? O compartilhamento entra na auditoria? |
| Deploy em nuvem com link público | Designing ML Systems caps. 7, 9, 10; SRE Workbook; AI Engineering cap. 10 | O link funciona como estranho? Segredos fora do repo? Health check? Rollback simples? |
| Persistência de usuários, conversas, mensagens, settings, tools e estados | DDIA; Designing ML Systems cap. 3 | Quais dados são fonte de verdade? Quais são derivados? Como versionar settings e estados de tools? |
| Compactação automática sem interromper o chat | AI Engineering cap. 6 (Memory) e caps. 3–4 (avaliação); Raschka; DDIA | Qual gatilho dispara? O que fica literal? O que vira resumo? Como avaliar perda de qualidade depois? |
| Cap de créditos/tokens com contabilização | AI Engineering caps. 4 e 9; LLMOps; DDIA (transações/ledger) | Mede uso real por chamada? Reserva e liquida? O que acontece ao bater o cap? Audita por usuário/tool/modelo? |
| Auditoria completa de fluxos/eventos | DDIA; Designing ML Systems cap. 8; LLMOps; SRE | Qual é a taxonomia de eventos? Há correlation ID? Dá para reconstruir uma conversa e suas tools? PII é mascarada? |
| MCP e conectores externos | AI Engineering cap. 6; LLMOps; docs oficiais MCP | Qual é a fronteira do servidor MCP? Escopos de auth? Allowlist de tools? Chamadas externas são auditadas? |

## Protocolo de consulta para os agentes

Antes de propor arquitetura, corte ou teste, o agente deve recuperar e citar:

1. **Um princípio** de livro (ex.: AI Engineering, cap. 6, memória de agentes).
2. **Um modo de falha** (ex.: tool sem timeout; compactação sem avaliação; link compartilhado sem revogação).
3. **Um teste/eval** que prove o comportamento (ex.: conversa longa continua após compactação; cap bloqueia nova chamada; link revogado retorna acesso negado).
4. **Um evento de auditoria** que será registrado (ex.: `tool_call_failed`, `compaction_completed`, `credit_cap_reached`, `share_revoked`).

Formato de resposta esperado do agente:

```text
Decisão:
Fonte consultada:
Trade-off:
Modo de falha evitado:
Teste/eval:
Evento de auditoria:
Impacto em custo/latência:
```

## Hierarquia de fontes

1. **Brief do desafio e decisões do Gabriel** — verdade do projeto.
2. **Livros desta biblioteca** — princípios, trade-offs e modos de falha.
3. **Docs oficiais atuais** — APIs, limites, autenticação, MCP, deploy.
4. **Blogs/tutoriais** — exemplos apenas; nunca autoridade final.

Regra dura: livro não sobrescreve doc oficial atual. Se o livro disser um padrão e a doc do provedor disser outra assinatura/limite, o agente segue a doc e registra o trade-off.

## Como ingerir nos agentes

- Se houver PDF/EPUB próprio ou licenciado, indexar por seção/capítulo com metadados: livro, capítulo, seção, página, tags, tipo de afirmação e requisito do desafio.
- Se não houver o texto completo, indexar apenas: sumário, notas próprias, resumos derivados e links oficiais. Não inventar citações.
- Separar chunks em: `principle`, `pattern`, `failure_mode`, `eval`, `checklist`, `cost_latency`, `security`.
- Cada chunk deve ter `challenge_requirement` para o agente recuperar pelo requisito certo.

Arquivo de sementes para ingestão: `fontes-agentes-desafio-tess.jsonl` na mesma pasta.

## Prompt curto para colar nos agentes

```text
Você é um par sênior de AI engineering. Antes de propor arquitetura, corte de escopo ou teste para o desafio Tess, consulte a biblioteca de livros indexada e as docs oficiais atuais.

Para cada decisão, responda com: decisão, fonte consultada (livro/capítulo ou doc oficial), trade-off, modo de falha evitado, teste/eval, evento de auditoria e impacto em custo/latência.

Priorize: resultado no ar, agentes que executam tools com erro tratado, memória/compactação que não quebra a conversa, governança de créditos/tokens, auditoria reconstruível e narrativa clara de decisões.

Nunca trate livro como doc de API. Nunca proponha feature sem eval mínimo, timeout, permissão e evento de auditoria quando aplicável.
```

## Cortes que a biblioteca sustenta

Se o tempo apertar, os livros apontam para esta ordem de proteção:

1. **Núcleo impecável:** chat persistido, deploy público, tools com erro tratado.
2. **Governança visível:** compactação avaliada, créditos medidos com cap, auditoria reconstruível.
3. **Multimodal sólido e simples:** imagem/PDF com proveniência e limites claros.
4. **Compartilhamento seguro:** leitura, revogação e auditoria.
5. **Diferencial só depois:** MCP/conectores quando o núcleo e a governança já estiverem de pé.
