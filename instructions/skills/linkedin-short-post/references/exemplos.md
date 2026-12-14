# Exemplos

Todos passam no `scripts/checar_post.py` sem erros. O exemplo 1 é um caso real (teaser de artigo derivado de TFM). Os exemplos 2 e 3 são ilustrativos: os números e fatos entre colchetes devem ser trocados por dados reais do usuário.

---

## Exemplo 1 — Teaser de artigo (formato 1)

**Material de origem:** artigo de ~3.000 palavras comparando RAG e grafo de conhecimento.
**Achado escolhido:** a variável de maior efeito foi o modelo, não a estratégia.
**Tamanho:** 1.041 caracteres. Gancho: 103 caracteres.

```text
RAG ou grafo de conhecimento? Medi 2.160 respostas. A variável que mais pesou não era nenhuma das duas.

No meu TFM, montei uma fintech sintética (52 microsserviços, 117 documentos, 120 perguntas) e comparei as duas estratégias com 3 modelos de famílias diferentes. Só a camada de conhecimento mudava.

O que apareceu:

→ O vencedor mudou conforme o modelo. Com um deles, o grafo ganhou com p < 0,001. Com os outros dois, o RAG ficou à frente, sem significância.
→ Trocar de modelo mexeu mais no acerto do que trocar de estratégia.
→ O RAG não acerta mais. Ele erra menos feio: responde incompleto onde o grafo responde errado com confiança.
→ Uma resposta marcada como errada pela heurística levou 2,88 de 3 do painel de juízes. Estava certa, com outras palavras.

Leitura prática: escolha o modelo primeiro, comece pelo RAG e acrescente estrutura só onde a pergunta é de relação explícita.

Limite honesto: o dataset é sintético e o gabarito é meu.

Método e tabelas no artigo, link no primeiro comentário.

#RAG #LLM #GrafosDeConhecimento
```

**Primeiro comentário:**
```text
Artigo completo, com desenho experimental, McNemar, painel cross-family e as limitações: [link]
```

**Por que funciona:**
- O gancho contém a pergunta que o leitor já tem e uma tensão ("não era nenhuma das duas") dentro de 140 caracteres.
- O contexto cabe em uma frase com três números.
- Os recibos são específicos, e o post diz explicitamente que um dos resultados não é significativo.
- A limitação aparece em uma linha e não pede desculpas.
- Ele não tenta resumir o artigo inteiro: latência, custo e as seis categorias de pergunta ficaram de fora.

**Variação de gancho:**
```text
Passei meses comparando RAG e grafo de conhecimento. O resultado mais importante não foi sobre nenhum dos dois.
```

---

## Exemplo 2 — Opinião argumentada (formato 2, ilustrativo)

```text
Se o seu assistente interno erra, o tamanho do chunk provavelmente não é o culpado.

Entendo a tentação: chunk size, overlap e top-k são os botões mais fáceis de girar, e todo tutorial começa por eles.

Mas, nos testes que rodei, trocar o modelo gerador mudou a taxa de acerto em até [19] pontos percentuais. Trocar a estratégia inteira de recuperação mudou no máximo [12].

Ou seja: antes de ajustar a recuperação, compare modelos no seu próprio conjunto de perguntas. Um conjunto pequeno e bem rotulado já ajuda.

Tuning de recuperação importa, sim. Depois.

Otimizar o parâmetro certo vale mais que otimizar bem o parâmetro errado.
```

---

## Exemplo 3 — Anúncio de marco (formato 4, ilustrativo)

Note que o post abre pelo conteúdo, não pela emoção.

```text
Um assistente técnico erra menos feio com RAG do que com grafo de conhecimento. Foi uma das conclusões do meu TFM, que defendi [data].

O trabalho comparou as duas estratégias em uma arquitetura sintética de 52 microsserviços, com 2.160 respostas avaliadas por heurística e por um painel de juízes de três famílias de modelo.

O achado que mais me surpreendeu: a escolha do modelo pesou mais do que a escolha da estratégia.

Obrigado ao Dr. Jorge Moratalla Collado pela orientação e à Universidad Europea de Madrid.

O resumo do trabalho está no primeiro comentário.
```

---

## Antes e depois (revisão)

**Antes:**
```text
🚀 Estou muito feliz em compartilhar que finalizei meu TFM!!! 🎓✨

Foi uma jornada incrível de muito aprendizado sobre IA. No cenário atual, entender RAG e grafos é fundamental.

Comentem SIM se querem saber mais! 👇

#IA #RAG #LLM #Mestrado #Tecnologia #Inovação
```

**Problemas apontados pelo verificador e pela revisão:**
- abertura-clichê;
- clichês e isca de engajamento;
- seis hashtags;
- nenhum número;
- sem tese nem achado; o leitor não aprende nada.

**Depois:** use o Exemplo 3.
