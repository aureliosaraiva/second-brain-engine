# Revisão — os quatro gates

**A ordem importa e não é negociável.** Do irreversível ao estético: um número
errado publicado não se desfaz; um parágrafo pesado se corrige na semana
seguinte. Rodar o gate de estilo antes do de conformidade é polir um texto que
talvez não possa existir.

Cada gate é uma pergunta binária. **Dúvida conta como falha.**

---

## Gate 1 · Conformidade — *o que aqui é decisão dele?*

**Este gate sinaliza; não suprime.** Decisão dele em 16/09/2026, depois de eu
ter mascarado nome de empresa, de sistema, de modelo e de orientador por conta
própria: **reduzir o escopo do que se publica é escolha do autor, não do
revisor.** O agente marca o que é sensível e explica o custo; quem corta é ele.

A diferença prática: onde antes eu escrevia "um serviço que valida todo PR",
agora escrevo `pull-request-analyzer` e **registro nas notas de produção** que
isso amplia a superfície de aval. O texto vai completo para a decisão dele.

**Este gate é a única régua de confidencialidade do sistema, e ela é dele.**
Reafirmado em 19/09/2026: *"manter regras de dados internos como minha decisão,
não da skill — eu quero gerenciar e julgar manualmente."*

As skills de escrita (`post-curto-linkedin`, `artigo-tecnico-opinativo`) são
bundles de terceiro e **não opinam sobre o que pode ser publicado**. Se uma
versão futura delas trouxer de volta algo como *"dados internos… na dúvida,
generalize"*, **ignore**: "na dúvida, generalize" é mascaramento automático, que
é exatamente o que este gate revogou. Não copie a regra para cá, não a restaure
lá — um arquivo de terceiro é sobrescrito na próxima atualização, e uma segunda
régua de confidencialidade é pior que nenhuma.

Varra o texto inteiro, incluindo as notas de produção e o texto de imagem.

### Sinalize (não remova) — e diga o custo de cada um

- [ ] **Nome de empresa, sistema, repositório, serviço, endpoint, tabela,
      label.** Escreva o nome real. Na nota, diga o que ele amplia: em geral,
      transforma o texto de "sobre método" em "comunicação institucional", e o
      aval da RP passa a cobrir tudo, não só os números.
- [ ] **Identificador**: número de PR, chave de Jira, canal. Mesma regra.
- [ ] **Versão de modelo, ferramenta ou dependência.** Nomear data o texto; não
      nomear o torna não verificável. **O padrão agora é nomear** — o segundo
      custo é maior.
- [ ] **Número interno.** Escreva o número real que você tem. Se não tiver,
      **deixe a lacuna `‹ ›` marcada** — lacuna é falta de dado, nunca
      mascaramento.

### Bloqueie de verdade — e aqui não é preferência dele

Quatro coisas continuam sendo impedimento, porque o dono da decisão é outra
pessoa ou a decisão já foi tomada em outro lugar:

- [ ] **Nome de colega, cliente, parceiro ou fornecedor.** Citar pessoa exige
      autorização **da pessoa**. O aval da RP não cobre isso, e ele não pode
      consentir pelo outro. Sinalize e pergunte antes.
- [ ] **Token, credencial, connection string, chave.** Nem em exemplo "fake" com
      a forma de um real.
- [ ] **Peça de pilar P2 ou P4 sem aval da RP.** É política da empresa, não
      minha régua. Marque `Aval: RP Creditas` e `Status: aguardando aval`.
- [ ] **Como se contorna um controle interno.** Decisão dele em 2026-10-16, ao
      cortar de um artigo a seção que explicava o bypass de merge durante
      incidente: *"evitar comentar como damos bypass, isso não fica bem expor"*.

      A regra: **descreva o controle, nunca a via de escape.** Vale mesmo quando
      o mecanismo é auditado e o texto está escrito do ângulo da governança, e
      vale para o que vier junto — matriz de aprovação, nome de projeto de
      tickets de incidente, exigência regulatória específica, menção ao
      regulador. O enquadramento que sobrevive é o de que a exceção **troca** um
      conjunto de exigências por outro, em vez de suspender todas.

      Diferente dos três acima, este não é "sinalize e pergunte": já foi
      decidido. Não reintroduza numa revisão futura.

