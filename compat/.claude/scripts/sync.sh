#!/usr/bin/env bash
# sync.sh — o protocolo de git entre as duas contas (F1 do plano cloud).
#
# Duas contas claude.ai escrevem no mesmo repositório, em sessões cloud que
# podem se sobrepor. Quem não deu push não fez o trabalho: o próximo processo
# não vai enxergar. Este script é o único caminho de entrada e saída de uma
# sessão agendada.
#
#   sync.sh start [--hook] [--agendado]      pull antes de trabalhar
#                                            --agendado: vai para a main antes
#   sync.sh finish [--mensagem M] [--tarefa T [--resultado R]] [--deixar-conflito]
#                  [--manter-lease] [pathspec…]
#                                            commit + push, com rebase e retry
#   sync.sh lease adquirir <workflow> [--minutos N]
#   sync.sh lease liberar  <workflow>
#   sync.sh status                           o que falta sincronizar
#
# Saída:
#   0  ok
#   1  conflito escalado (branch conflito/<perfil>/<ts> publicada) ou erro
#   2  uso errado
#   3  conflito em arquivo curado deixado em aberto (só com --deixar-conflito)
#   10 lease ocupado por outra sessão — é sucesso para quem chamou: não rodar
#
# Política de conflito, em três camadas (plano, seção 3):
#   1. evitar: cada conta escreve no que é dela (posse de arquivo);
#   2. resolver sozinho: append-only é `merge=union` no .gitattributes; arquivo
#      gerado fica com a versão do remoto e é regenerado; lease fica com quem
#      chegou primeiro;
#   3. escalar: o resto (memória curada, código, _raw/) vai para uma branch
#      conflito/… e vira tarefa. Nunca push --force, nunca reset --hard, nunca
#      escolher um lado inteiro de memória curada.
#
# Variáveis (os testes usam todas):
#   SB_REPO_DIR        raiz do repositório (padrão: dois níveis acima daqui)
#   SB_SYNC_REMOTE     remoto (origin)
#   SB_SYNC_TENTATIVAS tentativas de push (5)
#   SB_SYNC_BACKOFF    base do backoff em segundos (2); 0 nos testes
#   SB_SYNC_TAREFA     0 desliga a criação de tarefa no passo de falha
#   SB_SYNC_REGERAR    0 desliga a regeneração de derivados
set -uo pipefail

RAIZ="${SB_REPO_DIR:-${SECOND_BRAIN_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}}"
# Código e vault podem morar em repositórios diferentes: CODIGO é sempre onde
# este arquivo está; os scripts Python recebem o vault por SECOND_BRAIN_ROOT.
CODIGO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export SECOND_BRAIN_ROOT="$RAIZ"
REMOTO="${SB_SYNC_REMOTE:-origin}"
RAMO_AGENDADO="main"
# O perfil do vault (workspace/config.env) vence a variável; ver lib/second-brain.sh.
PERFIL="$(sed -nE 's/^[[:space:]]*SECOND_BRAIN_PROFILE[[:space:]]*=[[:space:]]*//p' "$RAIZ/workspace/config.env" 2>/dev/null | tail -1)"
PERFIL="${PERFIL:-${SECOND_BRAIN_PROFILE:-trabalho}}"
TENTATIVAS="${SB_SYNC_TENTATIVAS:-5}"
BACKOFF="${SB_SYNC_BACKOFF:-2}"
DADOS="$RAIZ/.claude/data"

# Arquivo que o plugin harness reescreve a cada SessionStart. Não é trabalho de
# ninguém e conflitaria em toda execução; o sync o devolve ao estado do commit.
# Sai junto com os hooks do harness na F7.
IGNORADOS=(.claude/context.json)

# O que `finish` adiciona quando não recebe pathspec: dado, nunca código.
# Código só muda em sessão interativa, e entra por pathspec explícito.
PATHSPEC_PADRAO=(memory state _raw _normalized _reports
  00-Inbox 01-Projetos 02-Areas 03-Recursos 04-Arquivo 05-Modelos-e-Servicos Templates)

