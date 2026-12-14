# Tarefa agendada: finanças da conta P

Todos os dias às 10:23 Madrid. Siga o esqueleto de `.claude/prompts/agendado/README.md`.
Roda na **conta P**, com `SECOND_BRAIN_PROFILE=pessoal`: o Gmail, o Drive e o Sheets desta
conta são os pessoais, e é só por eles que extrato, ticket e ledger existem na cloud (F5).

**O padrão de toda fonte: o agente busca, o script persiste.** Você chama o MCP; o harness
grava o anexo em disco; o script lê do transcript desta sessão e do disco. **Nunca**
transcreva conteúdo de anexo, nem copie base64: é a lição da Fase 10.9.

**Forma do comando:** todo `<script>.py` citado abaixo roda como
`uv run --project .claude/scripts python .claude/scripts/<script>.py …`, um comando por vez,
sem `&&` nem `|` — é a forma que casa a `allow` sem pedir aprovação.

1. **Sync.** `.claude/scripts/sync.sh start --agendado`, um comando só. Falhou: pare,
   `FINANCAS_FALHA sync`.
2. **Lease:** `.claude/scripts/sync.sh lease adquirir financas --minutos 30`. Sai **10**:
   responda `FINANCAS_OCUPADO` e pare (sucesso, não erro).
3. **Mercadona.**
   - `Gmail__search_threads`, query `from:ticket_digital@mail.mercadona.com after:<data do
     ticket mais recente em _normalized/financas/mercadona/tickets.ndjson menos 3 dias,
     AAAA/MM/DD>`, `pageSize` 50, `view` `THREAD_VIEW_METADATA_ONLY`. **A busca não devolve
     `nextPageToken`**: se vierem 50, quebre a janela de data e busque de novo.
   - `uv run --project .claude/scripts python .claude/scripts/mercadona.py pendentes`. Sai
     0: nada novo. Sai 1: chame `Gmail__download_gmail_attachment` para cada linha que ele
     imprimiu, exatamente como impressa, e depois `mercadona.py colher`. O `colher` confere
     as três testemunhas e o tamanho em bytes; saiu diferente de 0, registre e siga.
4. **Nubank, conta e cartão.**
   - `nubank.py pendente --quieto`. Sai 0: nada a buscar, pule para o 5.
   - Sai 1: `Gmail__search_threads`, query `from:todomundo@nubank.com.br subject:Extrato
     after:<primeiro dia do mês que falta, AAAA/MM/DD>`. Depois `nubank.py pendentes`; para
     cada e-mail que ele listar, baixe os anexos (`Gmail__download_gmail_attachment`,
     `attachmentIndex` 0, 1 e 2 para extrato; 0 para fatura) e rode `nubank.py colher`.
   - Mês continua pendente sem e-mail: o extrato não foi pedido. **Isso é dele** (app →
     Conta → Extratos). Registre uma vez por mês, não todo dia.
5. **Ledger** — só se o 3 ou o 4 trouxe algo novo. Três tempos, nesta ordem:
   1. **Ler:** `Google_Drive__download_file_content`, `fileId`
      `1d7mYLIGlS96ufbN3ADCDanI2IomrhRf7BEh8M_ltNoE`, `exportMimeType`
      `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`; depois
      `ledger.py snapshot <caminho que o harness gravou>`.
   2. **Gravar:** `mercadona.py ledger` (incremental: só ticket ausente da aba) e/ou
      `nubank.py ledger` e `nubank.py cartao ledger`. Então `ledger.py outbox` e execute
      cada chamada **na ordem**, copiando o JSON como impresso.
   3. **Conferir:** exporte de novo e `ledger.py snapshot <novo caminho> --apos-escrita`.
      **Sai 1: pare de gravar**, registre a divergência e responda `FINANCAS_FALHA
      conferencia` — dado que ninguém conferiu não fica no ledger em silêncio.
6. **Agregados do cofre** (só agregado e categoria, nunca transação):
   `mercadona.py resumo --saida memory/pessoal/financas/mercadona.md` e
   `nubank.py resumo --saida memory/pessoal/financas/nubank.md`, quando a fonte mudou; depois
   o `destilado --nota <o mesmo arquivo>` de cada uma.
7. **Flush.** No `memory/pessoal/daily/<hoje Madrid>.md`, em append: o que entrou (n tickets,
   meses), o que a conferência disse, e o que está pendente de ação dele.
8. **Sync finish, que libera o lease:**

   ```bash
   .claude/scripts/sync.sh finish --tarefa financas --resultado <ok|vazio|falha> \
     --mensagem "feat(vault): personal finance sync (<n> tickets, <meses>)" \
     _raw _normalized memory/pessoal state/pessoal
   ```

9. **Telegram, silencioso**, só quando entrou algo ou falhou:
   `python3 .claude/scripts/telegram.py enviar --silencioso --titulo "💶 Finanças" --arquivo <arq>`, com o que entrou por fonte e o que pede ação dele, seguindo as regras de `.claude/prompts/telegram.md` (só agregado, nunca transação individual).
   Nunca valor de conta, número de cartão ou transação individual.
10. **Uma linha:** `FINANCAS <n> ticket(s), nubank <meses|em dia>`; sem nada novo,
    `FINANCAS_OK`.