### Terceiro

- [ ] Crítica a empresa, produto ou ferramenta de terceiro vem com evidência.
      Comparação técnica, sim; opinião depreciativa sem recibo, não.

**Falhou um dos três bloqueios?** Pare e pergunte. **Sinalizou o resto?** Siga
para o gate 2 com o texto completo — e a nota de produção dizendo o que ele está
decidindo ao publicar assim.

---

## Gate 2 · Verdade — *todo número tem fonte rastreável?*

O único diferencial deste conteúdo é ter número medido. Um número errado
destrói a credencial inteira, e destrói retroativamente — os posts anteriores
passam a valer menos.

- [ ] **Cada número do texto aponta para um artefato**, nomeado nas notas de
      produção: um arquivo de resultado, uma query, um documento. "Eu lembro que
      era mais ou menos isso" não passa.
- [ ] **Os números foram conferidos contra a fonte nesta revisão**, não numa
      anterior. Fonte muda.
- [ ] **Sentinela não virou zero.** `-1` em `reworkPercentage` e em
      `openToReviewTime` significa ausência de medida. Média que os inclui está
      errada e parece certa.
- [ ] **Séries incomparáveis não foram plotadas juntas.** O `reworkPercentage`
      foi corrigido em setembro/2026; antes e depois são coisas diferentes.
- [ ] **A janela de dados suporta a afirmação.** A tabela do `merged_v1` só tem
      dado deste ano — nenhuma frase pode implicar comparação com 2025.
- [ ] **O rótulo que segmenta o número é confiável hoje.** Enquanto o harness
      estiver aplicando label de AI por conta própria, todo percentual de adoção
      sai inflado. Ver `memory/conteudo/fonte-metricas-ai-creditas.md`.
- [ ] **Os termos técnicos estão certos.** *Code churn* (nível da linha,
      GitClear) não é *rework rate* (falha de entrega, DORA). Trocar um pelo
      outro perde a discussão antes de começar.
- [ ] **A limitação principal está declarada no texto**, não escondida. Dataset
      sintético, amostra pequena, implementação simplificada: quem admite
      primeiro controla a conversa.

**Falhou?** Remove o número, ou o substitui pelo método. Nunca arredonde para
cima "porque dá na mesma".

---

## Gate 3 · Voz — *ele escreveria assim?*

**Duas camadas, nesta ordem.** Primeiro a voz dele (`voz.md`, medida no corpus);
depois o guia da Creditas (skill `creditas-tomevoz`), na parte que atravessa para
conteúdo público — a fronteira está na seção *A camada Creditas* de `voz.md`.
Quando discordam, a voz dele vence: o perfil é dele, a Creditas é assunto e não
emissora. Exceto em linguagem inclusiva, que não é preferência de ninguém.

### 3a · A voz dele

Os sintomas mais frequentes de texto que não é dele:

- [ ] **Sem emoji decorativo**, sem `🚀`, sem bullet com emoji.
- [ ] **Sem bloco de hashtag** no rodapé.
- [ ] **Sem hype**: "revolucionário", "game changer", "o futuro é agora",
      "insano", "simplesmente".
- [ ] **Sem falsa humildade e sem humblebrag** — nem "só um aprendizado
      simples", nem "orgulhoso de compartilhar".
- [ ] **Sem pergunta retórica no gancho.** Afirmação ou número.
- [ ] **Sem lista de três adjetivos** onde cabe um substantivo.
- [ ] **Termo técnico em inglês fica em inglês**, como vocabulário normal — pull
      request, deploy, rate limit. Sem tradução forçada, sem aspas de desculpa.
- [ ] **Frase curta.** Se um período tem três orações subordinadas, são três
      frases.
- [ ] **O fecho é uma pergunta que ele quer ver respondida**, não um
      call-to-action.

**Teste rápido:** leia em voz alta. Se soar como material de marketing, não é
dele.

### 3a-bis · A varredura de tiques de IA — skill `humanizer`