TRAILER="Co-Authored-By: Claude <noreply@anthropic.com>
AI-Assisted: yes
AI-Tool: claude-code
Profile: $PERFIL"

g()   { git -C "$RAIZ" "$@"; }
log() { printf 'sync: %s\n' "$*" >&2; }

# Durante um rebase o HEAD fica destacado; o ramo de verdade está em head-name.
ramo_atual() {
  local r gd
  r="$(g symbolic-ref --quiet --short HEAD 2>/dev/null)" && { printf '%s' "$r"; return; }
  gd="$(g rev-parse --absolute-git-dir 2>/dev/null)" || return 0
  for r in "$gd/rebase-merge/head-name" "$gd/rebase-apply/head-name"; do
    [ -f "$r" ] && { sed 's#^refs/heads/##' "$r"; return; }
  done
}
# `--git-path` devolve caminho relativo ao repositório, e o `[ -d ]` roda no
# diretório corrente do script: com `git -C` os dois não coincidem, e o teste
# respondia "não há rebase" sempre. O caminho absoluto do .git resolve.
rebase_em_curso() {
  local gd; gd="$(g rev-parse --absolute-git-dir 2>/dev/null)" || return 1
  [ -d "$gd/rebase-merge" ] || [ -d "$gd/rebase-apply" ]
}

dormir() { # $1 = tentativa (1…)
  [ "$BACKOFF" = "0" ] && return 0
  local s=$(( BACKOFF * (1 << ($1 - 1)) + RANDOM % 4 ))
  sleep "$s"
}

# A sessão agendada pode nascer numa branch `ccr-*` que o harness da cloud cria,
# e trabalhar fora da main produz um push que nenhuma outra sessão enxerga.
#
# Isto mora aqui, e não no prompt, por causa da permissão: o passo 1 era um
# comando composto (`git fetch && { git checkout || git checkout -b; } && sync.sh
# start`), e comando composto **não casa prefixo da `allow`** — cai em pedido de
# aprovação, que numa sessão agendada não tem quem responda. Como um comando só,
# casa `Bash(.claude/scripts/sync.sh *)` e roda sem perguntar nada.
ir_para_ramo_agendado() {
  local i
  for i in 1 2 3 4; do
    g fetch -q "$REMOTO" "$RAMO_AGENDADO" 2>/dev/null && break
    [ "$i" = 4 ] && { log "fetch de $REMOTO/$RAMO_AGENDADO falhou 4 vezes"; return 1; }
    dormir "$i"
  done
  [ "$(ramo_atual)" = "$RAMO_AGENDADO" ] && return 0
  # Trocar de ramo no meio de um rebase destrói o estado dele.
  rebase_em_curso && { log "rebase em curso; não troco de ramo"; return 1; }
  g checkout -q "$RAMO_AGENDADO" 2>/dev/null && return 0
  g checkout -q -b "$RAMO_AGENDADO" "$REMOTO/$RAMO_AGENDADO" 2>/dev/null && return 0
  log "não consegui ir para $RAMO_AGENDADO"
  return 1
}

restaurar_ignorados() {
  local f
  for f in "${IGNORADOS[@]}"; do
    g ls-files --error-unmatch -- "$f" >/dev/null 2>&1 && g checkout -q -- "$f" 2>/dev/null
  done
  return 0
}

# `git add -A -- a b c` aborta INTEIRO se um dos caminhos não existir, e o
# commit sai vazio com cara de sucesso. Só entra o que existe em disco ou no
# índice (este último cobre pasta apagada).
adicionar_padrao() {
  local p existentes=()
  for p in "${PATHSPEC_PADRAO[@]}"; do
    if [ -e "$RAIZ/$p" ] || [ -n "$(g ls-files -- "$p" | head -1)" ]; then existentes+=("$p"); fi
  done
  [ "${#existentes[@]}" -gt 0 ] && g add -A -- "${existentes[@]}"
}

sujo() { # algo rastreado modificado, ou não rastreado fora do .gitignore
  restaurar_ignorados
  [ -n "$(g status --porcelain 2>/dev/null)" ]
}

