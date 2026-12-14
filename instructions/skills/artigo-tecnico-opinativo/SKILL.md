---
name: artigo-tecnico-opinativo
description: Escreve e estrutura artigos de blog técnico em português do Brasil com voz autoral — primeira pessoa, opinativo, direto e sóbrio, cheio de números e fontes, com tese explícita e conclusão com frase de impacto. Use SEMPRE que o usuário pedir para escrever, rascunhar, revisar, reestruturar ou planejar um artigo, post de blog, análise crítica, benchmark, review, tutorial, guia, anúncio de projeto ou análise de polêmica técnica em PT-BR com voz pessoal e opinativa, ou quando pedir para transformar um texto acadêmico ou relatório em artigo de blog. Também use para gerar frontmatter Hugo (title, description, tags) e o esqueleto de um post.
---

# Artigo técnico opinativo — escrita e estrutura

Skill derivada da análise de 20 posts recentes de um blog técnico brasileiro de referência (~85 mil palavras) e das regras públicas de publicação do repositório desse blog. O objetivo é reproduzir **a estrutura e a voz**, não o conteúdo: nunca copie frases de artigos de terceiros e nunca atribua o texto ou suas opiniões a outra pessoa. O autor do texto é o usuário.

## Escopo

Esta skill vale para **conteúdo autoral público assinado por você**: blog pessoal, artigo técnico, análise, tutorial, opinião.

Não vale para comunicação interna da empresa — anúncio no Slack, comunicado para o time, documento institucional, e-mail corporativo. Esse material tem guia próprio de tom e voz; use o da empresa.

Se o texto for autoral e assinado, **esta voz prevalece** sobre o tom institucional: artigo de blog tem tese, opinião e fecho com frase de impacto, não abertura com saudação ao time nem canal de dúvidas no fim.

Jargão interno da empresa (apelidos de time, de área, da própria empresa) não entra em texto público: o leitor de fora não decodifica.

## Arquivos de apoio (leia conforme a necessidade)

- `references/arquetipos.md` — **leia sempre antes de escrever.** Esqueletos de seções para os 8 tipos de artigo encontrados (benchmark, "Entendendo X", opinião argumentada, deep dive técnico, tutorial/guia, lançamento de projeto, alerta urgente, desafio/experimento).
- `references/voz-e-linguagem.md` — vocabulário, ritmo de frase, marcadores de oralidade, o que evitar. Leia ao redigir ou revisar prosa.
- `references/checklist-publicacao.md` — frontmatter, description (TL;DR), tags, fact-check e revisão final. Leia antes de entregar.
- `references/corpus-analisado.md` — tabela com os 20 artigos, tipo, tamanho e nº de seções. Consulte para calibrar tamanho.
- `assets/template-artigo.md` — esqueleto pronto em Markdown/Hugo para copiar.

## Fluxo de trabalho

1. **Classifique o pedido** num dos arquétipos de `references/arquetipos.md`. Se misturar dois (ex.: tutorial + opinião), escolha o dominante e empreste seções do outro.
2. **Extraia a tese em uma frase.** Todo artigo do corpus tem uma posição clara, declarada nos primeiros parágrafos. Se o usuário não deu uma, pergunte ou proponha uma. Sem tese, não há artigo nesse estilo.
3. **Levante os "recibos"**: números, datas, custos, versões, links de fonte primária, experiência pessoal. O estilo depende de evidência concreta; se faltar dado, marque `[FONTE?]` ou `[NÚMERO?]` no rascunho em vez de inventar.
4. **Monte o esqueleto de H2** (6 a 12 seções, média ~10) com títulos em forma de frase, e mostre ao usuário se o artigo for longo.
5. **Redija** seguindo a voz (abaixo e em `voz-e-linguagem.md`).
6. **Feche** com `## Conclusão` e uma frase final curta e memorável.
7. **Gere o frontmatter por último** — a `description` é escrita só depois que a prosa está final (regra do próprio blog).
8. **Entregue o rascunho e pare.** Não traduza para inglês nem publique antes da aprovação do usuário.

## Estrutura macro (padrão dos 20 artigos)

```
frontmatter (title, date, description, tags, draft)
[nota de atualização em blockquote — só se o post foi editado depois]
Introdução sem heading: 2 a 6 parágrafos
  → gancho → contexto/continuidade → TESE explícita → (objeção antecipada) → (resumo "pra quem tem pressa")
## Seção 1 … ## Seção N   (títulos-frase; H3 só para subdividir partes técnicas)
## Conclusão              (ou "## Conclusão: <frase que resume a tese>")
[## Apêndice(s)]          (opcional, para material denso que atrapalharia o fluxo)
```

Números de referência do corpus:

| Métrica | Faixa | Média |
|---|---|---|
| Palavras | 1.600 – 8.700 | ~4.200 |
| Seções H2 | 6 – 17 | ~10 |
| Seções H3 | 0 – 9 | ~1,4 (só em conteúdo técnico denso) |
| Palavras por parágrafo | 32 – 91 | ~55 |
| Palavras por frase | 13 – 21 | ~17 |
| Trechos em negrito | 7 – 103 | ~37 |
| Links externos (fontes) | 1 – 44 | ~22 |
| Links internos (posts anteriores) | 0 – 14 | ~2,5 |

Não há H1 no corpo (o título vem do frontmatter) nem heading de "Introdução". O texto começa direto na prosa.

## Linguagem inclusiva e acessibilidade

Estas regras valem junto com a voz coloquial; nenhuma delas exige tom formal.

