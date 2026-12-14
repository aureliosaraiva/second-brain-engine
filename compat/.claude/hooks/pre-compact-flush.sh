#!/usr/bin/env bash
# PreCompact — antes de compactar o contexto, salva o que vale a pena no daily log.
# Recebe {session_id, cwd, transcript_path, compact_trigger} em stdin. Matcher: manual|auto.
#
# A primeira linha é a prevenção de recursão: o flush é ele próprio uma sessão
# do Claude, e sem isso um flush longo que compactasse dispararia outro flush.
[ -n "${CLAUDE_INVOKED_BY:-}" ] && exit 0
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$SCRIPT_DIR/lib/second-brain.sh"
. "$SCRIPT_DIR/lib/flush.sh"

SB_LOG_TAG="pre-compact-flush"
SB_LOG_FILE="flush.log"

sb_flush_dispatch precompact
exit 0