sessao_id() { # identidade desta sessão para lease; o container é a sessão
  local f="$DADOS/tmp/sync-sessao"
  mkdir -p "$DADOS/tmp"
  [ -s "$f" ] || printf '%s-%s-%s\n' "$PERFIL" "$(date -u +%Y%m%dT%H%M%S)" "$RANDOM$RANDOM" > "$f"
  cat "$f"
}

# --- Classe de arquivo em conflito ------------------------------------------
# `gerado`: derivado de outra fonte do repo; fica a versão do remoto e se regenera.
# `lease` : quem chegou primeiro venceu; fica a versão do remoto.
# `manual`: memória curada, código, original de _raw/ — ninguém escolhe por regra.
classe_de() {
  case "$1" in
    memory/tarefas.md|memory/trabalho/reunioes/indice.md|memory/trabalho/reunioes/indice-gemini.md|_reports/*.html)
      printf gerado ;;
    state/*/lease/*.json)
      printf lease ;;
    *) printf manual ;;
  esac
}

REGERAR=()
CONFLITO_MANUAL=""

# Conduz um rebase em curso até o fim, resolvendo o que a política permite.
# 0 = terminou · 3 = parou em conflito manual (rebase continua em curso)
conduzir_rebase() {
  local voltas=0 f classe
  while rebase_em_curso; do
    voltas=$((voltas + 1))
    [ "$voltas" -gt 500 ] && { log "rebase não converge"; return 3; }
    CONFLITO_MANUAL=""
    while IFS= read -r -d '' f; do
      classe="$(classe_de "$f")"
      case "$classe" in
        gerado|lease)
          # Durante rebase, --ours é o lado que já está no remoto.
          if g cat-file -e ":2:$f" 2>/dev/null; then
            g checkout --ours -- "$f" && g add -- "$f"
          else
            g rm -q --cached -- "$f" 2>/dev/null; rm -f "$RAIZ/$f"
          fi
          [ "$classe" = gerado ] && REGERAR+=("$f")
          log "conflito em $f resolvido pela versão do remoto ($classe)"
          ;;
        *) CONFLITO_MANUAL+="$f"$'\n' ;;
      esac
    done < <(g diff --name-only --diff-filter=U -z)
    [ -n "$CONFLITO_MANUAL" ] && return 3
    # Commit que ficou vazio depois da resolução é descartado, não reaplicado.
    if g diff --cached --quiet && g diff --quiet; then
      GIT_EDITOR=true g -c core.hooksPath=/dev/null rebase --skip >/dev/null 2>&1 || true
    else
      GIT_EDITOR=true g -c core.hooksPath=/dev/null rebase --continue >/dev/null 2>&1 || true
    fi
  done
  return 0
}

# pull --rebase do ramo atual. 0 ok · 3 conflito manual em curso · 1 erro de rede
puxar() {
  local ramo="$1" i
  for i in 1 2 3 4; do
    g fetch -q "$REMOTO" "$ramo" 2>/dev/null && break
    [ "$i" = 4 ] && { log "fetch de $REMOTO/$ramo falhou 4 vezes"; return 1; }
    dormir "$i"
  done
  g rev-parse --verify -q "$REMOTO/$ramo" >/dev/null || return 0   # ramo novo no remoto
  if ! g -c core.hooksPath=/dev/null rebase -q "$REMOTO/$ramo" >/dev/null 2>&1; then
    rebase_em_curso || { log "rebase falhou sem conflito"; return 1; }
    conduzir_rebase || return 3
  fi
  return 0
}

regerar_derivados() {
  [ "${SB_SYNC_REGERAR:-1}" = 0 ] && { REGERAR=(); return 0; }
  [ "${#REGERAR[@]}" -eq 0 ] && return 0
  local f py="uv run -q --project $CODIGO python $CODIGO"
  for f in $(printf '%s\n' "${REGERAR[@]}" | sort -u); do
    case "$f" in
      memory/tarefas.md)                      (cd "$RAIZ" && $py/tarefas.py resumo) >/dev/null 2>&1 ;;
      memory/trabalho/reunioes/indice.md)     (cd "$RAIZ" && $py/notion_reunioes.py indice) >/dev/null 2>&1 ;;
      memory/trabalho/reunioes/indice-gemini.md) (cd "$RAIZ" && $py/gemini_notas.py indice) >/dev/null 2>&1 ;;
      *) false ;;
    esac || log "não regenerei $f; ficou a versão do remoto (consistente, talvez defasada)"
  done
  if ! g diff --quiet -- "${REGERAR[@]}" 2>/dev/null; then
    g add -- "${REGERAR[@]}"
    commitar "chore(sync): regenerate derived files after merge" >/dev/null
  fi
  REGERAR=()
}

commitar() { # $1 = assunto (Conventional Commits, inglês)
  g diff --cached --quiet && return 0
  local msg; msg="$(mktemp)"
  printf '%s\n\n%s\n' "$1" "$TRAILER" > "$msg"
  g -c core.hooksPath=/dev/null commit -q -F "$msg"; local rc=$?
  rm -f "$msg"; return $rc
}

# Passo de falha: o trabalho nunca se perde e nada é forçado.
escalar() { # $1 = motivo
  local ramo; ramo="$(ramo_atual)"
  rebase_em_curso && g rebase --abort >/dev/null 2>&1
  ramo="$(ramo_atual)"
  local br="conflito/$PERFIL/$(date -u +%Y%m%d-%H%M%S)"
  g branch -q "$br" HEAD
  local i ok=""
  for i in 1 2 3 4; do g push -q "$REMOTO" "$br" 2>/dev/null && { ok=1; break; }; dormir "$i"; done
  if [ -z "$ok" ]; then
    log "FALHA: $1. Nem a branch $br subiu; o trabalho está só neste container, em $br."
    return 1
  fi
  # O ramo local volta a espelhar o remoto: o trabalho vive em $br.
  [ -n "$ramo" ] && g rev-parse --verify -q "$REMOTO/$ramo" >/dev/null && g checkout -q -B "$ramo" "$REMOTO/$ramo"
  log "FALHA: $1"
  log "o trabalho foi preservado em $REMOTO/$br; o merge é dele, ou de uma sessão interativa"
  if [ "${SB_SYNC_TAREFA:-1}" != 0 ] && [ -f "$CODIGO/tarefas.py" ]; then
    (cd "$RAIZ" && uv run -q --project "$CODIGO" python "$CODIGO/tarefas.py" add \
      "Conflito de sync em $br" --area cerebro --tipo tarefa --origem "sync:$br") >/dev/null 2>&1 \
      || log "e a tarefa não pôde ser criada: registre à mão"
  fi
  printf 'CONFLITO_ESCALADO %s\n' "$br"
  return 1
}

empurrar() { # push com rebase e retry. $1 = deixar-conflito (0|1)
  local deixar="$1" ramo i out rc
  ramo="$(ramo_atual)"
  [ -n "$ramo" ] || { log "HEAD destacado: nada a empurrar"; return 1; }
  for i in $(seq 1 "$TENTATIVAS"); do
    if g rev-parse --verify -q "$REMOTO/$ramo" >/dev/null \
       && [ "$(g rev-parse HEAD)" = "$(g rev-parse "$REMOTO/$ramo")" ]; then
      return 0
    fi
    out="$(g push -q "$REMOTO" "HEAD:refs/heads/$ramo" 2>&1)" && { g fetch -q "$REMOTO" "$ramo" 2>/dev/null; return 0; }
    if printf '%s' "$out" | grep -qiE 'rejected|non-fast-forward|fetch first|stale info'; then
      puxar "$ramo"; rc=$?
      if [ "$rc" = 3 ]; then
        if [ "$deixar" = 1 ]; then
          log "conflito em arquivo curado, deixado para merge manual:"
          printf '%s' "$CONFLITO_MANUAL" | sed 's/^/  /' >&2
          return 3
        fi
        escalar "conflito em arquivo curado: $(printf '%s' "$CONFLITO_MANUAL" | tr '\n' ' ')"; return 1
      fi
      regerar_derivados
    else
      log "push falhou (tentativa $i/$TENTATIVAS): $(printf '%s' "$out" | head -1)"
    fi
    dormir "$i"
  done
  escalar "push recusado $TENTATIVAS vezes"
}

registrar_execucao() { # $1 = tarefa, $2 = resultado
  local runs="$RAIZ/state/$PERFIL/runs.ndjson" inicio=""
  local st="$DADOS/state/sync-$PERFIL.json"
  [ -f "$st" ] && inicio="$(sed -nE 's/.*"inicio":"([^"]*)".*/\1/p' "$st")"
  mkdir -p "$(dirname "$runs")"
  printf '{"tarefa":"%s","perfil":"%s","inicio":"%s","fim":"%s","resultado":"%s","sessao":"%s"}\n' \
    "$1" "$PERFIL" "${inicio:-}" "$(date -u +%FT%TZ)" "$2" "$(sessao_id)" >> "$runs"
  g add -- "state/$PERFIL/runs.ndjson"
}

