---
name: task-management
description: Como funciona a lista de tarefas dele e quando algo merece entrar nela — poucas, só obrigações reais. Use ao registrar qualquer coisa que precise ser feita, quando ele perguntar "o que eu tenho para fazer", "o que é prioridade", ao fechar ou largar tarefa, ao fazer a revisão semanal, ou antes de anotar pendência em qualquer outro lugar.
---

# Gestão de tarefas

A lista é curta de propósito. A anterior espelhava todas as issues de um repositório e cresceu até ele parar de olhar. **Lista que não é lida não protege ninguém.** O trabalho aqui é manter fora o que não é obrigação, não registrar tudo.

As tarefas vivem no workspace e só o engine escreve nelas. Cada workspace (pessoal e trabalho) tem a sua lista. Não existe mais issue, label nem board externo.

## O que é tarefa

Só três coisas, e é o engine que cobra:

| Tipo (`kind`) | O que é | Exige |
|---|---|---|
| `commitment` | Alguém está esperando dele | `waiting`: quem espera |
| `deadline` | Uma data que vem de fora | `due`: a data |
| `decision` | Só ele pode decidir | nada além do básico |

Toda tarefa diz **o que significa estar pronto** (`outcome`) e **por que importa** (`why`: o que acontece, ou quem fica na mão, se não for feita). Se você não consegue escrever os dois, não é tarefa.

**Não é tarefa:** ideia, leitura, "seria bom", melhoria sem dono, lembrete vago, coisa que outra pessoa vai fazer. Isso vai para `capture_create` ou para uma nota. Na dúvida, não crie.

## Quem coloca na lista

- **Ele pediu nesta conversa** ("anota aí que eu preciso...", "cria uma tarefa para..."): `task_add`.
- **Você percebeu sozinho** (numa reunião, num e-mail, num documento): `task_propose`. A proposta **não** entra na lista dele: fica aguardando a decisão dele e some sozinha em 7 dias. Proponha pouco: cabem 8, e proposta ruim gasta a atenção dele.
- **Ele decidiu sobre uma proposta:** `task_decide` com `accept` ou `drop`. Só com decisão dele.

## Limites

| Lista | Cabe |
|---|---|
| Foco | 3 |
| Ativas | 12 |
| Aguardando terceiros | 10 |
| Propostas | 8 |

Com a lista cheia o engine recusa e mostra o que está parado há mais tempo. **Pergunte a ele o que sai**; não escolha por ele e não tente outro caminho. Entrar uma coisa significa decidir sobre outra.

## Mostrar o que há para fazer

`tasks_board`. Comece sempre por `attention`: vencidas, vencendo em 48 horas e decisões pendentes. Depois o foco. Não despeje a lista inteira se ele perguntou "o que é prioridade": responda com atenção e foco, e diga quantas há no resto.

## Mudar uma tarefa

`task_update`:

- `status`: `focus`, `active`, `waiting`, `done`, `dropped`;
- `waiting` exige dizer quem ou o quê se espera;
- `dropped` exige o motivo em uma linha. Largar é resultado legítimo e desejável: tarefa que não importa mais sai, não fica;
- `due`: data nova, ou `none` para tirar (prazo externo não fica sem data);
- `note`: uma linha de andamento, que também mostra que a tarefa continua viva.

## Revisão

Uma vez por semana, ou quando ele pedir: `tasks_review`. Passe com ele por cada grupo:

- **Paradas** (sem data e sem mudança há 14 dias) e **vencidas**: "mantém com data nova, ou larga?";
- **Propostas**: "aceita ou larga?";
- **Aguardando há mais de 14 dias**: "cobra, ou larga?".

A revisão deu certo quando a lista saiu menor.

## O que não fazer

- Não crie tarefa para não esquecer um assunto. Para isso existe a captura.
- Não quebre uma obrigação em várias tarefas para caber detalhe; o detalhe vai em `note`.
- Não use GitHub, Jira, Notion ou qualquer outro lugar como lista paralela dele.