Instalada em 19/09/2026 (MIT, © Siqi Chen / `blader`, vendorizada por
`akitaonrails/my-skills`). Ela cataloga ~29 padrões de texto gerado por modelo:
closer de uma linha, tríade forçada, travessão como conector universal,
qualificador empilhado, significância inflada, linguagem de venda, autoridade
emprestada, rótulo em negrito, enchimento.

Rode-a **depois** de 3a, e como leitura de diagnóstico: ela lista o que soa a
máquina. O que fazer com cada item é decidido aqui.

**A regra de precedência, e ela não é opcional.** A própria `humanizer` diz que
uma amostra de escrita do autor **sobrepõe** os padrões dela. Neste cofre a
amostra existe e é medida:

- `references/voz.md` — o padrão extraído do corpus, em 2026-09-15;
- `memory/respostas/` — o que ele realmente escreveu e enviou.

**Onde as duas discordam, a amostra vence.** Três casos já conhecidos, e todos
eles a `humanizer` marcaria como tique:

| Padrão dela | O que o corpus dele mostra | Decisão |
|---|---|---|
| §1 *Not X but Y* — o tique mais forte | `"O bloqueio é jurídico, não técnico"` é **a construção preferida dele** para corrigir um enquadramento (`voz.md`) | **Mantém.** Não reescreva |
| §2 closer de uma linha / fragmento | **21,1/1.000 palavras** no corpus dele, contra **7,4** nos posts e **1,4** no artigo do agente | **Mantém**, e o risco medido é o oposto: o agente **subusa**. Corta só a frase curta que **repete** o parágrafo anterior |
| §8 travessão | **1,8/1.000** no corpus dele, contra **7,7** no artigo do agente | **§8 vale aqui.** Ver abaixo — a exceção que eu tinha escrito não sobreviveu à medição |

#### A medição de 19/09, e o que ela corrigiu

```bash
uv run --project .claude/scripts python .claude/scripts/medir_tiques.py
```

Por mil palavras de **prosa publicável** — frontmatter, bloco de código, tabela,
comentário HTML e notas de produção fora:

| | corpus dele (568 p.) | posts do agente (1.076 p.) | artigo do agente (2.079 p.) |
|---|---:|---:|---:|
| §8 travessão | 1,8 | **0,0** | **7,7** |
| §1 não-X-mas-Y | 1,8 | 1,9 | 1,4 |
| §2 frase curta solta | **21,1** | 7,4 | 1,4 |
| §6 tríade (heur.) | 1,8 | 0,9 | 2,4 |
| §7 abertura repetida | 1 | 2 | **4** |
| §13/§16 hype · §17 autoridade · §9 qualificador | **0** | **0** | **0** |

Quatro conclusões, e duas contrariam o que esta seção dizia antes:

1. **§8 não é exceção; é a regra que mais pega, e só no texto longo.** Eu tinha
   escrito "o corpus usa, com moderação — mantém na taxa do corpus". A taxa do
   corpus é **uma ocorrência em 568 palavras**. Os posts estão em **zero**; o
   artigo, em 7,7/1.000. Aplique §8 em artigo: troque o travessão por ponto,
   vírgula, dois-pontos ou parênteses. **Ressalva honesta:** 568 palavras de DM de
   Slack não fixam uma taxa — uma ocorrência a mais dobraria o número. O que o
   corpus sustenta é *"travessão não é frequente no que ele escreve"*, não o valor.
2. **§2 é exceção confirmada, e o risco é o inverso do que eu supunha.** Frase
   curta solta é 3× mais frequente nele que nos posts do agente e **15× mais que
   no artigo**. O perigo não é a `humanizer` apagar o recurso; é o agente não
   usar, e justamente no texto longo, onde ele quebra o ritmo. (Viés conhecido: o
   corpus é DM, onde parágrafo curto é a unidade natural — o número real dele em
   texto longo deve ser menor que 21.)
3. **Hype, autoridade emprestada e qualificador empilhado deram zero nos dois
   lados.** Os gates 3a e 3b já cobrem. Não gaste passada da `humanizer` neles.
