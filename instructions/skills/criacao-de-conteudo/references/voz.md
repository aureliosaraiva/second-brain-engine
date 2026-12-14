# A voz dele

**Medido, não suposto** — a partir de `memory/respostas/` em 2026-09-15. O corpus
é pequeno: **um texto longo estruturado e quatro respostas curtas**. Tudo abaixo
que vem do texto longo está marcado como tal, porque uma amostra não é um padrão.

**Realimente o corpus.** Todo post publicado deve virar arquivo em
`memory/respostas/`. Este documento melhora sozinho quando isso acontece; se
parar, ele envelhece e volta a ser suposição.

---

## Dois registros, e eles não se misturam

### Curto — DM e resposta rápida

Não é o registro do LinkedIn, mas explica como ele pensa quando não está
compondo:

- minúsculas, acentuação solta, erro de digitação que ele não volta para
  corrigir;
- telegráfico, sem preâmbulo e sem fórmula de cortesia;
- **pergunta antes de opinar** — *"mas o que pretendemos resolver com isso?"*;
- quando delega, delega inteiro e oferece suporte: *"vocês mesmo podem ir
  mergeando... se tiver algum problema me avisa."*

**O que sobrevive para o texto público:** a ausência de preâmbulo, e o hábito de
questionar o propósito antes do mérito.

### Longo — o texto composto

Um exemplar no corpus: o post sobre Consent API no Slack, escrevendo para um
comitê de liderança. É **o modelo mais próximo do LinkedIn** que existe hoje.

A estrutura que ele usou, na ordem:

1. **Título afirmativo que já carrega a tese** — *"O que começou como opt-in de
   comunicação virou uma questão de ecossistema"*.
2. **Uma linha situando por que aquilo chegou ali** — *"Um ponto do checkpoint de
   ontem que precisa ficar no radar de vocês."*
3. **A inversão:** o que se pensava que era o problema, e qual é o problema real.
4. **Exemplo concreto, nomeado**, introduzido com essas palavras — *"Exemplo
   concreto:"*.
5. **O mecanismo que não existe** — *"hoje não existe nenhuma trava ou regra
   centralizada para isso"*. Ele nomeia a ausência, não só a consequência.
6. **Onde o conhecimento mora hoje** — *"vive na cabeça de quem participou da
   negociação"*.
7. **Por que isso contradiz a estratégia declarada.**
8. **Onde está o bloqueio, atribuído com precisão** — *"O bloqueio é jurídico,
   não técnico."*

**O fecho é uma localização de responsabilidade, não um call-to-action.** Ele
termina dizendo de quem é a bola, e nunca pedindo curtida, engajamento ou
opinião genérica.

---

## Marcas de estilo observadas

| Marca | Evidência |
|---|---|
| **Uma frase-chave em destaque por bloco** | o negrito do Slack isola exatamente a frase que carrega o argumento |
| **Parágrafo curto, uma ideia** | nenhum parágrafo do texto longo passa de quatro linhas |
| **Zero emoji** | não há um só em todo o corpus |
| **Zero hashtag** | idem |
| **Termo técnico em inglês, sem aspas** | "opt-in/opt-out", "checkpoint", "PR", "ruleset", "coverage" |
| **"não é X, é Y"** | *"O bloqueio é jurídico, não técnico"* — a construção preferida dele para corrigir um enquadramento |
| **Exemplo com nome próprio de produto, não de pessoa** | AutoEquity, PicPay, cartão de crédito, seguro |
| **Autoria no plural, opinião no singular** | corrigido por ele em 2026-10-16 — ver abaixo |

**Cuidado com a penúltima.** No Slack interno ele cita colega por menção; **no
LinkedIn isso não se traduz** — nome de pessoa exige autorização da pessoa.

### Autoria é "nós", opinião é "eu"

Pedido dele em 2026-10-16, sobre um rascunho que abria com *"criei um
repositório"*: **"não criar texto me vangloriando como eu criei, pode ser no
plural nós criamos"**.

Sistema interno é trabalho de time, e o repositório costuma provar isso (no
caso que gerou a regra: 15 pessoas contribuindo). Texto que concentra a
autoria numa pessoa fica mal em público e é factualmente pior.

| | Como fica |
|---|---|
| **Autoria, construção, decisão de time** | "criamos", "construímos", "descartamos por dois motivos", "a reconstrução usada", "na época o objetivo era" |
| **Opinião, leitura, posição** | continua em primeira pessoa do singular: "minha leitura", "eu não os defenderia sozinhos", "não vou entrar nisso aqui" |

