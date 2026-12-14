#!/usr/bin/env bash
# PreToolUse — nega escrita automática em memory/SOUL.md (Fase 6 do PRD).
#
# Por que existe: a reflexão diária lê o cofre e decide o que promover. Sem este
# bloqueio, ela também passa a poder reescrever a identidade do agente — devagar,
# uma linha por dia, ao longo de meses, e o Aurelio nunca vê acontecer. Mudança
# de identidade tem de passar por ele; a sugestão vai para o daily log.
#
# Contrato: recebe {session_id, cwd, hook_event_name, tool_name, tool_input} em
# stdin. Exit 0 sempre; a decisão sai no JSON de stdout.
# Matcher: Edit|Write|MultiEdit|NotebookEdit|Bash.
#
# Teste manual:
#   echo '{"tool_name":"Write","tool_input":{"file_path":"memory/SOUL.md"}}' \
#     | .claude/hooks/protect-soul.sh
#   echo '{"tool_name":"Bash","tool_input":{"command":"cat memory/SOUL.md"}}' \
#     | .claude/hooks/protect-soul.sh   # permitido: leitura
set -uo pipefail

STDIN_JSON="$(cat 2>/dev/null || true)"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/second-brain.sh
. "$SCRIPT_DIR/lib/second-brain.sh"

SB_LOG_TAG="protect-soul"
SB_LOG_FILE="security.log"

RAZAO='memory/SOUL.md é protegido contra escrita automática. Se a mudança de identidade, tom ou regra do agente se justifica, escreva a sugestão no daily log de hoje sob "## Sugestão para o SOUL.md" — o Aurelio aprova e edita à mão.'

deny() {
  sb_log "negado: $1"
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":%s}}\n' \
    "$(printf '%s' "$RAZAO" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/^/"/' -e 's/$/"/')"
  exit 0
}

allow() { exit 0; }

# Sem jq não dá para ler o tool_input com precisão. Falhar aberto aqui é abrir
# justamente o buraco que o hook fecha — então cai para uma checagem crua no
# payload inteiro, que erra para o lado de negar.
if ! command -v jq >/dev/null 2>&1; then
  case "$STDIN_JSON" in
    *SOUL.md*) deny "sem jq; SOUL.md aparece no payload" ;;
    *) allow ;;
  esac
fi

TOOL="$(printf '%s' "$STDIN_JSON" | jq -r '.tool_name // ""' 2>/dev/null || echo '')"

# Resolve um caminho (possivelmente relativo) para absoluto, sem exigir que o
# arquivo exista — `realpath`/`readlink -f` não são portáveis o bastante.
abs_path() { # $1 = caminho
  local p="$1" dir base
  [ -n "$p" ] || return 1
  case "$p" in
    /*) ;;
    *) p="$SB_ROOT/$p" ;;
  esac
  dir="$(dirname "$p")"
  base="$(basename "$p")"
  if [ -d "$dir" ]; then
    printf '%s/%s' "$(cd "$dir" && pwd -P)" "$base"
  else
    printf '%s' "$p"
  fi
}

SOUL_ABS="$(abs_path "$SB_MEMORY/SOUL.md")"

case "$TOOL" in
  Edit|Write|MultiEdit|NotebookEdit)
    FP="$(printf '%s' "$STDIN_JSON" | jq -r '.tool_input.file_path // .tool_input.notebook_path // ""' 2>/dev/null || echo '')"
    [ -n "$FP" ] || allow
    [ "$(abs_path "$FP")" = "$SOUL_ABS" ] && deny "$TOOL em $FP"
    allow
    ;;
  Bash)
    CMD="$(printf '%s' "$STDIN_JSON" | jq -r '.tool_input.command // ""' 2>/dev/null || echo '')"
    [ -n "$CMD" ] || allow
    # Ler SOUL.md é livre e acontece a todo SessionStart. O que se nega é
    # mutação: redirecionamento para ele, tee, edição in-place, mover, apagar.
    printf '%s' "$CMD" | grep -Eq \
      '(>>?[[:space:]]*["'"'"']?[^|;&<>]*SOUL\.md)|(\b(tee|truncate)\b[^|;&]*SOUL\.md)|(\bsed\b[^|;&]*-i[^|;&]*SOUL\.md)|(\b(mv|cp|rm|ln|install)\b[^|;&]*SOUL\.md)' \
      && deny "Bash mutando SOUL.md: $CMD"
    allow
    ;;
  *)
    allow
    ;;
esac
