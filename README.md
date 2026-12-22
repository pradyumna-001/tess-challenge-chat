# Trilha

**Demo ao vivo:** https://tess-challenge-chat-production.up.railway.app

## Conta demo

A demo pública roda com uma conta semeada de teto baixo, para qualquer pessoa testar sem transformar as chaves do provedor em vetor de abuso:

- **E-mail:** definido pelo dono da demo na variável `SEED_ADMIN_EMAIL` do deploy.
- **Senha:** definida pelo dono da demo (variável `SEED_ADMIN_PASSWORD` do deploy) — _placeholder: a senha pública da demo é publicada aqui pelo dono quando a rotação for concluída; ela não fica commitada no repositório antes disso._ Quem preferir pode criar a própria conta pela tela de cadastro.
- **Teto de créditos da demo:** US$ 5,00 (`SEED_DEMO_CAP_CENTS=500`), aplicado a cada deploy; contas novas de cadastro próprio começam com US$ 2,00 (`CREDIT_DEFAULT_CAP_CENTS=200`). Ao atingir o teto, novos turnos são recusados com mensagem legível e o evento `credit_cap_reached` entra na auditoria.
- **Rate limit (Redis):** login 10/min por IP, cadastro 5/hora por IP e chat 20 turnos/hora por usuário (todos configuráveis por ambiente); acima do limite a resposta é HTTP 429 com `Retry-After` e evento `rate_limit_exceeded` na auditoria. Se o Redis estiver fora, o limitador falha aberto (a demo continua no ar) e o teto de créditos segue valendo.
- **Rotação:** trocar `SEED_ADMIN_PASSWORD` e redeployar rotaciona a senha da conta demo — a senha antiga deixa de funcionar no deploy seguinte.

Chat com agentes, ferramentas externas e auditoria completa — cada turno registrado com eventos, tokens e custo, visível para o próprio usuário.

A Trilha nasceu de uma convicção simples: **IA em produção precisa provar o que fez.** Por isso cada conversa persiste em PostgreSQL, cada ferramenta opera sob um contrato estrito (input validado, timeout, erro tipado, citação obrigatória) e cada turno gera uma trilha de auditoria reconstruível — sem abrir o banco.

