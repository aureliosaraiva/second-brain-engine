---
description: Dispara um ciclo de heartbeat no subagente `heartbeat` (Opus), sem executá-lo nesta sessão
allowed-tools: Agent
---

Invoque **agora** a ferramenta `Agent` com:

- `subagent_type`: `heartbeat`
- `description`: `ciclo de heartbeat`
- `prompt`: `Execute um ciclo de heartbeat conforme .claude/prompts/heartbeat.md.`

Depois ecoe **exatamente** a linha que o subagente devolver, e nada mais. Se vier
`HEARTBEAT_OK`, responda `HEARTBEAT_OK`.

Você é a sessão agendadora, não o ciclo. Não leia `memory/`, não chame conector
nenhum, não verifique a hora, não decida se está dentro da janela ativa e não
anuncie o que vai fazer — tudo isso é trabalho do subagente, que roda no modelo
dele. Uma chamada de ferramenta, uma linha de resposta.
