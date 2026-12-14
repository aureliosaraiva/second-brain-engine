#!/usr/bin/env bash
# Notificação nativa do macOS para o heartbeat (Fase 6 do PRD).
#
#   notify.sh "<título>" "<mensagem>"
#
# O PRD previa `osascript -e 'display notification …'` direto, sem script. Vira
# script por um motivo só: liberar `Bash(osascript -e *)` no settings.json seria
# abrir um canal de execução arbitrária de AppleScript, e na arquitetura MCP-first
# o controle de segurança é exatamente a camada de ação (D6). Com o wrapper, a
# regra liberada é `Bash(.claude/hooks/notify.sh:*)` e o texto entra como
# argumento, nunca como código.
set -uo pipefail

TITULO="${1:-Segundo cérebro}"
MENSAGEM="${2:-}"

[ -n "$MENSAGEM" ] || { echo "uso: notify.sh \"<título>\" \"<mensagem>\"" >&2; exit 2; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/second-brain.sh
. "$SCRIPT_DIR/lib/second-brain.sh"

SB_LOG_TAG="notify"
SB_LOG_FILE="heartbeat.log"

# Aspas e barras invertidas quebram o literal de string do AppleScript.
escapar_applescript() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'; }

# Notificação do macOS trunca sem avisar. Cortar aqui é honesto: o que não coube
# devia estar no daily log, não no balão.
TITULO="$(printf '%s' "$TITULO" | tr '\n' ' ' | cut -c1-60)"
MENSAGEM="$(printf '%s' "$MENSAGEM" | tr '\n' ' ' | cut -c1-200)"

if ! command -v osascript >/dev/null 2>&1; then
  sb_log "osascript indisponível; notificação só no log: [$TITULO] $MENSAGEM"
  exit 0
fi

osascript -e "display notification \"$(escapar_applescript "$MENSAGEM")\" with title \"$(escapar_applescript "$TITULO")\"" 2>/dev/null \
  || sb_log "osascript falhou: [$TITULO] $MENSAGEM"

sb_log "notificado: [$TITULO] $MENSAGEM"
exit 0
