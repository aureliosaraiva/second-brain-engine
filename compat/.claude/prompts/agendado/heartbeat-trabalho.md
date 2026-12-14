# Tarefa agendada: heartbeat da conta T

Dias úteis, de hora em hora às :37, das 10:37 às 19:37 Madrid. Siga o esqueleto de
`.claude/prompts/agendado/README.md`.

1. **Sync.** O passo 1 do `README.md` desta pasta — `.claude/scripts/sync.sh start
   --agendado`, um comando só, nada em volta. Falhou, pare e responda
   `HEARTBEAT_FALHA sync`.
2. **Ciclo.** Leia `memory/trabalho/HEARTBEAT.md` e execute `.claude/prompts/heartbeat.md`
   **direto nesta sessão**, sem o subagente `heartbeat`. O subagente existe para a sessão
   `/loop` do Mac não acumular histórico; aqui cada disparo já é uma sessão nova e
   descartável, e o modelo é o da própria tarefa.
   - O contexto (`SOUL`, `USER`, `MEMORY`, daily logs) já foi injetado pelo hook. Não
     releia.
   - Fora da janela ou delta vazio: siga para o passo 4 mesmo assim, se o state mudou
     (`last_run`, `last_checked`). Nada mudou: pule direto para o 5.
3. **Flush.** O que o ciclo decidiu registrar já foi para o daily log dentro do próprio
   ciclo. Não duplique.
4. **Sync finish:**

   ```bash
   .claude/scripts/sync.sh finish --tarefa heartbeat-trabalho --resultado <ok|vazio|falha> \
     --mensagem "chore(memory): heartbeat cycle <HH:MM> Madrid"
   ```

5. **Uma linha:** `HEARTBEAT_OK`, `HEARTBEAT_SEMEADO`, ou o que **foi feito** com o item
   *agora* primeiro, em até 120 caracteres. É o que chega ao celular dele.
