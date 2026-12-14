# Taxonomia da nota de reunião

Valores válidos do frontmatter. Valor fora desta lista quebra o agrupamento na busca
— se um caso novo não couber, **adicione aqui primeiro**, não invente no arquivo.

## `tipo` — exatamente um

| Valor | Quando |
|---|---|
| `1:1` | Conversa individual recorrente ou pontual. Inclui o 1:1 com [[eduardo-macan]] |
| `arquitetura` | Decisão técnica, ADR, desenho de sistema, tech alignment |
| `incidente` | Postmortem, resposta a falha em produção |
| `planejamento` | Roadmap, priorização, quarterly, refinamento |
| `externo` | Alguém de fora da engenharia — RP, parceiro, fornecedor, cliente |

Reunião que parece dois tipos: escolha pelo **que foi decidido**, não pela pauta.
1:1 em que se decidiu arquitetura é `arquitetura`.

## `participantes[]` — slugs kebab-case

O mesmo slug de `memory/trabalho/time/<slug>.md`. Pessoa recorrente sem arquivo:
crie o arquivo.

Conhecidos hoje: `aurelio-saraiva`, `eduardo-macan` (Diretor de Engenharia, líder
formal), `ricardo-forcano` (CTO, linha técnica), `renato-zannon` (Distinguished
Engineer, par), `deise-santos` (Relações Públicas).

Convidado externo pontual entra como slug do nome, sem arquivo em `time/`.

## `projetos[]` — slugs dos projetos do `USER.md`

**Projeto direto** — ele conduz; mudança aqui é ação dele:

`ai-factory-sd` · `modernizacao-arquitetura` · `core-components` ·
`modernizacao-beneficios` · `catalogo-backstage` · `comunicacao-numeros-ai`

**Acompanhamento** — ele assiste; só entra no briefing se houver mudança relevante:

`ktlo` · `observabilidade` · `appsec-safe-settings` · `kanastra`

Reunião sem projeto claro: `projetos: []`. Inventar vínculo é pior que deixar vazio.

## `fontes[]`

`gemini` (Drive) · `notion` · `manual` (ele contou, sem ata) · `calendar`
(só o evento existia).

Registrar a fonte é o que permite saber depois se a nota veio de ata completa ou de
memória de segunda mão.

## `decisoes[]` e `pendencias[]`

**Não são campos de frontmatter** — são as seções `## Decisões` e `## Pendências` do
corpo. Frontmatter guarda o que se filtra; corpo guarda o que se lê.

- Decisão: uma frase afirmativa no passado + o porquê. Toda decisão sobe para
  `memory/MEMORY.md`.
- Pendência: `- [ ] ação — responsável — prazo`. Sem responsável não é pendência.

## Campos obrigatórios

`date` · `tipo` · `participantes` · `fontes`

`time` (fuso duplo), `projetos` e qualquer outro são opcionais — mas `time` ausente
numa reunião que tinha horário é informação perdida de graça.
