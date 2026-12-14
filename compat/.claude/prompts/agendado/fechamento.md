# Tarefa agendada: fechamento do dia

Todo dia às 05:07 Madrid (meia-noite BRT no verão europeu, 01:07 BRT no inverno — erra
sempre para tarde, que é o lado seguro; Fase 11). Siga o esqueleto de
`.claude/prompts/agendado/README.md`.

1. **Sync.** O passo 1 do `README.md` desta pasta — `.claude/scripts/sync.sh start
   --agendado`, um comando só, nada em volta. Falhou, pare e responda
   `FECHAMENTO_FALHA sync`. O pull é o que traz o daily log **pessoal**, escrito pela conta P: sem ele, o lado
   pessoal da página sai vazio.
2. **Fechamento.** Execute `.claude/prompts/fechamento.md` inteiro. O passo 2b pode
   capturar reuniões (com o lease `reunioes`) quando a tarefa das 20:52 não cobriu o fim
   da tarde brasileira; o lease é liberado ali mesmo, não no passo 4.
3. **Flush.** Uma linha em `memory/trabalho/daily/<DIA+1>.md`, `## Fechamento — HH:MM
   Madrid / HH:MM BRT`: dias fechados, páginas publicadas, estado do aviso no Slack.
4. **Sync finish** (sobe o `last_fechamento`; sem ele o próximo container fecha o dia de
   novo):

   ```bash
   .claude/scripts/sync.sh finish --tarefa fechamento --resultado <ok|falha> \
     --mensagem "chore(memory): daily closing for <DIA>"
   ```

5. **Uma linha:** a mesma do passo 7 do `fechamento.md`.
