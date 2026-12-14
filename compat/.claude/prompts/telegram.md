# Mensagens do Telegram — formato e conteúdo

Pedido dele em 2026-11-24, depois do fechamento de 23/11: *"saída do telegram está ruim,
formate, dê mais contexto, detalhe."* A mensagem antiga era a linha de 280 caracteres do
Notion colada, e a lista de tarefas era só número (`#158 · #159 · …`). No celular, número
de issue não diz nada: ele precisava abrir o board para saber do que se tratava.

**A mensagem tem de se ler sozinha.** Quem lê está no celular, sem o cofre, sem o board e
sem o Notion abertos. Se ele precisa abrir outra coisa para entender o item, o item está
incompleto.

## Como enviar

Escreva a mensagem num arquivo do scratchpad, em **markdown leve**, e envie:

```bash
python3 .claude/scripts/telegram.py enviar --titulo "<título>" --arquivo <arq>
```

`telegram.py previa --arquivo <arq>` mostra o HTML sem enviar. O script converte:

| Você escreve | Vira no Telegram |
|---|---|
| `## Seção` | **Seção** (negrito, com linha em branco antes) |
| `- item` / `  - subitem` | `• item` / `   • subitem` |
| `**texto**` | negrito |
| `` `id` `` | monoespaçado — use para nome de repo, serviço, comando |
| `[texto](https://…)` | link |

Não use tabela (o Telegram não renderiza), nem `_itálico_` (quebraria `snake_case`).
Mensagem longa é partida sozinha; o teto prático é ~3.500 caracteres por parte.

## As regras de conteúdo

1. **Cada item responde três coisas: o quê, por que importa, e o próximo passo** (ou quem
   está com a bola). "Kzas: SQL injection derrubou 10 apps" é o quê; falta o impacto e
   de quem é a ação.
2. **Tarefa sempre com título, nunca só número.** `**#158** Secrets do jira-request +
   rotação do token exposto — P1, vence 25/11`. Título, prioridade e prazo saem de
   `tarefas.py listar --json`; sem prazo, omita o prazo, não escreva "sem prazo".
3. **Vencido e vencendo primeiro**, marcados com ⚠️. O resto em seguida, por prioridade.
4. **Toda hora nos dois fusos:** `10:00 Madrid / 06:00 BRT`.
5. **Nomes de gente e de sistema por extenso** na primeira menção. Sigla interna que ele
   mesmo usa (PRR, MR, KTLO) pode ficar.
6. **Seção vazia some.** Nada de "Decisões: nenhuma".
7. **Nunca:** segredo, token, link de reunião com senha, número de conta ou cartão,
   transação individual. A mensagem sai para um serviço de terceiro; a régua é a do
   `memory/`.

## Os modelos

### Fechamento do dia (`--titulo "🌒 Fechamento de <DIA>"`)

```markdown
## 💼 Trabalho
- **<frente>** — <o que mudou de estado>. <por que importa>. <próximo passo / dono>.
- …(3 a 6 itens, do mais importante ao menos)

## 🧭 Decisões
- <decisão> — <porquê>

## 🎙️ Reuniões (<n>, <a> sem você)
- <hh:mm Madrid / hh:mm BRT> **<título>** — <o que saiu dali, uma frase>
- 🚫 <hh:mm Madrid / hh:mm BRT> **<título>** — <o que saiu dali> → <o que o afeta>
- 📨 <hh:mm Madrid / hh:mm BRT> **<título>** — <compartilhada sem convite: o que saiu dali>

## 🏠 Pessoal
- <o que houve>, ou uma linha dizendo por que não há registro

## 📌 Em aberto (<n>)
- ⚠️ **#<n>** <título> — <prioridade>, vence <dd/mm>
- **#<n>** <título> — <prioridade> · <uma frase de contexto, se o título não basta>

## 📅 Amanhã
- <hora Madrid / BRT> — <reunião ou prazo> · <preparo necessário>

## ⚠️ Execuções perdidas (<n>)
- <tarefa> — <dd/mm hh:mm Madrid / hh:mm BRT>

[Board](https://github.com/aureliosaraiva/second-brain/blob/main/memory/tarefas.md) · [Notion trabalho](<url>) · [Notion pessoal](<url>)
```

