#!/usr/bin/env bash
# Worker do flush. Roda desanexado (nohup), fora do ciclo de vida da sessão.
#
#   flush-worker.sh <trigger> <arquivo-de-extrato> <session_id>
#
# 1. Monta o prompt: .claude/prompts/flush.md + a conversa extraída.
# 2. Chama `claude -p` em raciocínio puro — sem ferramentas, sem MCP.
# 3. Se a resposta for FLUSH_OK, não escreve nada.
# 4. Senão, faz append no daily log do perfil (sob lock) e commita só esse arquivo.
set -uo pipefail

TRIGGER="${1:-desconhecido}"
EXTRACT="${2:-}"
SESSION="${3:-unknown}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$SCRIPT_DIR/lib/second-brain.sh"

SB_LOG_TAG="flush-worker"
SB_LOG_FILE="flush.log"

# O worker roda desanexado e pode ser o primeiro a tocar em .claude/data/ —
# não conte com o dispatch ter criado os diretórios.
sb_mkdirs

# Garante o marcador para qualquer processo neto.
export CLAUDE_INVOKED_BY="${CLAUDE_INVOKED_BY:-flush}"

cleanup() { [ -n "${EXTRACT:-}" ] && rm -f "$EXTRACT" 2>/dev/null; sb_unlock; }
trap cleanup EXIT

[ -f "$EXTRACT" ] || { sb_log "extrato sumiu: $EXTRACT"; exit 0; }

PROMPT_FILE="$SB_CODE/.claude/prompts/flush.md"
[ -f "$PROMPT_FILE" ] || { sb_log "prompt ausente: $PROMPT_FILE"; exit 0; }

command -v claude >/dev/null 2>&1 || { sb_log "claude não está no PATH"; exit 0; }

# Vocabulário linkável do cofre. O flush roda sem ferramenta nenhuma: sem esta
# lista ele não tem como saber que notas existem, e só lhe restariam duas
# saídas ruins — não linkar nada (e o daily log nasce fora do grafo) ou inventar
# `[[fulano]]` para quem não tem nota. Falha aberta de propósito: se o script
# não rodar, o flush continua funcionando, só que sem link.
VOCAB="$SB_TMP/flush-vocab-$(sb_epoch).txt"
if command -v uv >/dev/null 2>&1; then
  (cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python "$SB_CODE"/.claude/scripts/graph.py \
      vocabulario --compacto) > "$VOCAB" 2>>"$SB_LOGS/flush.log" || : > "$VOCAB"
else
  : > "$VOCAB"
fi

FULL="$SB_TMP/flush-prompt-${SESSION}-$(sb_epoch).md"
{
  cat "$PROMPT_FILE"
  if [ -s "$VOCAB" ]; then
    printf '\n\n<notas-existentes>\n'
    cat "$VOCAB"
    printf '</notas-existentes>\n'
  fi
  printf '\n\n<conversa>\n'
  cat "$EXTRACT"
  printf '\n</conversa>\n'
} > "$FULL"
rm -f "$VOCAB" 2>/dev/null

# --strict-mcp-config com config vazia evita carregar os conectores da conta:
# o flush não precisa de nenhum deles, e carregá-los custa tempo e contexto.
OUT="$(cd "$SB_ROOT" && claude -p \
        --allowed-tools "" \
        --strict-mcp-config \
        --mcp-config '{"mcpServers":{}}' \
        < "$FULL" 2>>"$SB_LOGS/flush.log")"
RC=$?
rm -f "$FULL" 2>/dev/null

if [ $RC -ne 0 ]; then
  sb_log "claude -p falhou (rc=$RC): trigger=$TRIGGER session=$SESSION"
  exit 0
fi

# Normaliza para comparar: sem espaços nas pontas.
CLEAN="$(printf '%s' "$OUT" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"

if [ -z "$CLEAN" ] || [ "$CLEAN" = "FLUSH_OK" ]; then
  sb_log "nada a registrar (FLUSH_OK): trigger=$TRIGGER session=$SESSION"
  exit 0
fi

DAILY="$(sb_daily_file)"
mkdir -p "$(dirname "$DAILY")" 2>/dev/null

if ! sb_lock "daily-$(sb_today)" 60; then
  sb_log "não consegui o lock do daily log; abortando para não corromper"
  exit 0
fi

# daily/ é append-only.
{
  [ -s "$DAILY" ] || printf '# %s\n' "$(sb_today)"
  printf '\n## Flush — %s (%s)\n\n' "$(sb_now_dual)" "$TRIGGER"
  printf '%s\n' "$CLEAN"
} >> "$DAILY"

sb_log "daily log atualizado: ${DAILY#"$SB_ROOT"/} (trigger=$TRIGGER)"

# --- Commit -----------------------------------------------------------------
# Registro que fica só no working tree se perde no próximo checkout. Commita
# apenas o daily log, por pathspec: não toca o index nem o resto do working tree.
# Desligue com SECOND_BRAIN_FLUSH_COMMIT=0.
if [ "${SECOND_BRAIN_FLUSH_COMMIT:-1}" = "1" ]; then
  GITDIR="$(git -C "$SB_ROOT" rev-parse --git-dir 2>/dev/null || true)"
  if [ -n "$GITDIR" ]; then
    case "$GITDIR" in /*) ;; *) GITDIR="$SB_ROOT/$GITDIR" ;; esac
    # Não commite no meio de merge, rebase, cherry-pick ou HEAD destacado —
    # o usuário está no controle do repositório nesses estados.
    if [ -e "$GITDIR/MERGE_HEAD" ] || [ -e "$GITDIR/CHERRY_PICK_HEAD" ] ||
       [ -d "$GITDIR/rebase-merge" ] || [ -d "$GITDIR/rebase-apply" ]; then
      sb_log "commit pulado: repositório em operação em andamento"
    elif ! git -C "$SB_ROOT" symbolic-ref -q HEAD >/dev/null 2>&1; then
      sb_log "commit pulado: HEAD destacado"
    else
      MSGFILE="$SB_TMP/flush-commit-$(sb_epoch).txt"
      cat > "$MSGFILE" <<'COMMITMSG'
chore(memory): append session flush to daily log

Co-Authored-By: Claude <noreply@anthropic.com>
AI-Assisted: yes
AI-Tool: claude-code
COMMITMSG
      # O daily log do primeiro flush do dia é um arquivo novo, e
      # `commit -- <path>` falha em untracked com "did not match any
      # file(s) known to git" — o registro ficava só no working tree.
      # O intent-to-add torna o path conhecido sem stagear conteúdo, então
      # o index e o working tree do resto continuam intocados.
      git -C "$SB_ROOT" add -N -- "$DAILY" 2>>"$SB_LOGS/flush.log" || true
      if git -C "$SB_ROOT" commit -q -F "$MSGFILE" -- "$DAILY" 2>>"$SB_LOGS/flush.log"; then
        sb_log "commit feito"
      else
        sb_log "commit falhou (o registro segue no working tree)"
      fi
      rm -f "$MSGFILE" 2>/dev/null
    fi
  fi
fi

exit 0
