# Templates para agentes — Desafio Tess

Use estes templates para manter as respostas dos agentes curtas, comparáveis e auditáveis.

## 1. Decision memo

```markdown
# Decisão: <título curto>

**Requisito do desafio:** <chat/tools/vision/pdf/compartilhamento/deploy/compactação/créditos/auditoria/mcp>

**Decisão:** <o que será feito>

**Fonte consultada:** <livro/capítulo ou doc oficial>

**Trade-off:** <o que ganhamos e o que perdemos>

**Modo de falha evitado:** <falha concreta>

**Teste/eval:** <como provar que funciona>

**Evento de auditoria:** <nome do evento e campos mínimos>

**Impacto em custo/latência:** <tokens, chamadas externas, tempo esperado>

**Corte se faltar tempo:** <o que sai sem quebrar o requisito>
```

## 2. Brief de tarefa para agente

```markdown
# Tarefa: <nome>

**Objetivo demonstrável:** <o que o avaliador verá funcionando>

**Requisito:** <requisito do desafio>

**Fontes a consultar:** <livros/docs>

**Escopo incluído:**
- <item>

**Fora de escopo:**
- <item>

**Critérios de aceite:**
- [ ] Funciona no link público ou em ambiente equivalente ao público.
- [ ] Erro principal é tratado e visível.
- [ ] Há teste/eval registrado.
- [ ] Há evento de auditoria quando aplicável.
- [ ] Custo/latência foram medidos ou estimados com fonte.

**Evidência esperada:** <teste, log, print, trecho de vídeo ou README>
```

## 3. Relatório de eval

```markdown
# Eval: <nome>

**Pergunta:** <o que este eval prova?>

**Cenário:** <entrada, usuário, conversa, arquivo/tool>

**Resultado esperado:** <comportamento correto>

**Resultado observado:** <o que aconteceu>

**Métricas:** <sucesso/falha, latência, tokens/créditos, fonte citada, erro>

**Auditoria:** <eventos gerados>

**Veredito:** passou / falhou / passou com limite

**Limite conhecido:** <o que ainda não está provado>
```

## 4. Especificação de evento de auditoria

```markdown
# Evento: <nome_do_evento>

**Quando dispara:** <momento exato>

**Ator:** <usuário/sistema/tool/provedor>

**Campos mínimos:**
- event_id
- correlation_id
- user_id
- conversation_id
- message_id (se aplicável)
- model/tool (se aplicável)
- status: success | failure | blocked | degraded
- tokens_in/tokens_out/credits (se aplicável)
- latency_ms
- error_code (se aplicável)
- created_at

**Não registrar:** segredos, tokens de acesso, PII desnecessária, conteúdo sensível bruto.

**Pergunta que este evento responde:** <o que o avaliador consegue reconstruir>
```

## 5. Seção de decisões do README

```markdown
## Decisões de arquitetura

### <Decisão 1>
Escolhi <abordagem> porque <razão ligada ao requisito>. O trade-off é <perda/limite>. A alternativa descartada foi <alternativa>, porque <motivo>. A evidência está em <teste/vídeo/auditoria>.

### <Decisão 2>
Escolhi <abordagem> porque <razão>. O risco principal é <risco>; mitiguei com <guardrail> e provei com <eval>.

## O que ficou fora

- <item>: ficou fora porque <tempo/risco/dependência>. Se houvesse mais tempo, o próximo passo seria <passo>.
```

## 6. Roteiro de vídeo de 3 minutos

```markdown
# Vídeo — roteiro

0:00–0:20 — Abrir link público, mostrar login/entrada e duas conversas persistidas.
0:20–0:50 — Usar tool web/scraping; mostrar fonte citada e resposta fundamentada.
0:50–1:20 — Enviar imagem ou PDF; mostrar proveniência (página/trecho ou limite declarado).
1:20–1:50 — Mostrar conversa longa/compactação; fazer pergunta que prova continuidade.
1:50–2:20 — Mostrar créditos/tokens, cap e auditoria reconstruindo o fluxo.
2:20–2:45 — Compartilhar conversa, abrir como visitante, revogar e mostrar bloqueio.
2:45–3:00 — Fechar com decisões, limites e o que ficou fora.
```

## 7. Relatório de bloqueio

```markdown
# Bloqueio: <título>

**Impacto:** <qual requisito/marco está ameaçado>

**O que já foi tentado:** <tentativas e resultados>

**Fonte consultada:** <livro/doc>

**Opção A:** <caminho> — consequência: <...>
**Opção B:** <caminho> — consequência: <...>

**Recomendação:** <opção e por quê>

**Se Gabriel não responder:** <alternativa segura que protege a entrega>
```

## 8. Checklist final de entrega

```markdown
# Entrega Tess — checklist final

- [ ] Link público abre em janela anônima/conta nova.
- [ ] Chat cria e persiste múltiplas conversas.
- [ ] Tool web/scraping funciona e cita fonte.
- [ ] Falha de tool é tratada sem travar o chat.
- [ ] Imagem/vision funciona com limite declarado.
- [ ] PDF funciona com página/trecho ou limite declarado.
- [ ] Compactação dispara e a conversa continua coerente.
- [ ] Créditos/tokens são contabilizados; cap bloqueia/degrada.
- [ ] Auditoria reconstrói um fluxo completo.
- [ ] Link compartilhado abre para visitante e bloqueia após revogação.
- [ ] README explica decisões, evals, limites e cortes.
- [ ] Vídeo mostra os critérios na ordem certa.
- [ ] Nenhum segredo aparece em repo, README, logs ou vídeo.
```
