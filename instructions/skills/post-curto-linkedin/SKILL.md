---
name: post-curto-linkedin
description: Escreve posts curtos para o LinkedIn em português do Brasil (500 a 1.300 caracteres), com gancho dentro do corte do "ver mais", voz em primeira pessoa, direta, sóbria e com dados concretos, sem clichês de LinkedIn. Use SEMPRE que o usuário pedir um post, publicação, texto, chamada ou divulgação para o LinkedIn, inclusive para transformar artigo, TFM, benchmark, projeto, lançamento, conquista, aprendizado ou opinião técnica em post, mesmo que não diga "curto". Também use para revisar ou encurtar um post de LinkedIn existente.
---

# Post curto no LinkedIn

Transforma uma ideia, um resultado ou um artigo longo num post de LinkedIn que se sustenta sozinho e para o scroll nas duas primeiras linhas. Mesma voz da skill `artigo-tecnico-opinativo` (primeira pessoa, tese clara, dados antes de opinião, sem ironia nem provocação), adaptada a uma plataforma sem Markdown e com leitura majoritariamente no celular.

## Escopo

Vale para **post pessoal, assinado por você**: resultado de pesquisa, opinião técnica, aprendizado, marco de carreira.

Não vale para post institucional publicado na página da empresa nem para comunicado interno; esse material segue o guia de tom e voz da própria empresa. Se você anuncia algo do empregador no seu perfil, os fatos e o que pode ser dito seguem a regra da empresa, mas a voz do post continua sendo a sua.

## Arquivos de apoio

- `references/formatos.md` — **leia antes de escrever.** Seis formatos de post com esqueleto e tamanho-alvo.
- `references/exemplos.md` — exemplos completos, incluindo um derivado de artigo técnico.
- `scripts/checar_post.py` — **rode sempre antes de entregar.** Conta caracteres, mostra o que aparece antes do "ver mais", detecta Markdown, negrito Unicode, excesso de hashtags e clichês.

## Números da plataforma

| Item | Valor | Observação |
|---|---|---|
| Limite do post | 3.000 caracteres | Oficial |
| Corte do "ver mais" no celular | ~140 caracteres | Observado, não publicado; muda sem aviso |
| Corte no desktop | ~210 caracteres | Observado |
| Faixa desta skill ("curto") | **500 a 1.300 caracteres** | Abaixo de ~400 tende a engajar menos; posts de 1.300 a 2.500 costumam engajar mais, então "curto" é escolha de concisão, não de alcance |
| Comentário | até 1.250 caracteres | Bom lugar pro link e pro detalhe extra |

## Fluxo

1. **Descubra o material e o objetivo.** O que aconteceu, qual número prova, o que o leitor deve fazer ou pensar. Se o usuário colou um artigo, o post é um recorte, não um resumo.
2. **Escolha um formato** em `references/formatos.md`.
3. **Extraia uma ideia só.** Post curto com três teses vira post sem tese. Escolha o achado mais contraintuitivo ou mais útil.
4. **Escreva o gancho primeiro** e faça caber em ~140 caracteres, com a tese ou a tensão dentro dele.
5. **Escreva o corpo** com 2 a 4 "recibos": número, fato, experiência.
6. **Feche** com uma frase de efeito ou uma pergunta específica, e uma chamada leve se houver link.
7. **Rode o verificador**:
   ```bash
   python3 scripts/checar_post.py post.txt
   ```
   Corrija tudo que ele apontar como ERRO; avalie os AVISOS.
8. **Entregue** 2 variações de gancho (quando fizer sentido), o post em bloco de texto puro pronto pra copiar, a contagem de caracteres e, se houver link, o texto do primeiro comentário separado.

## Anatomia do post

