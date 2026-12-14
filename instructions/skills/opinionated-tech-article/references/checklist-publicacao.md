# Checklist de publicação

Baseado nas regras públicas do repositório do blog (Hugo + tema Hextra) e no padrão observado nos 20 posts.

## 1. Frontmatter

```yaml
---
title: "Título chamativo: com pergunta ou tese?"
date: '2026-09-15T10:00:00-03:00'   # ISO 8601 com fuso -03:00
slug: titulo-em-kebab-case           # opcional
description: "TL;DR concreto do artigo final."
tags:
- tag-central-1
- tag-central-2
draft: true
---
```

- Caminho do arquivo: `content/AAAA/MM/DD/slug/index.md`.
- Campos obrigatórios para publicar: `title`, `date`, `description`, `tags`, `draft`.

## 2. Description (TL;DR)

- Escreva **depois** que a prosa estiver final. Nunca antes.
- 1 a 3 frases, 25 a 60 palavras.
- Concreta: números, nomes, versões, veredicto. Nada de "neste artigo falo sobre…".
- Primeira pessoa é bem-vinda ("Testei…", "Comparo…", "Analiso…").
- Molde: **[o que aconteceu/o que fiz] + [resultado com número] + [minha conclusão ou o que o leitor leva].**
- Se houver versão em inglês, traduza a description final fielmente; não resuma o texto inglês de forma independente.

## 3. Tags

- 2 a 4 tags centrais, em kebab-case, em português.
- Reutilize tags existentes; nunca crie variantes de grafia, plural ou tradução.
- Marque o assunto central, não cada tecnologia citada de passagem.
- Tags de série/projeto recorrente sempre que o post fizer parte dela.
- Tags reservadas: `off-topic` para posts fora de tecnologia.

## 4. Conteúdo

- [ ] Tese declarada nos primeiros 3 parágrafos
- [ ] Link para o post anterior da série (se houver) no início
- [ ] Toda afirmação forte tem número, data ou fonte
- [ ] Nenhum `[FONTE?]` ou `[NÚMERO?]` restante
- [ ] Seção explícita sobre limites/ressalvas (em benchmarks e análises)
- [ ] Steelman do lado oposto (em textos opinativos)
- [ ] Tabelas para comparações com 3+ itens
- [ ] Títulos de H2 em forma de frase
- [ ] `## Conclusão` com recomendação prática e frase final curta
- [ ] Sem H1 no corpo, sem heading "Introdução"
- [ ] Sem jargão interno da empresa que o leitor de fora não decodifica
- [ ] Linguagem neutra de gênero; nenhum "é óbvio que"
- [ ] Imagens com alt text descritivo

## 5. Fact-check

- Revise afirmação por afirmação contra a fonte original.
- Uma boa prática do próprio blog: passar o rascunho por **outro** LLM só para checagem de fatos e caçar estatística inventada.
- Datas relativas ("semana passada", "há cinco dias") precisam bater com a data do post.

## 6. Revisão de voz ("humanizar")

- [ ] "pra" predominante sobre "para"
- [ ] Sem frases de IA genérica: "Em resumo", "Vale ressaltar que", "No cenário atual", "mergulhar fundo", "é importante notar"
- [ ] Sem listas onde deveria haver argumentação em prosa
- [ ] Alternância de frases médias e curtíssimas
- [ ] Negrito em números e veredictos, não em frases inteiras aleatórias
- [ ] Travessões com moderação
- [ ] Sem sarcasmo, ironia ou ataque a pessoas e empresas; a crítica recai sobre o argumento

## 7. Entrega

1. Entregue o rascunho em PT-BR e **pare** para revisão.
2. Só depois da aprovação: tradução (se houver), description final, commit.
3. Nunca publique com `draft: false` sem aprovação explícita.