# --- Comandos ---------------------------------------------------------------

cmd_start() {
  local hook="" agendado=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --hook)     hook=1 ;;
      --agendado) agendado=1 ;;
      *) log "opção desconhecida em start: $1"; return 2 ;;
    esac
    shift
  done
  g rev-parse --git-dir >/dev/null 2>&1 || { [ -n "$hook" ] && return 0; log "não é repositório git"; return 1; }
  [ -n "$agendado" ] && { ir_para_ramo_agendado || return 1; }
  local ramo; ramo="$(ramo_atual)"

  # O hook age só na cloud (CLAUDE_CODE_REMOTE=true) ou quando forçado. No Mac
  # uma sessão interativa na main pode ter edição em andamento, e o "recover"
  # abaixo a commitaria sozinho.
  if [ -n "$hook" ] && [ "${CLAUDE_CODE_REMOTE:-}" != true ] && [ "${SB_SYNC_HOOK:-}" != 1 ]; then
    return 0
  fi
  # No hook, só a main é sincronizada sozinha. Sessão interativa em branch de
  # feature é de quem a abriu, e um checkout automático destruiria o fluxo dela.
  if [ -n "$hook" ] && [ "$ramo" != "$RAMO_AGENDADO" ]; then
    return 0
  fi
  if rebase_em_curso; then
    [ -n "$hook" ] && { printf '> ⚠️ sync: há um rebase em curso; resolva antes de trabalhar.\n'; return 0; }
    log "rebase em curso"; return 1
  fi

  # Sessão anterior morreu antes do finish: o que ficou não se perde.
  if sujo; then
    adicionar_padrao
    commitar "chore(sync): recover work left uncommitted by a previous session"
    sujo && log "há mudança fora das pastas de dado (código?) que o sync não commita"
  fi

  local antes; antes="$(g rev-parse HEAD)"
  puxar "$ramo"; local rc=$?
  if [ "$rc" = 3 ]; then
    escalar "conflito ao atualizar no início da sessão: $(printf '%s' "$CONFLITO_MANUAL" | tr '\n' ' ')"
    [ -n "$hook" ] && return 0 || return 1
  fi
  if [ "$rc" != 0 ]; then
    [ -n "$hook" ] && { printf '> ⚠️ sync: não consegui atualizar com o remoto; esta sessão pode estar trabalhando sobre dado velho.\n'; return 0; }
    return 1
  fi
  regerar_derivados

  # Commit local que ainda não subiu (o recover, por exemplo) sobe agora.
  if [ "$(g rev-list --count "$REMOTO/$ramo..HEAD" 2>/dev/null || echo 0)" != 0 ]; then
    empurrar 0 || { [ -n "$hook" ] && return 0 || return 1; }
  fi

  mkdir -p "$DADOS/state"
  printf '{"perfil":"%s","ramo":"%s","inicio":"%s","sha_inicial":"%s"}\n' \
    "$PERFIL" "$ramo" "$(date -u +%FT%TZ)" "$(g rev-parse HEAD)" > "$DADOS/state/sync-$PERFIL.json"

  local novos; novos="$(g rev-list --count "$antes..HEAD" 2>/dev/null || echo 0)"
  if [ -n "$hook" ]; then
    printf -- '- Sync: `%s` atualizada em `%s` (%s commit(s) novos do remoto). Ao terminar: `.claude/scripts/sync.sh finish`\n' \
      "$ramo" "$(g rev-parse --short HEAD)" "$novos"
  else
    log "$ramo em $(g rev-parse --short HEAD), $novos commit(s) novos"
  fi
  return 0
}