**Execuções perdidas** (2026-12-07): a saída de `execucoes.py faltas --dias 1`, linha
por linha. A seção **some quando não falta nada** — mesma regra da linha do ⏳ no Slack.

**Reuniões** (pedido dele, 2026-12-02): **todas** as do dia, inclusive as que ele perdeu,
saídas de `reunioes_dia.py <DIA>` — passo 2b de `fechamento.md`, que diz o que cada
marca significa. Uma linha cada, com o que foi decidido, nunca o rótulo da reunião.

Exemplo, reescrevendo o de 23/11 que motivou este arquivo. **Os `<…>` marcam o
contexto que a mensagem antiga não tinha e que o ciclo tem de buscar no daily log e nas
tarefas** — nunca preencha por inferência. Sem a informação, omita a cláusula.

```markdown
## 💼 Trabalho
- **Payflow** — conduziu o Tech Workshop e repassou a contagem de RHs por produto (Cartão, Antecipo e os dois). <por que a contagem importa>. Próximo: <passo / dono>.
- **Kzas** — SQL injection derrubou 10 apps; a intranet está congelada até a infosec liberar. <impacto em times dele, se houver>. Dono: <quem>.
- **Segundo cérebro** — o heartbeat voltou a ver menções no Slack (o conector trocou `query` por `keywords`); 5 tarefas novas, #158–#162.

## 🏠 Pessoal
- Sem registro em 23/11 BRT — a madrugada da conta pessoal entrou no fechamento de 22/11.

## 📌 Em aberto (8)
- ⚠️ **#162** Slides do MR — vence 25/11
- **#158** Secrets do `jira-request` + rotação do token exposto — P1
- **#160** Secret do Slack no `creditas-scd` — depende do Rafael configurar o safe-settings
- **#159** Approves do Autofin — <o que falta conferir>
- **#161** <título da issue> (Gabriel Mocelin)
- **#163** <título da issue> (Ricardo Forcano, ataques ao Payflow)
- **#164** Reviews do Filippelli e do Willers
- **#165** Conector do Slack na tarefa de reuniões

[Board](https://github.com/aureliosaraiva/second-brain/blob/main/memory/tarefas.md) · [Notion trabalho](https://…) · [Notion pessoal](https://…)
```

### Briefing das 13:00 (`--titulo "☀️ Briefing de <DIA>"`)

O briefing inteiro da skill `briefing-diario`, nas seções dela (Tarefas, Agenda, PRs,
Jira, Slack, E-mail), cada item com o porquê de estar ali. Agenda sempre em fuso duplo e
com o preparo necessário; PR com repo, título e há quanto tempo espera.

### Item *agora* do heartbeat (`--titulo "⚡ <assunto curto>"`)

```markdown
**<quem / o quê>** — <o que aconteceu, uma frase>.
Por que agora: <prazo, quem está bloqueado, reunião em X>.
Próximo passo: <o que ele faz; se há rascunho pronto, onde>.
```

### Reuniões (`--silencioso --titulo "🎙️ Reuniões — <n> novas"`)

```markdown
- **Gemini** <g> · **Notion** <m> · **Releases** <r>
- Pendentes para a próxima execução: <k>
## Destaques
- <título da reunião> (<dd/mm>) — <uma linha do resumo, se houver decisão ou pendência dele>
```

Sem destaque relevante, só as contagens.

### Falha de tarefa agendada (`--titulo "❌ <tarefa> falhou"`)

```markdown
**Onde:** passo <n> — <nome do passo>
**Erro:** `<mensagem, sem token nem caminho com credencial>`
**Efeito:** <o que deixou de acontecer hoje>
**O que fazer:** <ação dele, ou "nada — a próxima execução retoma">
```