```
[Gancho: 1 a 2 linhas, ≤140 caracteres, com tese, número ou tensão]

[Contexto: 1 a 2 frases. O que fiz / o que aconteceu.]

[Recibos: 2 a 4 linhas curtas, com números.]

[Virada: o que isso significa. A frase que a pessoa vai lembrar, sem provocação.]

[Fechamento: pergunta específica OU chamada leve ("link no primeiro comentário").]

[0 a 3 hashtags, só se ajudarem na descoberta]
```

## Regras de escrita

1. **Primeira pessoa e "você".** Nada de "a empresa tem o prazer de…" em perfil pessoal.
2. **A tese vai no gancho.** Não abra com contexto, saudação ou "Hoje quero compartilhar".
3. **Parágrafos de 1 a 2 frases**, separados por linha em branco. No celular, bloco de 5 linhas vira parede.
4. **Números concretos** no lugar de adjetivos: "2.160 respostas", não "muitos testes".
5. **Uma ideia por post.** O resto vai pro artigo, pro comentário ou pro próximo post.
6. **Honestidade** sobre limites em uma frase, quando o post apresenta resultado ("amostra sintética", "um modelo só", "sem significância").
7. **Registro coloquial profissional:** "pra" é aceitável, gíria pesada e palavrão não. Nada de sarcasmo, deboche ou indireta a pessoas e empresas: discorde do argumento, com dado.
8. **Sem Markdown.** O LinkedIn não renderiza `**negrito**`, `#` ou links `[texto](url)`. Ênfase se faz com posição na frase e quebra de linha.
9. **Sem negrito/itálico Unicode** (𝗮𝘀𝘀𝗶𝗺). Leitores de tela leem letra por letra e a busca não indexa.
10. **Listas com moderação:** até 4 itens, marcados com "→" ou "•", cada item com frase completa.
11. **Emojis:** zero ou um ou dois funcionais. Nunca um por linha.
12. **Neutralidade de gênero:** nada de "os caras", "guys" ou masculino como padrão para grupo misto.
13. **Não presuma conhecimento:** troque "é óbvio" e "todo mundo sabe" por "pra relembrar" ou por meia frase de explicação.
14. **Emoji nunca sozinho:** se carrega informação, vem com texto ao lado.
15. **Link:** é prática comum colocar no primeiro comentário e avisar no post. Não é regra oficial; se o usuário preferir no corpo, respeite.
16. **Nunca travessão (`—`).** Gramaticalmente correto, mas ninguém escreve assim no dia a dia — troque por vírgula, dois-pontos, ponto final ou quebra de linha.

## O que evitar (e o verificador procura)

- Travessão (`—`) em qualquer posição: use vírgula, dois-pontos, ponto final ou quebra de linha.
- Aberturas-clichê: "Estou muito feliz em anunciar", "Hoje quero compartilhar", "Você sabia que…", "Pare tudo".
- Isca de engajamento: "Comente SIM", "Concorda?" solto, "Marque alguém que…".
- Enchimento corporativo: "Gostaríamos de informar que", "Conforme conversamos anteriormente", "É com grande satisfação".
- Hype vago: "clique para se transformar", "revolucionário", "desbloqueie seu potencial".
- Frases de IA genérica: "No cenário atual", "Vale ressaltar", "Em um mundo cada vez mais", "mergulhar fundo", "jornada", "game changer".
- "Broetry" exagerado: uma palavra por linha para parecer profundo.
- História inventada ou dramatizada ("fui demitido e aprendi…") que não aconteceu.
- Números sem fonte ou arredondados pra impressionar.
- Humildade falsa ("não sou nenhum especialista, mas meu artigo foi aceito na…").
- Mais de 3 hashtags.

## Transformando artigo longo em post

1. Pegue **o achado que contradiz a expectativa** do leitor.
2. Gancho = o achado em uma frase.
3. Corpo = como mediu (1 linha) + 2 ou 3 números + a leitura prática.
4. Uma frase de limitação honesta.
5. Chamada pro artigo no primeiro comentário.
6. Não tente cobrir todas as seções. Se precisar, sugira uma série de 2 ou 3 posts, cada um com um achado.