cmd_finish() {
  local msg="" deixar=0 specs=() tarefa="" resultado="ok" manter_lease=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --mensagem) msg="${2:-}"; shift 2 ;;
      --tarefa) tarefa="${2:-}"; shift 2 ;;
      --resultado) resultado="${2:-ok}"; shift 2 ;;
      --deixar-conflito) deixar=1; shift ;;
      --manter-lease) manter_lease=1; shift ;;
      --) shift; specs+=("$@"); break ;;
      -*) log "opção desconhecida: $1"; return 2 ;;
      *) specs+=("$1"); shift ;;
    esac
  done
  [ -n "$(ramo_atual)" ] || { log "HEAD destacado"; return 1; }

  # Rebase deixado em aberto por um finish --deixar-conflito anterior: o agente
  # resolveu à mão; aqui só se confere que não sobrou marcador.
  if rebase_em_curso; then
    if [ -n "$(g diff --name-only --diff-filter=U)" ]; then
      log "ainda há conflito não resolvido:"; g diff --name-only --diff-filter=U | sed 's/^/  /' >&2; return 3
    fi
    if g grep -qE '^(<<<<<<<|>>>>>>>) ' -- $(g diff --cached --name-only) 2>/dev/null; then
      log "sobrou marcador de conflito no arquivo"; return 3
    fi
    conduzir_rebase || { [ "$deixar" = 1 ] && return 3; escalar "conflito persistente"; return 1; }
  fi

  restaurar_ignorados
  # O board de tarefas é o arquivo gerado memory/tarefas.md (o GitHub Projects foi
  # aposentado em 2026-11-22). Toda escrita do tarefas.py deixa uma marca; aqui ele é
  # regerado uma vez, para subir no mesmo commit do trabalho que o mudou.
  if [ -f "$DADOS/state/tarefas-board-sujo" ] && [ "${SB_SYNC_REGERAR:-1}" != 0 ]; then
    (cd "$RAIZ" && uv run -q --project "$CODIGO" python "$CODIGO/tarefas.py" resumo) >/dev/null 2>&1 \
      || log "não regenerei memory/tarefas.md; o board ficou defasado até o próximo finish"
  fi
  # Registro da execução agendada (F2): no mesmo commit do trabalho, para que
  # não exista execução registrada sem o trabalho, nem trabalho sem registro.
  # Na cloud é a única pista de que a scheduled task rodou.
  if [ -n "$tarefa" ]; then
    [[ "$tarefa" =~ ^[a-z0-9-]+$ ]] || { log "--tarefa aceita só [a-z0-9-]: $tarefa"; return 2; }
    registrar_execucao "$tarefa" "$resultado"
  fi

  # Lease desta sessão sai no mesmo commit do trabalho — salvo no commit
  # intermediário de um workflow longo (`--manter-lease`, F6): sem isso o primeiro
  # commit incremental soltaria o lease, e outra sessão entraria no meio da ingestão.
  local lf
  if [ "$manter_lease" = 0 ]; then
    for lf in "$RAIZ"/state/"$PERFIL"/lease/*.json; do
      [ -f "$lf" ] || continue
      [ "$(campo_lease "$lf" sessao)" = "$(sessao_id)" ] && rm -f "$lf"
    done
    [ -d "$RAIZ/state/$PERFIL/lease" ] && g add -A -- "state/$PERFIL/lease" 2>/dev/null
  fi

  if [ "${#specs[@]}" -gt 0 ]; then
    g add -A -- "${specs[@]}"
  else
    adicionar_padrao
  fi
  commitar "${msg:-chore(memory): sync $PERFIL session $(date -u +%F)}" || { log "commit falhou"; return 1; }

  local resto; resto="$(g status --porcelain 2>/dev/null)"
  [ -n "$resto" ] && { log "ficou fora do commit (código ou fora do pathspec):"; printf '%s\n' "$resto" | sed 's/^/  /' >&2; }

  empurrar "$deixar"
}

# --- Lease ------------------------------------------------------------------

campo_lease() { # $1 = arquivo, $2 = campo
  if command -v jq >/dev/null 2>&1; then jq -r ".$2 // \"\"" "$1" 2>/dev/null
  else sed -nE "s/.*\"$2\"[[:space:]]*:[[:space:]]*\"?([^\",}]*)\"?.*/\1/p" "$1" | head -1; fi
}

