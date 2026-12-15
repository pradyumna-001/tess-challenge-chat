## [2026-12-15] Token de auth armazenado em sessionStorage (não localStorage)

- Decisão: O JWT de acesso é mantido apenas em `sessionStorage` do navegador, morrendo quando a aba é fechada.
- Alternativas consideradas:
  - A: Memory-only (estado React / variável de módulo) — mais seguro, mas exige re-login a cada recarregamento de página, prejudicando o UX do vídeo de demo.
  - C: localStorage — token sobrevive ao fechamento da aba/nav, mas superfície XSS maior e persistência além do pretendido para um MVP de auth mínimo.
- Fonte: ADR 003 (auth JWT + bcrypt, 30 min), decisão defendida por Gabriel (opção B: melhor UX para o vídeo de demo).
- Trade-off aceito: XSS pode ler o token de sessionStorage; aceito para o MVP em troca de UX de demo (token sobrevive a refresh da aba). Os requisitos obrigatórios do e-mail não incluem hardening contra XSS.
- Como o avaliador percebe: login persiste ao recarregar a aba, expira ao fechar; token nunca fica no código fonte nem em logs.
