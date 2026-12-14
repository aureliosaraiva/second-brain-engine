# Instruções

Procedimentos que os agentes seguem. São servidos pelo engine (ferramentas `instrucoes_listar` e `instrucao_ler`), não lidos de dentro de um vault.

- `skills/`: uma pasta por procedimento, com `SKILL.md` e arquivos de apoio. Vieram do legado sem alteração.
- `index.json`: quais workspaces enxergam cada procedimento.
- `legacy/`: `CLAUDE.md` e `COWORK.md` do legado, guardados como material de origem. Descrevem o sistema antigo (agente dentro do repositório, hooks do Claude Code) e não são servidos aos agentes; servem de fonte para escrever instruções novas.
