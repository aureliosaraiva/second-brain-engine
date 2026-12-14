#!/usr/bin/env bash
# Helpers dos hooks de segurança (Fase 7 do PRD).
# Este arquivo é `source`ado, nunca executado direto. Depende de lib/second-brain.sh.
#
# O que ele centraliza:
#   - decisão de PreToolUse em JSON (allow / ask / deny)
#   - leitura de campo do payload, com degradação quando não há jq
#   - normalização de comando de shell antes do casamento de padrão
#   - resolução de caminho para absoluto, sem exigir que o arquivo exista
#
# Regra de falha: hook de segurança falha FECHADO. Se não dá para inspecionar o
# payload com precisão, nega — o contrário abre exatamente o buraco que o hook
# existe para tapar.

# --- Decisão ----------------------------------------------------------------
# Escapa uma string para caber dentro de um literal JSON.
guard_json_escape() { # $1 = texto
  if command -v jq >/dev/null 2>&1; then
    printf '%s' "$1" | jq -Rs .
  else
    printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/$/\\n/' \
      | tr -d '\n' | sed -e 's/\\n$//' -e 's/^/"/' -e 's/$/"/'
  fi
}

guard_decide() { # $1 = allow|ask|deny, $2 = razão mostrada ao Aurelio, $3 = linha de log
  local decisao="$1" razao="$2" motivo="${3:-}"
  [ -n "$motivo" ] && sb_log "$decisao: $motivo"
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"%s","permissionDecisionReason":%s}}\n' \
    "$decisao" "$(guard_json_escape "$razao")"
  exit 0
}

guard_deny()  { guard_decide deny "$1" "${2:-}"; }
guard_ask()   { guard_decide ask  "$1" "${2:-}"; }
# Silêncio é permissão: sem saída, a decisão volta para o fluxo normal de
# permissões do Claude Code, que é o que se quer no caso comum.
guard_allow() { exit 0; }

# --- Payload ----------------------------------------------------------------
# $1 = filtro jq. Sem jq, devolve string vazia; cada hook decide o que fazer
# com isso (todos falham fechado, mas com heurística própria).
guard_field() {
  [ -n "${GUARD_HAS_JQ:-}" ] || return 0
  printf '%s' "$GUARD_STDIN" | jq -r "$1 // \"\"" 2>/dev/null || printf ''
}

# O comando de shell da chamada. Mesma razão do `tool_name`: é o dado de que a
# decisão depende, e o fallback sem jq precisa ser bash puro. Cair para o
# payload inteiro seria pior que inútil — em `{"command":"sudo id"}` o `sudo`
# fica precedido de `:` e nenhum padrão ancorado em início de comando casa, ou
# seja, o hook liberaria justamente o que deve negar.
guard_cmd() {
  local c
  c="$(guard_field '.tool_input.command')"
  if [ -z "$c" ] && [[ "$GUARD_STDIN" =~ \"command\"[[:space:]]*:[[:space:]]*\"(([^\"\\]|\\.)*)\" ]]; then
    c="${BASH_REMATCH[1]}"
  fi
  printf '%s' "$c"
}

# Todos os caminhos que a chamada toca, um por linha. Cobre as chaves usadas
# pelas ferramentas de arquivo (Read, Edit, Write, MultiEdit, Notebook, Glob,
# Grep) sem precisar saber qual delas está em jogo.
guard_paths() {
  [ -n "${GUARD_HAS_JQ:-}" ] || return 0
  printf '%s' "$GUARD_STDIN" | jq -r '
    [ .tool_input.file_path?, .tool_input.notebook_path?, .tool_input.path?,
      (.tool_input.edits[]?.file_path?), (.tool_input.paths[]?) ]
    | map(select(type == "string" and . != "")) | .[]' 2>/dev/null || printf ''
}

# --- Normalização de comando ------------------------------------------------
# Sem isto, `$(rm -rf ~)`, `/bin/rm -rf ~`, `"rm" -rf ~` e `r\m -rf ~` passam
# por qualquer lista de padrões. O PRD chama estes de bypass triviais, e são.
guard_normalize() { # $1 = comando cru
  local c="$1" anterior=""
  # 1. Achata subshell e crase, recursivamente — aninhamento também some.
  while [ "$c" != "$anterior" ]; do
    anterior="$c"
    c="${c//\$(/ }"
    c="${c//\`/ }"
    c="${c//\$\{/ }"
  done
  c="${c//)/ }"
  c="${c//\}/ }"
  # 2. Aspas e escapes: `"rm"` e `r\m` viram `rm`.
  c="${c//\"/}"
  c="${c//\'/}"
  c="${c//\\/}"
  # 3. Prefixo de diretório de binário: `/bin/rm` vira `rm`. Restrito aos
  #    diretórios de binário conhecidos para não mutilar argumento que por
  #    acaso é um caminho absoluto.
  c="$(printf '%s' "$c" | sed -E 's#(^|[[:space:];&|])(/usr/local/bin/|/usr/bin/|/bin/|/usr/sbin/|/sbin/|/opt/homebrew/bin/|/opt/local/bin/)#\1#g')"
  # 4. Espaço colapsado — separador vira previsível para os padrões.
  c="$(printf '%s' "$c" | tr '\n\t' '  ' | sed -E 's/[[:space:]]+/ /g; s/^ //; s/ $//')"
  printf '%s' "$c"
}

# --- Caminho ----------------------------------------------------------------
# Absolutiza sem exigir existência (`realpath -m` e `readlink -f` não são
# portáveis o bastante entre macOS e Linux).
guard_abs_path() { # $1 = caminho
  local p="$1" dir base
  [ -n "$p" ] || return 1
  case "$p" in
    '~'|'~/'*) p="$HOME${p#\~}" ;;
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

# --- Bootstrap comum --------------------------------------------------------
# Todo hook de segurança chama isto logo após dar source nas libs.
guard_init() { # $1 = tag de log
  SB_LOG_TAG="$1"
  SB_LOG_FILE="security.log"
  GUARD_STDIN="${GUARD_STDIN:-}"
  if command -v jq >/dev/null 2>&1; then GUARD_HAS_JQ=1; else GUARD_HAS_JQ=""; fi
  GUARD_TOOL="$(guard_field '.tool_name')"
  # Sem jq, `tool_name` ainda é recuperável: é campo de topo e valor simples.
  # Vale a pena porque os hooks decidem por nome de ferramenta antes de olhar
  # qualquer outra coisa, e negar tudo por falta de jq inutilizaria a sessão.
  #
  # Casamento em bash puro, de propósito: este é o único dado de que a decisão
  # de negar depende antes de qualquer outra coisa, e ele não pode ficar refém
  # de `sed`/`grep` estarem no PATH. Medido: com o PATH esvaziado, a versão que
  # chamava `sed` deixava GUARD_TOOL vazio e o hook de MCP liberava
  # `send_message` — falha ABERTA, o modo de falha que este hook existe para
  # impedir.
  if [ -z "$GUARD_TOOL" ] && [[ "$GUARD_STDIN" =~ \"tool_name\"[[:space:]]*:[[:space:]]*\"([^\"]*)\" ]]; then
    GUARD_TOOL="${BASH_REMATCH[1]}"
  fi
}