Tirar o "eu" da opinião também é erro: o texto perde o dono do argumento e
vira comunicado institucional, que é o que a fronteira com a `creditas-tomevoz`
existe para evitar.

---

## O que ele não faz

- Não abre com pergunta retórica.
- Não usa "você" imperativo — argumenta em primeira pessoa e deixa o leitor
  concluir.
- **Não anuncia o que vai dizer antes de dizer**, e isso vai muito além do
  óbvio "neste post vou falar sobre". Corrigido por ele em 2026-10-16:
  *"não curto texto como preciso dizer em voz alta, esse tipo de estrutura não
  combina comigo"*. Caíram na mesma revisão:

  | Construção | Por que sai |
  |---|---|
  | "duas coisas aqui merecem ser ditas em voz alta" | anuncia importância em vez de afirmar |
  | "agora o ponto da tese" | sinaliza o parágrafo que vem |
  | "esta é a parte que mais me interessa" | promete relevância antes de entregá-la |
  | "se eu tivesse que reduzir a três recomendações" | preâmbulo para uma lista que fala por si |
  | **"Minha tese:"** como rótulo | a tese continua explícita, só perde o selo |

  **O negrito é o que destaca, não a frase de apresentação.** Se um parágrafo
  precisa ser anunciado para parecer importante, o problema é o parágrafo.

- **Não qualifica antes de mostrar.** Ampliação da regra acima, pedida por ele
  no mesmo dia sobre a frase *"O problema era banal."* seguida da descrição do
  problema. O adjetivo chega antes da evidência e pede que o leitor aceite a
  avaliação de graça.

  | Em vez de | Escreva |
  |---|---|
  | "O problema era banal. PR sem descrição, sem ticket…" | "Os PRs chegavam sem descrição, sem ticket…" |
  | "A arquitetura é modesta de propósito: não é plataforma de dados, é um webhook" | "Não é plataforma de dados. É um webhook com regras." |
  | "A validação X mostra o nível de cuidado que isso exige" | "A validação X é a que exigiu mais cuidado" |
  | "Esta é a métrica que mudou decisão" | o que a métrica mostrou, e a decisão que mudou |

  O fato primeiro; se ele for banal, o leitor conclui sozinho.

- **Não comenta o próprio texto.** Sai tudo que fala sobre a peça em vez de
  falar do assunto: *"este texto conta como…"*, *"não vou entrar nisso aqui,
  porque merece um texto próprio"*, *"a que mais importa para o resto deste
  texto"*, *"vale a ressalva"*, *"então vale o agrupamento"*. A ressalva entra
  sem ser apresentada; o recorte se mostra pela própria estrutura.

- **Não repete um termo para criar ritmo.** Apontado por ele em 2026-10-16
  sobre esta frase: *"A distância entre os dois é onde a informação **se
  perde**, e ela não **se perde** por má vontade: **se perde** porque preencher
  depois é trabalho duplicado."* Três movimentos na mesma frase, o verbo
  repetido em cadeia. É ritmo de palestra, não de alguém explicando uma
  decisão.

  **A fronteira com o padrão aprovado é estreita e importa.** O corpus dele usa
  *"não é X, é Y"* o tempo todo, e isso continua valendo: *"O bloqueio é
  jurídico, não técnico"*, *"Não é plataforma de dados. É um webhook com
  regras."* O que sai é o mesmo movimento **esticado por repetição**.

  | Rejeitado | Por quê |
  |---|---|
  | "se perde… não se perde… se perde porque" | verbo repetido três vezes para dar cadência |
  | "vira fila no suporte, e vira a sensação de que…" | mesmo verbo, duas consequências em simetria |
  | "sem ownership não existe número, e sem número não existe conversa" | encadeamento "sem A não B, sem B não C" |
  | "regra que depende de a pessoa não remover a regra" | o termo volta dentro da mesma oração |
  | "barata quando ninguém depende dela e cara quando já esperam o gráfico" | antítese simétrica construída para soar bem |

  **Aprovado:** a correção de enquadramento curta, em duas orações, sem repetir
  o verbo. Se a frase precisa de um terceiro movimento, ela vira duas frases ou
  perde o floreio.
- Não pede engajamento.
- Não ameniza conclusão desconfortável. *"Sem isso, engenharia resolve pela
  metade"* fica como está.