lease_ocupado_por_outro() { # $1 = arquivo
  [ -f "$1" ] || return 1
  local dono expira; dono="$(campo_lease "$1" sessao)"; expira="$(campo_lease "$1" expira)"
  [ "$dono" = "$(sessao_id)" ] && return 1
  [ -n "$expira" ] && [ "$expira" -gt "$(date +%s)" ] 2>/dev/null
}

cmd_lease() {
  local acao="${1:-}" wf="${2:-}"; shift 2 2>/dev/null || true
  [[ "$wf" =~ ^[a-z0-9-]+$ ]] || { log "uso: sync.sh lease adquirir|liberar <workflow>"; return 2; }
  local min=45
  [ "${1:-}" = "--minutos" ] && min="${2:-45}"
  local rel="state/$PERFIL/lease/$wf.json" arq="$RAIZ/state/$PERFIL/lease/$wf.json"
  local ramo; ramo="$(ramo_atual)"
  case "$acao" in
    adquirir)
      puxar "$ramo" || { escalar "conflito ao atualizar para pegar lease"; return 1; }
      if lease_ocupado_por_outro "$arq"; then
        printf 'LEASE_OCUPADO %s %s\n' "$wf" "$(campo_lease "$arq" sessao)"; return 10
      fi
      mkdir -p "$(dirname "$arq")"
      local agora; agora="$(date +%s)"
      printf '{"workflow":"%s","perfil":"%s","sessao":"%s","inicio":%s,"expira":%s,"expira_utc":"%s"}\n' \
        "$wf" "$PERFIL" "$(sessao_id)" "$agora" "$((agora + min * 60))" \
        "$(date -u -d "@$((agora + min * 60))" +%FT%TZ 2>/dev/null || date -u -r "$((agora + min * 60))" +%FT%TZ)" > "$arq"
      g add -- "$rel"
      commitar "chore(sync): take lease $wf ($PERFIL)"
      empurrar 0 || return 1
      # O push é o árbitro: se outra sessão chegou antes, o rebase deixou o arquivo dela.
      if lease_ocupado_por_outro "$arq"; then
        printf 'LEASE_OCUPADO %s %s\n' "$wf" "$(campo_lease "$arq" sessao)"; return 10
      fi
      printf 'LEASE_OK %s\n' "$wf"; return 0 ;;
    liberar)
      [ -f "$arq" ] || return 0
      lease_ocupado_por_outro "$arq" && { log "o lease $wf não é desta sessão"; return 1; }
      g rm -q -- "$rel" 2>/dev/null || rm -f "$arq"
      return 0 ;;
    *) log "uso: sync.sh lease adquirir|liberar <workflow>"; return 2 ;;
  esac
}

cmd_status() {
  local ramo; ramo="$(ramo_atual)"
  g fetch -q "$REMOTO" "$ramo" 2>/dev/null
  printf 'ramo: %s  perfil: %s\n' "${ramo:-<destacado>}" "$PERFIL"
  printf 'à frente do remoto: %s  atrás: %s\n' \
    "$(g rev-list --count "$REMOTO/$ramo..HEAD" 2>/dev/null || echo '?')" \
    "$(g rev-list --count "HEAD..$REMOTO/$ramo" 2>/dev/null || echo '?')"
  restaurar_ignorados
  g status --short
  rebase_em_curso && printf 'rebase em curso\n'
  return 0
}

case "${1:-}" in
  start)  shift; cmd_start "$@" ;;
  finish) shift; cmd_finish "$@" ;;
  lease)  shift; cmd_lease "$@" ;;
  status) shift; cmd_status "$@" ;;
  *) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
