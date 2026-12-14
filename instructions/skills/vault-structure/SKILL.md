---
name: vault-structure
description: Onde gravar cada coisa no segundo cérebro — cofre memory/ vs. vault PARA, nomenclatura de arquivo, frontmatter obrigatório, wikilinks, separação por perfil. Use antes de criar ou mover qualquer arquivo do vault, quando não estiver óbvio em que pasta ele vai, ou ao perguntar "onde isso fica?".
---

# Estrutura do vault

Duas árvores, propósitos diferentes. Errar a árvore é o erro mais caro: o arquivo
não some, mas nunca mais é encontrado por quem procura.

## Antes das duas: isto é tarefa?

**O que ainda precisa ser feito não mora no cofre.** Fila de trabalho é o GitHub
Projects — skill `gestao-de-tarefas`. O cofre registra o que **aconteceu** e o que se
**sabe**; as duas coisas são passado, e tarefa é futuro.

Escrever pendência aqui cria uma segunda lista, e a lista que ninguém mantém é
justamente a que alguém vai ler.

`memory/tarefas.md` existe, mas é **gerado** por `tarefas.py resumo` — espelho de
leitura para a busca e o grafo enxergarem o backlog. Não o edite: a próxima passada
sobrescreve o arquivo inteiro.

## A decisão em uma pergunta

**Isto é sobre o Aurelio, ou é conhecimento que valeria para qualquer um?**

- Sobre ele — o que ele decidiu, com quem falou, o que aconteceu num dia → `memory/`
- Conhecimento reutilizável — como algo funciona, um resumo, uma referência → vault PARA

Na dúvida entre as duas, `memory/` — o cofre é indexado junto com o vault, e
material mal colocado ali ainda aparece na busca com o contexto certo.

## `memory/` — o cofre do agente

| Caminho | O que vai |
|---|---|
| `memory/SOUL.md` | Identidade do agente. **Nunca escrever** — a Fase 7 bloqueia por hook |
| `memory/USER.md` | Fatos sobre o Aurelio: papel, time, rotina, preferências, limites |
| `memory/MEMORY.md` | Memória de longo prazo, **parte comum**: lições, preferências confirmadas, próximos eventos. Escreve só a conta T. **< 300 linhas** — consolide, não acrescente |
| `memory/trabalho/MEMORY-trabalho.md` | Decisões, projetos e time do trabalho. Escreve só a conta T. **< 300 linhas** |
| `memory/pessoal/MEMORY-pessoal.md` | Fatos pessoais e finanças (só agregado). Escreve só a conta P. **< 300 linhas** |
| `memory/HABITS.md` | Os 5 pilares e a checklist do dia. Dono único: a conta T (o heartbeat dela marca, a reflexão dela rola) |
| `memory/HEARTBEAT.md` | Checklist do ciclo proativo |
| `memory/trabalho/reunioes/` | Uma nota por reunião — `YYYY-MM-DD_<slug>.md`, frontmatter obrigatório |
| `memory/trabalho/time/` | Uma pessoa por arquivo — `<nome-kebab>.md`, frontmatter obrigatório |
| `memory/trabalho/daily/` | Log do dia de trabalho — `YYYY-MM-DD.md`, **append-only** |
| `memory/pessoal/financas/` | Só agregado e categoria |
| `memory/pessoal/daily/` | Log do dia pessoal — **append-only** |
| `memory/conteudo/` | Rascunho de post, artigo, apresentação (comum aos dois perfis) |
| `memory/respostas/` | O que ele **realmente enviou**, para voice-matching (comum) |

**Separação por perfil.** `SECOND_BRAIN_PROFILE` (`trabalho` \| `pessoal`) decide a
subárvore. A raiz de `memory/` é comum. E-mail pessoal não entra em
`memory/trabalho/`, e vice-versa — não é fronteira de segurança, é prevenção de
acidente.

**Nenhum segredo dentro de `memory/`.** Nem token, nem número de conta, nem cartão.
Só agregado e nome de categoria.

## Vault PARA — conhecimento curado

| Pasta | Critério de entrada |
|---|---|
| `00-Inbox/` | Captura rápida ainda não classificada. **Esvaziar é o objetivo** |
| `01-Projetos/` | Esforço com fim definido e entregável. Modelo: `Templates/Projeto.md` |
| `02-Areas/` | Responsabilidade contínua, sem data de término — carreira, saúde, finanças |
| `03-Recursos/` | Referência reutilizável — resumo, documentação, aprendizado |
| `04-Arquivo/` | Projeto inativo ou área encerrada. **Mover, nunca apagar** |
| `05-Modelos-e-Servicos/` | Catálogo de integrações. Modelo: `Templates/Integracao-Modelo-Servico.md` |

Projeto que termina vai para `04-Arquivo/`. Área que deixa de existir, idem.
Nada é apagado — apagar exige ação explícita do Aurelio.

## Nomenclatura