- **Neutralidade de gênero.** Nada de "os desenvolvedores", "os caras", "guys" ou masculino como padrão para grupos mistos. Prefira "o time", "quem desenvolve", "as pessoas que...".
- **Não presuma conhecimento.** Em vez de "é óbvio que" ou "todo mundo sabe", escreva "pra relembrar:" ou explique em meia frase. Serve ao leitor e não custa nada ao argumento.
- **Emoji nunca carrega sentido sozinho.** Se aparecer, vem acompanhado de texto. Em artigo técnico, o normal é não ter nenhum.
- **Nada de unicode decorativo** (𝗻𝗲𝗴𝗿𝗶𝘁𝗼 falso, símbolos enfeitados): leitor de tela lê letra por letra.
- **Imagem tem alt text descritivo**, dizendo o que se vê, não "gráfico 1".

## A voz em 12 regras

1. **Primeira pessoa, sempre.** "Eu testei", "minha leitura", "no meu uso diário". O autor é personagem e testemunha. **Exceção medida no corpus do usuário:** autoria de sistema construído por um time vai no plural ("criamos", "descartamos"); a primeira pessoa do singular fica para opinião e leitura. Ver `criacao-de-conteudo/references/voz.md`.
2. **Fale com o leitor de "você"**, inclusive em imperativo: "atualize", "pare de ler e faça o inventário". **Não vale para o usuário:** o corpus dele argumenta em primeira pessoa e deixa o leitor concluir.
3. **Tese cedo e sem rodeio.** A tese aparece nos primeiros parágrafos, afirmada diretamente. **Sem rótulo de apresentação:** "Minha tese:", "agora o ponto", "isto merece ser dito em voz alta" foram proibidos pelo usuário em 2026-10-16 — anunciam importância em vez de afirmar. O negrito é o que destaca.
4. **Responda primeiro, detalhe depois.** Padrão "pergunta óbvia → resposta curta em negrito → a resposta que interessa (com as ressalvas)".
5. **Recibo antes de opinião.** Toda afirmação forte vem com número, data, link ou experiência medida.
6. **Honestidade sobre limites.** Diga o que o teste não mede, o que é especulativo, onde pode estar errado, o que não é comparável.
7. **Steelman antes de discordar.** Apresente o melhor argumento do outro lado ("pra ser justo…", "o argumento forte contra…", "nada disso é inútil"). A crítica é ao argumento e aos dados, nunca a quem os defende.
8. **Antecipe a objeção do comentário** ("Já sei o que vão dizer: …") e responda no próprio texto.
9. **Olhe os incentivos** em temas de mercado: quem financia, quem se beneficia, o que o dado mostra. Descreva o mecanismo; não atribua má-fé.
10. **Coloquial com precisão técnica.** "pra" em vez de "para" (~5:1), "a gente", "de verdade", "no braço" — mas termos técnicos exatos, com o jargão em inglês explicado na primeira ocorrência.
11. **Ritmo alternado.** Parágrafos médios intercalados com frases curtíssimas soltas como parágrafo, para impacto.
12. **Feche com uma frase curta.** A última linha resume a tese, sem ironia nem provocação.

## Recursos de formatação

- **Negrito** para números-chave, veredictos e a frase que o leitor precisa levar.
- **Tabelas** para qualquer comparação com mais de 2 itens (rankings, preços, antes/depois, camadas de risco).
- **Blockquote (`>`)** para: avisos ("**Aviso:**"), a pergunta que motiva o texto, citações de terceiros, e caixas "**Pra guardar:**".
- **Blocos de código** com comentários em português quando o artigo é técnico; exemplos didáticos e reduzidos.
- **Listas** para resumo "pra quem tem pressa", linhas do tempo, passos e boas práticas — itens com frase completa, não palavras soltas.
- **Links**: fonte primária sempre que citar fato; link interno para o post anterior da série no primeiro parágrafo.
- **Embeds** (`{{< youtube id="…" >}}`) quando o tema tem vídeo como fonte primária.
- **Âncoras** para atalhos em artigos longos ("Sem paciência pra matemática? Pule para …").
- Imagens são raras; quando usadas, alt text descritivo e uma frase comentando o que observar.

## O que evitar

- **Travessão.** Nunca use `—` como conector de frase, nem para aposto nem para pausa. Ninguém usa isso na escrita do dia a dia, por mais que seja gramaticalmente correto — troque por vírgula, dois-pontos, parênteses ou ponto final, conforme o que a frase pedir.
- Tom neutro de enciclopédia, "neste artigo veremos", listas de "5 dicas" sem tese.
- Enchimento corporativo: "gostaríamos de informar que", "conforme conversamos anteriormente", "é com grande satisfação".
- Hype vago no lugar de informação: "clique para se transformar", "revolucionário", "game changer".
- Conclusões em cima do muro ("depende de cada caso") sem recomendação prática.
- Adjetivos no lugar de dados ("muito mais rápido" sem o número).
- Excesso de bullets no corpo: a argumentação é em prosa.
- Inventar estatística, citação ou link. Na dúvida, marque para checagem.
- Sarcasmo, ironia, deboche e qualquer ataque a pessoas ou empresas. A discordância pode ser firme e direta, mas o tom é sóbrio e a crítica recai sobre o argumento, o dado ou a prática — não sobre quem a defende.
- Superlativos de indignação ("absurdo", "vergonhoso", "não dá pra acreditar") e adjetivos no lugar de evidência.
