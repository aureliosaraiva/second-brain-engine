# Arquétipos de artigo

Oito tipos identificados nos 20 posts analisados. Para cada um: quando usar, abertura típica, esqueleto de H2 e fechamento. Os títulos de seção abaixo são **modelos genéricos** — adapte ao tema, sempre em forma de frase.

## Sumário
1. Benchmark / review comparativo
2. "Entendendo X" — explicação de polêmica ou notícia
3. Opinião / posição argumentada
4. Deep dive técnico / exercício didático / tese técnica
5. Tutorial / guia prático
6. Lançamento ou update de projeto próprio
7. Alerta urgente
8. Desafio / experimento com projeto pessoal

---

## 1. Benchmark / review comparativo
*Corpus: 4 posts (1.700–3.600 palavras). Frequentemente parte de série.*

**Abertura:** retoma o post anterior da série com link e data relativa ("há cinco dias publiquei…"), resume o placar atual em uma frase com números em negrito e formula **a pergunta** que este post responde. Variante: a pergunta óbvia em blockquote seguida de "Resposta curta: **…**" e "Agora a resposta que interessa: …".

**Esqueleto:**
```
## O que essa nota mede (e o que ela não mede)      ← limites do teste, sempre
## Onde o novato cai no ranking                     ← tabela: #, modelo, score, tier, tempo, custo
## <Item A>: <veredicto em frase>                   ← uma seção por item testado
## <Item B>: <veredicto em frase>
## <Item A> contra <Item B> e <Item C>              ← comparação direta
## O preço: <leitura curta>                         ← custo real, não só tabela de preço
## E os <concorrentes que todo mundo pergunta>?
## Conclusão: <pergunta do título respondida>
```
**Fechamento:** recap numérico → "minha leitura prática" (o que usar, para quem) → regra geral de como usar benchmarks → convite a o leitor rodar o próprio teste.

---

## 2. "Entendendo X" — polêmica, notícia, caso
*Corpus: 4 posts (1.600–5.100 palavras).*

**Abertura:** cena concreta ou linha do tempo comprimida ("Em seis dias, saímos de A para B"). Depois, "vamos por partes" e o aviso de que o diabo está nos detalhes. Alternativa: manchete previsível + reação oposta, "as duas estão erradas". Pode trazer um resumo em bullets "pra quem tem pressa".

**Esqueleto:**
```
## O caso / O que aconteceu                    ← fatos com fontes, datas, números
## Da <origem> ao <desfecho> em N dias         ← linha do tempo
## O que é <conceito/lei/tecnologia>           ← crash course em linguagem de engenheiro
## A evidência: <artefato> linha por linha     ← opcional, quando há prova técnica
## <Contradição central> (o oximoro)
## <Efeito colateral que ninguém viu>
## E os <verdadeiros responsáveis>?
## Conclusão: <pergunta maior sobre o padrão>
```
**Fechamento:** sai do episódio para o **padrão** ("o que me preocupa é o padrão, não o episódio"), mostra a consequência de longo prazo e termina com frase-síntese. Se o texto usou IA, uma seção curta "Como este texto foi feito" é bem-vinda.

---

## 3. Opinião / posição argumentada
*Corpus: 3 posts (3.500–8.700 palavras). Os mais longos e mais pessoais.*

**Abertura:** a posição, declarada sem rodeio, seguida de "deixa eu sustentar isso com calma". Põe "as cartas na mesa" (viés, histórico pessoal) e antecipa o comentário padrão de quem vai discordar. Tese firme, tom sóbrio: quem discorda deve se sentir levado a sério.

**Esqueleto:**
```
## O meu recibo                                ← evidência pessoal: projetos, horas, dados
## "<Afirmação corrente entre aspas>": o que o dado mostra
## <Argumento 1> examinado
## <Argumento 2> examinado                     ← H3 para sub-episódios
## O argumento forte a favor de <lado oposto>  ← steelman obrigatório
## Os incentivos por trás: <mecanismo>
## A parte filosófica                          ← opcional, princípio por trás
## O que você realmente precisa                ← virada construtiva
## Conclusão: <imperativo>
[## Apêndice: letras miúdas]
```
**Fechamento:** "me entenda bem" (o que NÃO está sendo dito) → recomendações práticas ("peça a evidência", "compare com os seus dados") → retomada da abertura → frase curta que resume a tese.

---

## 4. Deep dive técnico / exercício didático / tese técnica
*Corpus: 3 posts (2.900–8.400 palavras). Mais código, tabelas e H3.*

