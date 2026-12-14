#!/usr/bin/env bash
# Executa um ciclo de heartbeat sem sessão interativa (Fase 6 do PRD).
#
#   heartbeat-run.sh            # um ciclo
#
# É o segundo dos dois caminhos do D2: `/loop` numa sessão viva é o primário,
# este é a cobertura para quando não há terminal aberto. **O prompt é o mesmo
# arquivo nos dois casos** — é isso que torna a troca barata. Não duplique
# regra aqui: janela ativa, roteamento e fluxo vivem em prompts/heartbeat.md.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/second-brain.sh
. "$SCRIPT_DIR/lib/second-brain.sh"

SB_LOG_TAG="heartbeat-run"
SB_LOG_FILE="heartbeat.log"
sb_mkdirs

# Contrato anti-recursão: esta é uma sessão Claude e vai disparar SessionEnd ao
# terminar. Sem o marcador, o flush entra e resume o próprio heartbeat.
export CLAUDE_INVOKED_BY=heartbeat

PROMPT="$SB_CODE/.claude/prompts/heartbeat.md"
[ -f "$PROMPT" ] || { sb_log "prompt ausente: $PROMPT"; exit 1; }
command -v claude >/dev/null 2>&1 || { sb_log "claude não está no PATH"; exit 1; }

# Ciclo que demora mais que o intervalo não pode empilhar em cima do seguinte:
# dois ciclos concorrentes leem o mesmo state e um sobrescreve o outro.
if ! sb_lock "heartbeat-$SB_PROFILE" 5; then
  sb_log "ciclo anterior ainda rodando (perfil=$SB_PROFILE); pulando este"
  exit 0
fi
trap sb_unlock EXIT

sb_log "ciclo iniciado (perfil=$SB_PROFILE, $(sb_now_dual))"

# Ao contrário do flush, aqui os conectores MCP são o ponto — não desabilite.
OUT="$(cd "$SB_ROOT" && claude -p < "$PROMPT" 2>>"$SB_LOGS/heartbeat.log")"
RC=$?

CLEAN="$(printf '%s' "$OUT" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"

if [ $RC -ne 0 ]; then
  sb_log "claude -p falhou (rc=$RC)"
elif [ "$CLEAN" = "HEARTBEAT_OK" ] || [ -z "$CLEAN" ]; then
  sb_log "ciclo sem novidade (HEARTBEAT_OK)"
else
  sb_log "ciclo com delta: $(printf '%s' "$CLEAN" | head -c 300)"
fi

exit 0