- **Kebab-case, minúsculas, sem acento no nome do arquivo.** O conteúdo é acentuado; o nome não.
- **Data sempre ISO:** `YYYY-MM-DD`. Nunca `DD/MM`, nunca `MM/DD` — ordena errado e casa reunião errada.
- **Nota datada:** `YYYY-MM-DD_<slug>.md` — `2026-09-11_aurelio-deise-resultados-ai.md`
- **Nota não datada:** `<slug>.md` — `eduardo-macan.md`, `core-components.md`
- Slug curto e reconhecível. Se o título tem 12 palavras, o slug tem 4.

## Frontmatter

Obrigatório em `memory/trabalho/reunioes/` e `memory/trabalho/time/`.
Opcional (mas bem-vindo) no resto.

**Chave em inglês, valor em português.** Os valores válidos de reunião estão em
`.claude/skills/nota-de-reuniao/references/taxonomia.md`.

```yaml
---
name: Deise Santos
role: Relações Públicas
relation: parceria de projeto
timezone: Europe/Madrid
---
```

## Wikilinks — não é enfeite, é o que torna a nota recuperável

`[[nome-do-arquivo]]` — sem caminho, sem extensão. É assim que o Obsidian resolve,
e é assim que se descobre que uma pessoa aparece em cinco reuniões.

**Nota sem nenhuma aresta é conhecimento que só existe para quem lembrar que ele
existe.** A busca semântica cobre "sei o que quero perguntar"; a aresta cobre o
resto — quem mais estava na sala, que decisão veio de qual reunião, o que essa
conta toca. O cofre chegou a ter 32% de notas órfãs justamente por esta seção ter
sido escrita como sugestão.

### A obrigação

**Toda nota nova sai com pelo menos uma aresta.** Se não houver nenhuma relação
que valha um link, a nota provavelmente não deveria existir — ou pertence a uma
nota que já existe.

O que **sempre** vira link quando citado:

| Citou | Vira |
|---|---|
| pessoa | `[[eduardo-macan]]` |
| time ou squad | `[[financial-risk-trust-squad]]` |
| reunião recorrente | `[[contracts-daily]]` |
| tema | `[[arquitetura]]`, `[[nova-esteira]]` |
| projeto | `[[product-loan]]` |
| conta, instituição, trâmite | `[[nubank]]`, `[[instituicoes]]` |

### Caminho em crase **não** é aresta

Escrever ``` `memory/trabalho/projetos/product-loan.md` ``` renderiza igual e
liga nada. Se o alvo é nota do vault, é `[[product-loan]]`. Crase fica para o que
**não** é nó: script, arquivo de `_raw/`, caminho com placeholder.

### O que dá para linkar

```bash
uv run --project .claude/scripts python .claude/scripts/graph.py vocabulario
```

Link para arquivo que ainda não existe é válido e marca algo que vale escrever —
mas **com parcimônia**. Trinta nós fantasmas enchem o grafo de promessa que
ninguém cumpre; use quando a nota realmente vai nascer.

### Wikilink no frontmatter vai **entre aspas**

```yaml
fonte: "[[tfm-chatbot-arquitetura]]"          # certo
fonte: [[tfm-chatbot-arquitetura]]            # errado
usado_por: "[[plano-linkedin]] pilar P2"      # certo
```

Sem aspas, o YAML lê `[[x]]` como lista dentro de lista; com qualquer texto
depois, o bloco inteiro fica inválido e **a nota perde todas as propriedades no
Obsidian, sem uma linha de erro**. Dois arquivos de `memory/conteudo/` estavam
assim até 2026-09-15.

### Basename ambíguo precisa do caminho

Há seis `README.md` no vault. `[[README]]` não resolve para nenhum em especial —
nesse caso escreva `[[00-Inbox/README]]`. Vale para qualquer nome repetido.

### O bloco `grafo:auto` não se edita à mão

Nota de pessoa, time, série e tema tem um bloco entre `<!-- grafo:auto -->` e
`<!-- /grafo:auto -->`, gerado por `graph.py derivar` a partir das reuniões. Ele é
**reescrito inteiro** a cada passada. Escreva a sua prosa **fora** dele; o que
estiver dentro se perde na próxima ingestão.

## Depois de escrever — sempre os três

**1. A nota ficou órfã?** Barato, roda em menos de um segundo:

```bash
uv run --project .claude/scripts python .claude/scripts/graph.py orfaos
```

Se o arquivo que você acabou de criar aparecer na lista, volte e ligue-o. Se não
souber a quê, `graph.py sugerir --nota <base>` propõe vizinhos pelo índice
semântico — aceitando só o que for relação de verdade.

**2. Indexe:**

```bash
uv run --project .claude/scripts python .claude/scripts/memory_index.py --incremental
```

Arquivo não indexado não existe para a busca. **3.** E então **commite** — registro que
fica só no working tree se perde no próximo `git checkout`:

```
docs(memory): add meeting note for <assunto>

Co-Authored-By: Claude <noreply@anthropic.com>
AI-Assisted: yes
AI-Tool: claude-code
```

Escopo do commit: `memory`, `vault` ou `agent`. Agrupe — cinco gravações
relacionadas numa sessão rendem **um** commit.

## Antes de criar, procure

O cofre tem busca híbrida. Nota duplicada é pior que nota ausente.

```bash
uv run --project .claude/scripts python .claude/scripts/memory_search.py "<assunto>" --limit 5
```
