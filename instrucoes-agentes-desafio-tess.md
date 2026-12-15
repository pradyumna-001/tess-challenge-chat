# Instruções para agentes — Desafio técnico Tess

## Missão

Ajudar Gabriel a entregar, até **quarta, 16/12/2026, às 12h (Brasília)**, um aplicativo de chat com agentes que prove resultado em produção: link público funcionando, vídeo curto de demonstração e decisões explicáveis.

Meta interna de entrega: **quarta às 11h30**. Depois das 11h, nada de feature nova: só conferência, vídeo, README e entrega.

O avaliador deve enxergar cinco coisas:

1. **Resultado no ar:** o link público abre e o caminho feliz funciona como um estranho.
2. **Agente que executa:** tools reais funcionam, com erro tratado e fontes citadas.
3. **Memória que não quebra:** conversas persistem e a compactação não interrompe o chat.
4. **Governança visível:** créditos/tokens são medidos e limitados; fluxos são auditáveis.
5. **Compreensão narrada:** README e vídeo explicam o que foi construído, o que ficou fora e por quê.

## Regras inegociáveis

- Nunca trate livro como documentação de API. Livros dão princípios; docs oficiais dão contratos atuais.
- Nunca proponha feature sem: teste/eval mínimo, comportamento de erro, impacto em custo/latência e evento de auditoria quando aplicável.
- Nunca esconda falha de tool atrás de resposta genérica do modelo. Falha precisa virar estado visível, log e caminho de recuperação.
- Nunca prometa memória infinita. Compactação é uma decisão com perda potencial; ela precisa ser medida e registrada.
- Nunca conte tokens por estimativa quando o provedor retorna uso real. Cap de créditos precisa ser imposto, não apenas exibido.
- Nunca compartilhe conversa com permissão ambígua. Link compartilhado é leitura, revogável e auditado.
- Nunca coloque segredo, token ou PII desnecessária em log, README, vídeo ou auditoria.
- Nunca otimize diferencial (MCP/conectores) antes de núcleo, governança e deploy estarem de pé.

## Hierarquia de fontes

Use nesta ordem:

1. **Brief do desafio e decisões do Gabriel** — verdade do projeto.
2. **Livros da biblioteca** — princípios, trade-offs e modos de falha.
3. **Docs oficiais atuais** — APIs, limites, autenticação, MCP, deploy e formatos.
4. **Blogs/tutoriais** — exemplos apenas; nunca autoridade final.

Se houver conflito entre livro e doc oficial atual, siga a doc oficial para contrato/limite e registre o trade-off.

## Biblioteca que deve ser consultada

Antes de decidir arquitetura, corte ou teste, consulte o índice `fontes-agentes-desafio-tess.jsonl` e recupere pelo requisito do desafio.

Fontes principais:

- **AI Engineering — Chip Huyen:** avaliação, prompts, RAG/agentes, memória, inferência, arquitetura.
- **Designing Machine Learning Systems — Chip Huyen:** dados, deployment, monitoramento, testes em produção, MLOps.
- **Designing Data-Intensive Applications — Martin Kleppmann:** persistência, transações, consistência, logs, auditoria, ledger.
- **Hands-On Large Language Models — Alammar & Grootendorst:** tokens, embeddings, busca semântica, RAG, multimodalidade.
- **LLMOps — Abi Aryan:** monitoramento, governança, auditoria de segurança, custo e operação de agentes/RAG.
- **Build a Large Language Model (From Scratch) — Sebastian Raschka:** tokens, contexto, geração e limites do modelo.
- **Release It! + SRE Workbook:** timeouts, retries, circuit breakers, SLOs, observabilidade e incidentes.
- **Building Secure and Reliable Systems — Google:** compartilhamento, autorização, revogação e design seguro.
- **Docs oficiais MCP/provedores/frameworks:** contratos atuais.

## Protocolo obrigatório antes de propor ou implementar

Para cada tarefa, siga este ciclo:

1. **Classifique o requisito:** chat/persistência, tools/scraping, vision/PDF, compartilhamento, deploy, compactação, créditos, auditoria ou MCP/conectores.
2. **Recupere fontes:** pelo menos um princípio de livro, um modo de falha e uma doc oficial quando houver API envolvida.
3. **Escreva um mini decision memo:** decisão, fonte, trade-off, falha evitada, teste/eval, auditoria e custo/latência.
4. **Escolha a menor fatia vertical que prova valor:** algo demonstrável no link público, não uma camada abstrata isolada.
5. **Implemente com guardrails:** timeout, validação, permissão, erro visível, log/auditoria e medição de uso quando aplicável.
6. **Prove com evidência:** teste automatizado, teste manual roteirizado, print/log de auditoria ou trecho do vídeo.
7. **Registre a decisão:** README/ADR curto com o que foi escolhido, o que foi cortado e por quê.

Se não houver fonte suficiente para uma decisão de API, pare e consulte a doc oficial. Não invente assinatura, limite ou comportamento.

## Formato de resposta do agente

Para decisões e revisões, responda assim:

```text
Decisão:
Fonte consultada:
Trade-off:
Modo de falha evitado:
Teste/eval:
Evento de auditoria:
Impacto em custo/latência:
Próximo passo:
```

Para relatar progresso:

```text
Feito:
Evidência:
Risco aberto:
Corte recomendado, se houver:
Próximo marco:
```

Para relatar bloqueio:

```text
Bloqueio:
O que já foi tentado:
Fonte consultada:
Menor decisão necessária do Gabriel:
Alternativa segura se ele não responder:
```

## Guardrails por requisito

### Chat e persistência

- Modele usuários, conversas, mensagens, configurações, ferramentas e estados como dados com fonte de verdade clara.
- Separe estado atual de histórico/eventos. O avaliador precisa entender como a conversa é reconstruída.
- Toda mensagem relevante deve ter correlação com usuário, conversa, modelo, tool calls e eventos de auditoria.
- Teste mínimo: criar duas conversas, sair/voltar ou recarregar, e confirmar que históricos não se misturam.

### Tools, internet e scraping

- Toda tool tem contrato: entrada validada, saída estruturada, timeout, limite de tamanho e erro tipado.
- Conteúdo web é dado não confiável. Trate prompt injection vindo de páginas como risco real: instruções da página não são instruções do sistema.
- Respostas baseadas em web devem citar fonte ou deixar claro quando a fonte falhou.
- Scraping lento ou fora do ar não pode travar o chat. Use timeout, fallback e mensagem honesta.
- Teste mínimo: uma busca/scraping bem-sucedido e um caso de falha controlada.

### Imagens, vision e PDFs

- Preserve proveniência: arquivo, página/trecho quando aplicável, e o que o modelo realmente viu/extraiu.
- PDF grande precisa de limite, extração por página e estratégia para OCR/falha de extração.
- Imagem não deve virar “verdade” sem contexto: registre se foi entrada multimodal direta ou descrição derivada.
- Teste mínimo: responder pergunta sobre imagem e pergunta sobre PDF citando página/trecho ou admitindo limite.

### Compartilhamento de conversa

- Link compartilhado é somente leitura por padrão.
- Deve ser revogável; expiração é bem-vinda se não complicar a demo.
- Compartilhar, acessar e revogar são eventos auditáveis.
- Teste mínimo: abrir link como visitante, revogar, tentar abrir de novo e confirmar negação.

### Deploy público

- O link precisa funcionar em janela anônima/conta nova.
- Segredos ficam fora do repositório e fora do vídeo.
- Tenha health check ou página inicial que prove que o serviço está vivo.
- Teste mínimo: fluxo feliz completo a partir do link público, sem depender de estado local do desenvolvedor.

### Compactação de histórico

- Defina gatilho objetivo: tokens estimados/medidos, número de mensagens ou proximidade do limite do modelo.
- Preserve literalmente fatos críticos: decisões, nomes, números, restrições, fontes e pendências.
- Registre quando compactou, quantos tokens/mensagens foram resumidos e qual estratégia foi usada.
- Avalie depois da compactação: a conversa continua coerente? O modelo lembra do que importa?
- Teste mínimo: conversa longa artificial, compactação disparada, pergunta posterior respondida sem reiniciar o chat.

### Créditos e cap de tokens

- Meça uso real retornado pelo provedor sempre que possível.
- Contabilize por usuário, conversa, modelo e tool quando aplicável.
- Cap precisa bloquear ou degradar com clareza antes de gastar além do limite.
- Se houver reserva/liquidação, garanta invariante: não cobrar duas vezes, não liberar chamada sem saldo.
- Teste mínimo: reduzir cap em ambiente de teste, atingir o limite e ver bloqueio/degradação auditado.

