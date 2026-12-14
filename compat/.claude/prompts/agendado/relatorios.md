# Tarefa agendada: relatórios financeiros da conta P

Segundas às 11:41 Madrid, depois da tarefa `financas` do dia. Siga o esqueleto de
`.claude/prompts/agendado/README.md`. Roda na **conta P**.

**Forma do comando:** todo `<script>.py` citado abaixo roda como
`uv run --project .claude/scripts python .claude/scripts/<script>.py …`, um comando por vez,
sem `&&` nem `|` — é a forma que casa a `allow` sem pedir aprovação.

1. **Sync.** `.claude/scripts/sync.sh start --agendado`, um comando só. Falhou: pare,
   `RELATORIOS_FALHA sync`.
2. **Snapshot do ledger.** `Google_Drive__download_file_content`, `fileId`
   `1d7mYLIGlS96ufbN3ADCDanI2IomrhRf7BEh8M_ltNoE`, `exportMimeType`
   `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`; depois
   `uv run --project .claude/scripts python .claude/scripts/ledger.py snapshot <caminho>`.
   Os dois relatórios leem a planilha pelo snapshot: sem ele, leem o de ontem ou nada.
   - Se `ledger.py outbox` mostrar fila pendente, **não gere**: há gravação da `financas`
     sem conferência. Responda `RELATORIOS_FALHA fila` e avise no Telegram.
3. **Gerar:**
   - `relatorio_financeiro.py` → `_reports/financeiro.html`
   - `dashboard_mercado.py` → `_reports/mercado.html`

   Saiu diferente de 0: registre e siga com o outro.
4. **Flush.** Uma linha no `memory/pessoal/daily/<hoje Madrid>.md`: o que foi regerado e o
   número de manchete de cada um (lançamentos, % sem categoria, tickets).
5. **Sync finish:**

   ```bash
   .claude/scripts/sync.sh finish --tarefa relatorios --resultado <ok|falha> \
     --mensagem "chore(vault): regenerate finance reports" _reports memory/pessoal state/pessoal
   ```

   Cada regeração põe ~360 KB de blob no histórico; uma vez por semana é o teto combinado
   na Fase 10.7.
6. **Uma linha:** `RELATORIOS_OK (<n> lançamentos, <p>% sem categoria; <t> tickets)`.
