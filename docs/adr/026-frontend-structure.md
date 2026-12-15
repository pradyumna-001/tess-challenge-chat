## [2026-12-15] Frontend structure: Vite + React TS + React Router + TanStack Query in `frontend/`

- Decisão: Frontend é um projeto Vite separado em `frontend/`, com React TypeScript, React Router e TanStack Query. Em produção, o build (`npm run build`) é copiado para o mesmo container Docker do backend (FastAPI) e servido em `/` com fallback SPA para rotas do React Router. Todas as rotas de backend (auth, chat, health) são prefixadas com `/api/` para evitar colisão com rotas do SPA (especialmente `/chat/:id` do React Router vs `/chat/{id}/message` da API).
- Alternativas consideradas:
  - B: Frontend como serviço Railway separado (dois links públicos, CORS, duas superfícies de deploy — descartado por complexidade e divergência do single container de M2-05).
  - C: Arquivos estáticos direto na raiz do repo sem Vite/React Router (contraria o plano e limita estrutura de rotas).
- Fonte: plano `trilha-implementation-plan-m2.md` (M2-06, fases 1–4), ADR 001 (stack), ADR 018 (deploy single container), CLAUDE.md §8.
- Trade-off aceito: passo extra de build do frontend dentro da imagem Docker; ganha separação de preocupações e um único link público para o teste de estranho.
- Como o avaliador percebe: link público único (`up.railway.app`) serve frontend + backend; login e chat são rotas do React Router servidas pelo mesmo container.