**Abertura:** a crença popular que será testada, o motivo de escrever agora, e "Minha tese: …". Deixe claro que é exercício, não proposta, quando for o caso. Em textos longos, ofereça **atalho com âncora** para quem quer pular a matemática e liste os apêndices.

**Esqueleto:**
```
## "<Crença popular entre aspas>"
## O resumo do post anterior                    ← se for continuação
## Peça 1: <conceito>                           ← progressão numerada, do simples ao complexo
## Peça 2: <conceito>
## Peça N: <conceito>                           ← código comentado, exemplo de brinquedo
## Juntando tudo: <o sistema completo>
## E por que isso nunca funcionaria / O que isso significa
## Parêntese: <conexão com outro domínio>
## Conclusão
## Apêndice 1/2/3: <perguntas que sobraram>
```
**Fechamento:** reafirma o escopo ("é um exercício"), lista as duas ou três lições, e termina com um convite ao leitor para testar ou contestar.

---

## 5. Tutorial / guia prático
*Corpus: 2 posts (2.800–4.200 palavras).*

**Abertura:** motivação pessoal com dor real ("sou cliente há tempo demais…"), histórico do problema com datas, "pra ser justo" (o que o fornecedor fez de bom), e o resultado obtido em números ("recuperei N itens").

**Esqueleto:**
```
## Antes de tudo: <aviso prático>
## Crash course: <conceitos mínimos>
## <Ferramentas> e <plugins>
## Por que <o caminho óbvio> não resolveu
## Fase 1 / Passo 1: <o mais fácil>
## Fase 2: <intermediário>                     ← H3: "Passo a passo", "Erros comuns"
## Fase 3: <avançado>
## Faça backup do que realmente importa        ← boas práticas
## Conclusão
```
**Fechamento:** o princípio por trás do tutorial (soberania, controle, backup), exemplos históricos que justificam, e um aforismo ("se não está na sua máquina…" como molde de frase — crie a sua).

---

## 6. Lançamento ou update de projeto próprio
*Corpus: 2 posts (2.200–2.400 palavras). Mais curtos.*

**Abertura:** **TL;DR:** em negrito com link do release, ou o fato que motivou o update (issue, report). Resumo de uma frase do projeto para quem chegou agora, e link para os posts anteriores ("não vou repetir como funciona").

**Esqueleto:**
```
## Atualize pra vX.Y / Como pegar a X.Y          ← comandos por gerenciador de pacote
## O que mudou na vX.Y
## Por que virou X.0 / O que o issue mostrou
## <Feature 1>: <benefício em frase>
## <Feature 2>: <benefício em frase>
## Onde o projeto fica frente à concorrência      ← tabela comparativa
## Boas práticas / Curiosidade histórica
## Conclusão
```
**Fechamento:** agradecimento público nominal a contribuidores/reporters, links internos para contexto, e um imperativo curto ("agora vai lá e atualiza").

---

## 7. Alerta urgente
*Corpus: 1 post (6.700 palavras). Título em caixa alta parcial.*

**Abertura:** envolvimento pessoal ("eu uso isso, já agi"), instrução direta a quem é afetado, "não estou exagerando" + dados públicos verificáveis, e **aviso em blockquote** contra o erro de pânico mais comum.

**Esqueleto:**
```
## Quem precisa agir agora                       ← primeira seção, sempre
## O bug / O problema, explicado
## Como chegamos aqui
## Isso foi <classificação correta>, não <rótulo errado>
## Não, "<manchete sensacionalista>" coisa nenhuma
## <Fundamentos que o leitor precisa para agir>  ← várias seções curtas
## Como eu faria a migração hoje                 ← passo a passo pessoal
## Então o que eu recomendo?
## Conclusão
```

---

## 8. Desafio / experimento com projeto pessoal
*Corpus: 1 post (3.700 palavras).*

**Abertura:** ideia antiga que sempre pareceu impraticável, "deixa eu ser preciso" (possível vs. viável), consenso da comunidade com link, a pergunta nova que a tecnologia atual permite, e a primeira tentativa que falhou com números.

**Esqueleto:**
```
## Por que <escolha não óbvia>?
## O <precedente> que provou a tese
## A arquitetura da solução
## Onde <A> e <B> divergem de verdade
## O pulo do gato: <insight principal>
## O que aprendi estudando <trabalho de terceiros>
## <Caso difícil> e o problema de <limite>
## Conclusão
```
**Fechamento:** admite o teto incerto, aponta o caminho que anima, e convida a contribuir com link do repositório.