- Não usa superlativo.

---

## Padrão de escrita técnica, vindo da documentação dele

O repositório inteiro é escrito por ele e com ele, e tem marcas fortes e
consistentes que valem para o conteúdo público:

- **Declara o modo de falha junto com a solução.** Não descreve o que funciona
  sem dizer o que quebra.
- **Separa o medido do suposto**, explicitamente — "medido, não suposto",
  "validado contra dado real em <data>".
- **Nomeia o custo de uma decisão** na mesma frase em que a defende.
- **Prefere a falha silenciosa como argumento central.** A frase que mais se
  repete no vocabulário dele é alguma variação de *"não dá erro, dá número
  errado"*. É a obsessão dele, e é o que dá unidade ao conteúdo.

**Essa última é a assinatura.** Um post que mostra algo falhando em silêncio, e
como se descobre, está no centro da voz dele.

---

# A camada Creditas

A skill **`creditas-tomevoz`** carrega o guia oficial de tom de voz da empresa —
três pilares (direto, humano, inovador), linguagem inclusiva obrigatória,
anti-padrões e exemplos em pt-BR, inglês e espanhol.

```bash
bash .claude/skills/creditas-tomevoz/scripts/load_examples.sh pt-br
```

**Para qualquer texto que seja da Creditas — comunicado interno, Slack, e-mail,
documento, apresentação — essa skill manda inteira, sem ressalva.** É o caso de
uso para o qual ela foi escrita, e ali ela vence qualquer preferência pessoal.

**Para conteúdo público no perfil dele, ela se aplica em parte** — e a parte
importa, porque o guia foi escrito para comunicação interna e corporativa,
enquanto o post é de uma pessoa falando em nome próprio sobre um assunto que
inclui a empresa.

## O que atravessa a fronteira

Vale integralmente no LinkedIn e no Medium:

| Do guia Creditas | Por quê |
|---|---|
| **Direto** — a informação essencial na primeira frase | É o gancho. Já é regra aqui |
| **Inovador** — concreto no lugar de marketing | Coincide com o gate de qualidade |
| **Sem padding corporativo** | *"Gostaríamos de informar que"* mata qualquer post |
| **Sem hype vago** | *"Clique para se transformar"* → diga o que a coisa faz |
| **Linguagem inclusiva e neutra de gênero** | **Obrigação, não estilo** — e pesa mais em público do que dentro de casa |
| **Não presumir conhecimento** — *"essa dica é óbvia"* → *"para relembrar"* | Leitor de fora não tem o contexto interno |
| **Emoji nunca como único portador de significado** | Acessibilidade: leitor de tela não lê o que o emoji quis dizer |
| **Parágrafo curto, escaneável** | Todo mundo lê no celular |

## O que NÃO atravessa

Estas são regras de ambiente interno. Num post público elas quebram o próprio
pilar que deveriam servir:

| Do guia Creditas | Por que fica de fora |
|---|---|
| **"Nave", "Tripulação", "Pessoa Tripulante", "Bate-papo"** | É vocabulário interno. Quem lê de fora não decifra — e jargão que exclui o leitor é o oposto de *humano* e de *acessível*. Em público: Creditas, time, pessoas, reunião |
| **Saudação de abertura** — *"Olá, time!"* | Post de LinkedIn não tem destinatário. A primeira linha é o gancho |
| **Fechar com canal de suporte / próximos passos** | Post de opinião técnica não tem canal de suporte. O fecho dele é uma pergunta genuína ou a localização da responsabilidade |
| **Bracket de assunto** — `[Update]`, `[Manutenção Programada]` | Convenção de Slack interno |
| **Estrutura de comunicado** (o que muda, quando, o que fazer) | É formato de anúncio. O conteúdo aqui é argumento, não anúncio |

## Quando os dois discordam

**A voz dele vence — o perfil é dele.** A Creditas é o assunto do post, não a
emissora dele. Um post que soa como comunicado da empresa perde exatamente o que
o torna legível: uma pessoa com nome, opinião e número medido.

Duas exceções, em que a Creditas vence mesmo em texto público:

1. **Linguagem inclusiva.** Não é preferência de estilo de ninguém.
2. **Qualquer trecho que a RP tenha revisado e ajustado.** Aval é aval.

E onde parece haver conflito e não há: o guia permite emoji "com moderação"; o
corpus dele tem **zero**. Zero está dentro de moderação.