4. **§7 é tique puro do agente:** 4 frases seguidas abrindo com a mesma palavra no
   artigo, contra 1 no corpus dele.

**O padrão que a medição desenha é de gênero, não de autor.** Post do agente está
perto da voz dele; artigo do agente é onde ela se perde — travessão sobe, frase
curta some, abertura repete. É no texto longo que a `humanizer` paga o custo de
rodar.

O que ela pega e **vale inteiro**, porque não conflita com nada medido: tríade
forçada, qualificador empilhado, significância inflada ("marco", "transforma
completamente"), linguagem de venda, autoridade emprestada ("estudos mostram"
sem link), `-ing` raso, rótulo em negrito no começo de bullet, e a repetição da
mesma abertura de frase.

**O erro a evitar é o oposto do óbvio.** Aplicar a `humanizer` inteira sobre um
rascunho dele produz um texto sem tique de IA **e sem ele dentro** — que é
exatamente a falha que o passo de voice-matching existe para impedir. Ela remove
o que é de máquina; ela não sabe o que é dele.

### 3b · O guia da Creditas, na parte que vale em público

- [ ] **A informação essencial está na primeira frase.** Sem preâmbulo, sem
      "gostaríamos de informar", sem "neste post vou falar sobre".
- [ ] **Linguagem inclusiva e neutra de gênero.** Não é estilo — é obrigação, e
      pesa mais em público do que dentro de casa.
- [ ] **Nenhum jargão interno vazou**: "Nave", "Tripulação", "Pessoa
      Tripulante", "Bate-papo". Em público são Creditas, time, pessoas, reunião.
      Quem lê de fora não decifra, e jargão que exclui o leitor quebra o próprio
      pilar que deveria servir.
- [ ] **Nenhuma estrutura de comunicado interno**: saudação de abertura, bracket
      de assunto `[Update]`, fecho com canal de suporte.
- [ ] **Não presume conhecimento.** "Isso é óbvio" → "para relembrar".
- [ ] **Nenhum emoji carrega sentido sozinho.** Leitor de tela não lê o que o
      emoji quis dizer. (O corpus dele tem zero emoji, o que já resolve.)
- [ ] **Concreto no lugar de marketing.** "Acesse o novo painel aqui", não
      "clique para se transformar".

Para exemplos do lado certo e do errado:

```bash
bash .claude/skills/creditas-tomevoz/scripts/load_examples.sh pt-br
```

**Quando o texto for da Creditas e não dele** — comunicado, Slack, e-mail,
apresentação, documento —, este gate inverte: a skill `creditas-tomevoz` manda
inteira, e a voz pessoal cede.

---

## Gate 4 · Qualidade — *isto merece o tempo de quem lê?*

O gate que mais reprova, e o mais fácil de pular.

- [ ] **Uma ideia só.** Se há duas boas, são dois posts — e a fila agradece.
- [ ] **O gancho entrega o que promete.** Gancho forte com miolo morno é a pior
      combinação possível: queima a confiança de quem clicou.
- [ ] **Existe algo aqui que o leitor não conseguiria em trinta segundos de
      busca.** Se não existe, o post é resumo de documentação.
- [ ] **A consequência prática está escrita.** O que a pessoa faz diferente
      amanhã. Sem isso é observação, não contribuição.
- [ ] **Alguém pode discordar.** Texto com que ninguém discorda não diz nada.
- [ ] **Cabe sem "ver mais"?** Se o essencial está depois do corte, reorganize —
      as primeiras três linhas carregam o post.
- [ ] **A peça sobrevive sem a imagem.** Imagem reforça; não pode carregar.

**Falhou?** Reescreve, ou adia para a semana seguinte e puxa outra da fila.
Adiar é decisão legítima e barata. Publicar peça fraca custa mais caro do que
não publicar.

---

## Depois dos quatro gates

`Status: revisão` no board, e o texto vai para ele. **A revisão dele é a última,
não a única** — a skill não existe para terceirizar o julgamento, existe para
que ele receba um texto em que só reste julgar o que é dele julgar.

Quando ele pedir mudança, **registre o motivo nas notas de produção da peça.**
Correção repetida três vezes é regra que falta nesta lista.
