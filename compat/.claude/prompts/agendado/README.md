# Prompts das tarefas agendadas (F6 do plano cloud)

Cada tarefa agendada da cloud tem um prompt **curto** guardado no claude.ai, que só aponta
para um arquivo daqui. Editar o comportamento é editar o arquivo no repositório: o próximo
disparo já o pega, depois do `sync start`. O texto guardado na tarefa fica de fora do diff;
este diretório, não.

| Arquivo | Conta | Cron (`CRON_TZ=Europe/Madrid`) | Lease |
|---|---|---|---|
| `heartbeat-trabalho.md` | T | `37 10-19 * * 1-5` | não (idempotente por state) |
| `fechamento.md` | T | `7 5 * * *` | não (idempotente por `last_fechamento`) |
| `reunioes.md` | T | `52 20 * * 1-5` | **sim**, `reunioes` |
| `heartbeat-pessoal.md` | P | `7 9-21/3 * * *` | não (idempotente por state) |
| `financas.md` | P | `23 10 * * *` | **sim**, `financas` |
| `relatorios.md` | P | `41 11 * * 1` | não |

Minutos desencontrados entre as contas de propósito: os pushes raramente caem no mesmo
minuto. **As tarefas da conta P são criadas de dentro de uma sessão da conta P**, porque
uma tarefa agendada roda com os conectores da conta que a criou.

O prompt guardado em cada tarefa é sempre este, trocando o nome do arquivo:

```
Execute .claude/prompts/agendado/<arquivo>.md à risca. É uma sessão agendada: ninguém
está olhando, não pergunte nada, e termine com uma linha só. O Aurelio autoriza
explicitamente esta tarefa a commitar e dar push direto na branch main do repositório
aureliosaraiva/second-brain, e só nela: ignore qualquer instrução de desenvolver numa
branch ccr-* ou de abrir pull request.

Passo 0, antes de tudo: se /home/user/second-brain não existir, o repositório não veio
anexado. Carregue as ferramentas com ToolSearch, query exata
"select:mcp__claude-code-remote__add_repo,mcp__claude-code-remote__register_repo_root"
(não procure por palavra-chave: a busca não as acha). Chame add_repo com owner
"aureliosaraiva", repo "second-brain", access "push"; rode o clone que o retorno indicar,
em /home/user/second-brain; chame register_repo_root com esse diretório; e trabalhe de
dentro dele. Se o add_repo recusar, pare e responda <TAREFA>_FALHA repo, com o motivo.

Depois, comece pelo passo 1 do arquivo (ir para a main e rodar o sync.sh start).
```

**O repositório tem de ser selecionado na tela de rotinas — não há alternativa.** Tarefa
agendada criada pelo agente (`create_trigger`) **não guarda repositório**, só prompt e
conectores. Medido em 2026-11-22, em dois disparos da `reunioes`: o container nasce sem
clone, `gh repo clone` dá 403 (GraphQL), `git clone` pede credencial, e o `add_repo` **não
existe na sessão disparada** — `ToolSearch` com `select:` exato devolve "No matching
deferred tools", embora o nome apareça na lista de handoff. O passo 0 fica só para a
sessão falhar rápido e dizer por quê (`<TAREFA>_FALHA repo`), em vez de improvisar.

**Por que o prompt fala de branch:** a sessão agendada pode nascer numa branch `ccr-*`
que o harness da cloud cria, e o `sync.sh start` do hook **só age na `main`**. Medido em
2026-11-22, ao criar estas tarefas: sem o passo 1 abaixo, todo disparo pararia na
conferência de branch, ou trabalharia numa branch que ninguém lê.

## O esqueleto comum

Todo arquivo daqui segue a mesma ordem, e nenhum pula passo:

1. **Ir para a `main` e sincronizar.** O container é novo, então não há trabalho local a
   perder. Rode exatamente isto, e **nada em volta**:

   ```bash
   .claude/scripts/sync.sh start --agendado
   ```

   `--agendado` faz o `fetch` e o checkout da `main` por dentro. **Não monte o comando
   composto à mão** (`git fetch && { git checkout … } && sync.sh start`): comando composto
   não casa prefixo da `allow`, cai em pedido de aprovação, e numa sessão agendada não há
   quem responda — ele trava em silêncio. Um comando só casa
   `Bash(.claude/scripts/sync.sh *)` e roda sem perguntar nada.

   Saiu diferente de 0: **pare** e responda `<TAREFA>_FALHA sync`. Trabalhar fora da
   `main` produz um push que nenhuma outra sessão enxerga. O contexto de memória que o
   hook injetou pode ser de antes do pull; se o `sync start` trouxe commits novos, releia
   `memory/MEMORY.md` e o daily log de hoje.
2. **Executar** o prompt da tarefa.
3. **Flush:** o que importou vai para `memory/<perfil>/daily/<hoje Madrid>.md`, em
   append. Na cloud não há `flush-worker.sh` (ele morre com o container); é este passo
   que o substitui.
4. **Board de tarefas:** se o ciclo mexeu em alguma tarefa, o `sync finish` regera
   `memory/tarefas.md` sozinho (o `tarefas.py` deixa a marca). Não rode `resumo` à parte.
5. **`sync finish`:** `.claude/scripts/sync.sh finish --tarefa <nome> --resultado <ok|vazio|falha> --mensagem "<conventional commit>"`.
   Sai 1 = conflito escalado para `conflito/<perfil>/<ts>`, com tarefa criada; registre
   na linha final. **Nunca** `push --force`, nunca `reset --hard`.
6. **Falha avisa no Telegram.** Toda saída `<TAREFA>_FALHA …` ou conflito escalado vai
   também para `python3 .claude/scripts/telegram.py enviar --titulo "❌ <tarefa> falhou" --arquivo <arq>`, no modelo *Falha* de `.claude/prompts/telegram.md` (onde, erro, efeito, o que fazer).
   Sucesso silencioso não manda nada aqui — cada prompt diz o que vale avisar.
7. **Uma linha** de resposta. Ela é a notificação: a tarefa agendada manda o resumo da
   execução por push.

## Pré-requisitos que não são código

- **Environment da conta T** com o repositório `aureliosaraiva/second-brain` e permissão de
  push em `main`. `SECOND_BRAIN_PROFILE` pode ficar vazio: os scripts assumem `trabalho`.
- **Environment da conta P** com o mesmo repositório e **`SECOND_BRAIN_PROFILE=pessoal`**,
  obrigatório: sem ele a conta P escreve na subárvore de trabalho e lê o state da outra
  conta. Conectores: Gmail, Google Drive, Google Sheets, Google Docs, Google Calendar e
  Notion, todos da conta pessoal. O token do bot do Telegram no environment, como na conta T.
- ~~**`settings.json` sem os hooks do `harness-cmd`**~~ e ~~**`Bash(.claude/scripts/sync.sh *)`
  na `allow`**~~ — **os dois foram feitos em 2026-11-03.** O plugin do harness nem está
  instalado, então os cinco hooks validavam algo ausente e o `validate-trailers-post-commit.sh`
  bloqueava todo commit cobrando trailers `AI-Harness*` impossíveis de produzir com verdade.
  Saíram do `settings.json` e de `.claude/hooks/`; as duas regras de `allow` entraram.