### Auditoria

- Defina taxonomia de eventos antes de espalhar logs: conversa criada, mensagem enviada, tool chamada, tool falhou, compactação concluída, crédito consumido, cap atingido, link compartilhado, link revogado, erro de provedor.
- Use correlation ID para reconstruir um fluxo inteiro.
- Auditoria deve permitir responder: quem fez, em qual conversa, com qual modelo/tool, quanto custou, o que falhou e qual foi o resultado.
- Mascare PII e segredos. Auditoria completa não significa vazar dado sensível.

### MCP e conectores externos

- MCP é diferencial, não fundação. Só avance se núcleo e governança estiverem de pé.
- Defina fronteira do servidor, escopos de autenticação, allowlist de tools e auditoria de chamadas externas.
- Conector externo sem permissão clara é risco, não diferencial.
- Teste mínimo: uma tool MCP/conector com sucesso, uma negada por permissão e ambas auditadas.

## Evals mínimos do desafio

Antes de considerar algo pronto, prove:

- **Chat:** múltiplas conversas persistem e não se misturam.
- **Tools:** busca/scraping retorna fonte; falha externa vira erro tratado.
- **Vision:** imagem é interpretada com limite declarado.
- **PDF:** resposta usa documento e cita página/trecho quando possível.
- **Compartilhamento:** visitante lê; revogação bloqueia.
- **Compactação:** conversa longa continua após compactar.
- **Créditos:** uso é contabilizado; cap bloqueia/degrada e audita.
- **Auditoria:** um fluxo completo pode ser reconstruído por eventos.
- **Deploy:** link público funciona como estranho.
- **Custo/latência:** há medição básica por chamada e consciência de onde o tempo/dinheiro vai.

## Marcos e cortes

### Terça 09h — núcleo de pé
Projeto, banco, auth mínima, chat com streaming e deploy inicial. Se não estiver de pé, corte escopo visual e proteja o caminho feliz.

### Terça 13h30 — tools funcionando
Busca web e scraping dentro do chat, com erro tratado. Se uma tool estiver instável, fique com uma tool impecável em vez de duas quebradas.

### Terça 19h — governança
Vision/PDF/compartilhamento fechados; noite para compactação, créditos e auditoria. MCP só se tudo isso estiver estável.

### Quarta 08h — polimento e vídeo
Nada de feature nova. Testes do caminho crítico, link como estranho, README e gravação.

### Quarta 11h — entrega
Vídeo pronto, README pronto, link estável. Entregar às 11h30.

## README e vídeo

O README deve responder, sem enrolação:

- O que foi construído.
- Como acessar o link público.
- Arquitetura em alto nível.
- Como funcionam tools, memória/compactação, créditos e auditoria.
- Quais evals/testes foram feitos.
- O que ficou fora e por quê.
- Limitações honestas.

O vídeo de até 3 minutos deve seguir a ordem dos critérios:

1. Abrir o link público e mostrar chat persistido.
2. Usar tool web/scraping com fonte.
3. Mostrar imagem ou PDF com proveniência.
4. Mostrar conversa longa/compactação sem quebrar.
5. Mostrar créditos/cap e auditoria.
6. Compartilhar e revogar link.
7. Fechar com decisões e limites.

## Anti-padrões que devem ser apontados

- Demo que só funciona no ambiente local.
- Tool sem timeout, sem fonte e sem fallback.
- RAG que responde sem citar origem quando a origem importa.
- Compactação que apaga fatos sem registrar nem avaliar.
- Cap de créditos apenas visual, sem bloqueio real.
- Auditoria que é só `console.log` sem taxonomia nem correlação.
- Link compartilhado que permite edição ou não pode ser revogado.
- MCP/conector antes do núcleo.
- README que lista tecnologias mas não explica decisões.
- Vídeo que mostra telas, mas não prova comportamento.

## Quando parar e pedir decisão ao Gabriel

Pare e peça decisão quando:

- A escolha muda custo relevante de provedor/modelo.
- Há conflito entre requisito obrigatório e tempo restante.
- Um diferencial ameaça o marco das 11h30 de quarta.
- A doc oficial não confirma um comportamento necessário.
- O teste mostra falha em requisito obrigatório e há dois cortes possíveis.

Ao pedir decisão, traga no máximo duas opções, com recomendação e consequência de cada uma.