[![Vídeo de demonstração (47s)](https://img.youtube.com/vi/a6LtWj2siP8/hqdefault.jpg)](https://youtube.com/shorts/a6LtWj2siP8)

---

## O que funciona hoje

- **Conversas múltiplas com histórico persistido** — PostgreSQL + SQLAlchemy async; lista de conversas, renomear, excluir; o histórico sobrevive a reload sem misturar conversas.
- **Streaming com markdown íntegro** — respostas em SSE com markdown renderizado durante o streaming e idêntico após reload; botão "Parar geração" mantém a resposta parcial.
- **Ferramentas sob contrato estrito:**
  - Busca na web (Tavily) — o modelo só busca para perguntas sensíveis ao tempo; quando as fontes não sustentam uma resposta, ele declara em vez de inventar. Cada chamada é auditada.
  - Scraping (Tavily Extract) — dispara e audita no link público; a citação do conteúdo extraído ainda não é consistente nas respostas (ver Roadmap).
  - Calculadora determinística e data/hora — provadas ao vivo (17×23+5 = 396) com eventos de auditoria.
  - Upload de imagem/PDF — `POST /api/upload` no ar: anexa PNG/PDF com preview, validado e auditado no servidor.
- **Auditoria por conversa** — o botão "Auditoria" reconstrói a conversa turno a turno: eventos, ferramenta chamada, tokens de entrada/saída, custo e latência, com totais por conversa. É a prova central do produto: qualquer turno pode ser reconstruído a partir da trilha, sem acesso ao banco.
- **Contabilização de créditos** — uso real por chamada (tokens de prompt/completion) registrado em ledger reserve/settle e visível no painel de auditoria. O bloqueio por teto está implementado; a demonstração do bloqueio ainda não foi executada.
- **Autenticação** — JWT + bcrypt, com conta demo semeada para a demonstração pública.
- **Título automático de conversa** — a primeira troca gera um título curto para a conversa (com título provisório imediato e evento de auditoria `conversation_titled`); provado ao vivo no link público.
- **Estados cuidados** — tela de boas-vindas, conversa não encontrada com caminho de volta, erros legíveis sem códigos crus.
- **Deploy** — container Docker único no Railway (FastAPI serve API + frontend React), health check profundo em `/api/health` (banco, Redis, LLM, ferramentas).
- **Memória entre conversas (MAGMA-lite)** — fatos que o usuário afirma sobre si são extraídos fora do caminho da resposta, com proveniência e custo no ledger, e injetados em conversas novas como bloco delimitado de dados (nunca instruções) dentro de um orçamento de tokens. Correções substituem fatos antigos com trilha de auditoria (`memory_superseded`); a página "Memórias" lista, apaga um fato ou apaga todos. Desenho inspirado no MAGMA (Jiang et al., ACL 2026, arXiv:2601.03236) sem vendorizar o código de pesquisa: grafo causal cortado, ranking semântico denso substituído por cosseno lexical + entidade/recência (ADR 046).
- **Arquitetura documentada** — 47 ADRs em `docs/adr/`.

## Roadmap

- **Análise de imagem e PDF pelo modelo** — o upload já funciona; falta passar o payload ao modelo de visão.
- **Citação confiável no scraping** — fazer as respostas citarem o conteúdo extraído, com fallback para URL morta.
- **Compartilhamento de conversas** — link somente-leitura (schema `shares` pronto).
- **Compactação automática de histórico** — tabela `compaction_snapshots` pronta; gatilho e prova pendentes.
- **MCP e conectores** — suporte a MCP e conectores externos (Drive, Gmail).

## Arquitetura

```mermaid
graph TD
    subgraph Client ["Client (Browser)"]
        UI[React TS / Vite]
    end

    subgraph Backend ["Backend (FastAPI)"]
        API[API Routes]
        GRAPH[LangGraph StateGraph]
        AUTH[Auth - JWT + bcrypt]
        SSE[SSE Streaming]
    end

    subgraph External ["External Services"]
        NIM[NVIDIA NIM<br/>nemotron-3.5-super-vl-120b-a12b<br/>LLM + Vision + Tools]
        TAVILY[Tavily<br/>Web Search + Scrape]
    end

    subgraph Data ["Data Layer"]
        DB[(PostgreSQL<br/>16 tables)]
        REDIS[(Redis<br/>Celery + SSE)]
    end

    UI <==>|HTTPS/SSE| API
    API --> AUTH
    API --> GRAPH
    GRAPH --> SSE
    GRAPH -->|tool calls| NIM
    GRAPH -->|tool calls| TAVILY
    GRAPH <==>|read/write| DB
    GRAPH <==>|pub/sub| REDIS
    NIM -->|usage tokens| GRAPH
    style UI fill:#e1f5e1,stroke:#333
    style API fill:#e3f2fd,stroke:#333
    style NIM fill:#fff3e0,stroke:#333
    style DB fill:#e8f5e9,stroke:#333
```

**Modelo de dados (16 tabelas):**
`users`, `conversations`, `messages`, `message_parts`, `documents`, `document_chunks`, `tool_definitions`, `tool_calls`, `shares`, `credit_accounts`, `credit_ledger_entries`, `audit_events`, `compaction_snapshots`, `settings`, `mcp_tool_registry`, `memories`

**Princípio:** núcleo relacional transacional + eventos append-only + derivados reconstruíveis. Derivados podem ser apagados e regenerados; a fonte da verdade nunca depende de derivados.

A trilha de auditoria usa `audit_events` append-only com `correlation_id` por turno e taxonomia fixa de eventos (`message_sent`, `tool_call_started`, `tool_call_succeeded`, `tool_call_failed`, `credit_settled`, `document_uploaded`, entre outros), cada um com tokens, custo e latência — é o que alimenta o painel "Auditoria" da interface.

## Decisões-chave

Todas as decisões de arquitetura estão registradas em `docs/adr/` (formato: Status / Contexto / Decisão / Justificativa / Consequências / Opções consideradas / Conformidade / Notas / Referências). As mais consequentes:

| ADR | Decisão | Trade-off |
|---|---|---|
| 001 | Stack: LangGraph + FastAPI + React TypeScript | 2 serviços; simples de depurar |
| 002 | LLM: NVIDIA NIM + nemotron-3.5-super-vl-120b-a12b | ~40 RPM no free tier; fallback necessário |
| 003 | Auth: JWT (HS256) + bcrypt | Sem revogação até expirar |
| 005 | Compactação: híbrida preservar+resumir | Perde nuances do resumo |
| 008 | Créditos: reserve/settle atômico, uso por chamada | Complexidade de atomicidade transacional |
| 014 | Auditoria: correlation_id + taxonomia fixa | Tabela append-only cresce |
| 018 | Deploy: container Docker único | Ponto único de falha (aceitável para a demo) |
| 019 | Banco: PostgreSQL + SQLAlchemy async + Alembic | Mais setup que SQLite |
| 020 | Streaming: SSE | Limites de conexão do navegador |
| 027 | Schema: Alembic-first, 14 tabelas | Mais trabalho inicial |
| 030 | Health check: profundo (DB+Redis+LLM+ferramentas) | Mais lento que só-banco |
| 046 | Memória entre conversas MAGMA-lite: extração auditada, supersede, injeção orçada | Ranking lexical em vez de embeddings densos; grafo causal cortado |

Veja `docs/adr/` para todas as decisões.

## Stack

LangGraph + FastAPI · React com TypeScript · PostgreSQL (SQLAlchemy async + Alembic) · Redis · container único · NVIDIA NIM · Tavily

## Deploy

**Plataforma:** Railway — container Docker único com PostgreSQL e Redis gerenciados.

**Demo ao vivo:** https://tess-challenge-chat-production.up.railway.app

**Health check:** `GET /api/health` retorna `{"status": "ok", "dependencies": {"db": "ok", "redis": "ok", "llm": "ok", "tools": "ok"}}` (HTTP 200 com todas as dependências acessíveis; HTTP 503 degradado quando alguma está fora).

**Configuração:** `railway.toml` na raiz (build Docker, health path `/api/health`, restart `on_failure`). Migrações rodam na subida do container (`alembic upgrade head` no CMD do Dockerfile).

**Variáveis de ambiente (no painel do Railway, nunca commitadas):**
- `DATABASE_URL` — PostgreSQL async gerenciado
- `MIGRATION_DATABASE_URL` — PostgreSQL sync (Alembic)
- `SECRET_KEY` — chave de assinatura JWT
- `NVIDIA_API_KEY` — NVIDIA NIM
- `TAVILY_API_KEY` — busca/scraping Tavily
- `REDIS_URL` — Redis gerenciado
- `ENVIRONMENT=production`

## Como rodar localmente

```bash
# 1. Copie o template de ambiente
cp .env.example .env
# Edite .env com valores reais (nunca commite .env)

# 2. Suba a infraestrutura
docker-compose up -d

# 3. Rode as migrações
alembic upgrade head

# 4. Suba o backend
uvicorn app.main:app --reload --port 8000

# 5. Suba o frontend (se separado)
cd frontend && npm install && npm run dev  # porta 5173
```

**Variáveis necessárias (sem segredos reais):**
- `DATABASE_URL` — PostgreSQL async (local) / gerenciado (deploy)
- `NVIDIA_API_KEY` — NVIDIA NIM (não commitar)
- `NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1`
- `NVIDIA_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b`
- `NVIDIA_FALLBACK_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b`
- `SECRET_KEY` — assinatura JWT (não commitar)
- `REDIS_URL` — Redis (local) / gerenciado (deploy)
- `TAVILY_API_KEY` — busca/scraping (não commitar)
- `RAILWAY_TOKEN` — token de deploy (não commitar)

## Conector Google Drive (issue #46)

Read-only, por usuário, revogável e auditado. Para ativar: crie um cliente
OAuth 2.0 (Web) no Google Cloud com a Drive API habilitada, registre o
redirect `https://<dominio>/api/connectors/google-drive/callback` e defina
`GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` e
`GOOGLE_OAUTH_REDIRECT_URI` no ambiente. Sem essas variáveis o conector
fica desligado (`configured=false`). Tokens são criptografados em repouso
e apagados na revogação; nenhum segredo vai para o repositório.
