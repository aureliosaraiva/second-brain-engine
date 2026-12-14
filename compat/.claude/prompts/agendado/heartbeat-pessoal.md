# Tarefa agendada: heartbeat da conta P

Todos os dias, a cada 3 horas às :07, das 09:07 às 21:07 Madrid (D3 do plano cloud). Siga
o esqueleto de `.claude/prompts/agendado/README.md`. Roda na **conta P** (claude.ai
pessoal), com `SECOND_BRAIN_PROFILE=pessoal` no environment.

1. **Sync.** O passo 1 do `README.md` desta pasta — `.claude/scripts/sync.sh start
   --agendado`, um comando só, nada em volta. Falhou, pare e responda
   `HEARTBEAT_FALHA sync`.
2. **Perfil.** `SECOND_BRAIN_PROFILE` diferente de `pessoal`: pare e responda
   `HEARTBEAT_FALHA perfil` — rodar como `trabalho` escreveria na subárvore errada e
   marcaria como visto o state da outra conta.
3. **Ciclo.** Leia `memory/pessoal/HEARTBEAT.md` e execute `.claude/prompts/heartbeat.md`
   **direto nesta sessão**, sem o subagente `heartbeat`.
   - O contexto (`SOUL`, `USER`, `MEMORY`, `MEMORY-pessoal`, daily logs) já foi injetado
     pelo hook. Não releia.
   - **Sem briefing** e **sem canal de comando**: os dois são da conta T, que tem Slack.
   - **Finanças não são deste ciclo** — são da tarefa `financas`. Aqui só se reporta o que
     ela deixou como falha no daily log.
   - Fora da janela ou delta vazio: siga para o passo 4 mesmo assim, se o state mudou.
     Nada mudou: pule direto para o 5.
4. **Sync finish:**

   ```bash
   .claude/scripts/sync.sh finish --tarefa heartbeat-pessoal --resultado <ok|vazio|falha> \
     --mensagem "chore(memory): personal heartbeat cycle <HH:MM> Madrid"
   ```

5. **Uma linha:** `HEARTBEAT_OK`, `HEARTBEAT_SEMEADO`, ou o que **foi feito** com o item
   *agora* primeiro, em até 120 caracteres.
