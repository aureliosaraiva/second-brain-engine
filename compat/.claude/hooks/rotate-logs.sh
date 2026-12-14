#!/usr/bin/env bash
# Truncagem dos logs do segundo cérebro (Fase 9 do PRD).
#
#   rotate-logs.sh           # rotaciona o que passou do teto
#   rotate-logs.sh --status  # só mostra tamanhos, não mexe em nada
#
# Chamado pelo LaunchAgent semanal (deploy/launchd/…logrotate.plist) ou à mão.
# Roda sem `claude`, sem rede e sem credencial.
#
# Política: um log que passa do teto vira `<nome>.1` (a geração anterior de `.1`
# é descartada) e o arquivo corrente recomeça vazio. Duas gerações, teto de
# 2× por log.
#
# Por que renomear e não truncar no lugar: os hooks abrem o arquivo em append a
# cada linha (`>> ` dentro de sb_log), então o rename não deixa nenhum writer
# escrevendo num fd inválido. `truncate -s 0` preservaria o inode, mas um writer
# que já tivesse posicionado o offset continuaria escrevendo lá adiante e o
# arquivo voltaria a ocupar o tamanho antigo com um buraco de zeros no começo.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/second-brain.sh
. "$SCRIPT_DIR/lib/second-brain.sh"

SB_LOG_TAG="rotate-logs"
SB_LOG_FILE="rotate.log"
sb_mkdirs

# 10 MB por arquivo (item 3 do checklist da Fase 9).
MAX_BYTES="${SECOND_BRAIN_LOG_MAX_BYTES:-10485760}"
# Stamp de flush e sobra de worker em .claude/data/tmp/ não são logs, mas
# acumulam pelo mesmo motivo e ninguém mais os recolhe.
TMP_MAX_DAYS="${SECOND_BRAIN_TMP_MAX_DAYS:-7}"

STATUS_ONLY=0
[ "${1:-}" = "--status" ] && STATUS_ONLY=1

tamanho() { stat -f %z "$1" 2>/dev/null || stat -c %s "$1" 2>/dev/null || echo 0; }

humano() {
  local b="$1"
  if   [ "$b" -ge 1048576 ]; then printf '%d.%d MB' $((b / 1048576)) $(((b % 1048576) * 10 / 1048576))
  elif [ "$b" -ge 1024 ];    then printf '%d KB' $((b / 1024))
  else printf '%d B' "$b"
  fi
}

[ -d "$SB_LOGS" ] || { echo "sem diretório de logs: $SB_LOGS"; exit 0; }

rotacionados=0
total=0

for f in "$SB_LOGS"/*.log; do
  [ -f "$f" ] || continue
  size="$(tamanho "$f")"
  total=$((total + size))
  nome="$(basename "$f")"

  if [ "$size" -le "$MAX_BYTES" ]; then
    printf '  %-28s %10s\n' "$nome" "$(humano "$size")"
    continue
  fi

  if [ "$STATUS_ONLY" -eq 1 ]; then
    printf '  %-28s %10s  ← acima do teto\n' "$nome" "$(humano "$size")"
    continue
  fi

  mv -f "$f" "$f.1" 2>/dev/null && : > "$f"
  rotacionados=$((rotacionados + 1))
  printf '  %-28s %10s  → rotacionado para %s.1\n' "$nome" "$(humano "$size")" "$nome"
  sb_log "rotacionado $nome ($(humano "$size"), teto $(humano "$MAX_BYTES"))"
done

printf '\nTotal em %s: %s (teto por arquivo: %s)\n' "$SB_LOGS" "$(humano "$total")" "$(humano "$MAX_BYTES")"

if [ "$STATUS_ONLY" -eq 1 ]; then
  exit 0
fi

# Sobra de tmp/ — stamp de dedup de flush, sobretudo. São arquivos de 10 bytes
# que só existem para a janela de uma sessão; depois de uma semana não têm
# nenhum leitor possível.
if [ -d "$SB_TMP" ]; then
  antigos="$(find "$SB_TMP" -type f -mtime "+$TMP_MAX_DAYS" 2>/dev/null | wc -l | tr -d ' ')"
  if [ "${antigos:-0}" -gt 0 ]; then
    find "$SB_TMP" -type f -mtime "+$TMP_MAX_DAYS" -exec rm -f {} + 2>/dev/null
    printf 'tmp/: %s arquivo(s) com mais de %s dias removido(s)\n' "$antigos" "$TMP_MAX_DAYS"
    sb_log "tmp/: $antigos arquivo(s) removido(s) (> $TMP_MAX_DAYS dias)"
  fi
fi

# Lock órfão de processo que morreu sem passar pelo trap. sb_lock já detecta e
# limpa pelo pid na próxima tentativa; isto só evita o diretório ficar sujo.
if [ -d "$SB_LOCKS" ]; then
  find "$SB_LOCKS" -type d -name '*.lock' -mtime +1 2>/dev/null | while read -r lock; do
    owner="$(cat "$lock/pid" 2>/dev/null || true)"
    if [ -z "$owner" ] || ! kill -0 "$owner" 2>/dev/null; then
      rm -rf "$lock" 2>/dev/null && sb_log "lock órfão removido: $(basename "$lock")"
    fi
  done
fi

printf '%s rotacionado(s)\n' "$rotacionados"
exit 0
