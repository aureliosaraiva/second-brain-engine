#!/usr/bin/env bash
# SessionEnd — no fim da sessão, salva o que vale a pena no daily log.
# Recebe {session_id, cwd, transcript_path, session_end_reason} em stdin.
# Matcher: clear|resume|logout|prompt_input_exit|other.
#
# A primeira linha é a prevenção de recursão: o worker do flush é uma sessão do
# Claude e dispara SessionEnd ao terminar. Sem isto, loop infinito.
[ -n "${CLAUDE_INVOKED_BY:-}" ] && exit 0
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$SCRIPT_DIR/lib/second-brain.sh"
. "$SCRIPT_DIR/lib/flush.sh"

SB_LOG_TAG="session-end-flush"
SB_LOG_FILE="flush.log"

sb_flush_dispatch sessionend
exit 0
