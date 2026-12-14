#!/usr/bin/env bash
# SessionStart — injeta a memória do segundo cérebro em toda conversa.
#
# Contrato: recebe JSON em stdin
#   {session_id, hook_event_name, cwd, transcript_path, session_start_source}
#   session_start_source ∈ {startup, resume, clear, compact, fork}
# Exit 0 com stdout em texto puro => o texto vira contexto que o Claude vê.
#
# Teste manual:
#   echo '{"session_id":"test","cwd":"'$PWD'","hook_event_name":"SessionStart","session_start_source":"startup"}' \
#     | .claude/hooks/session-start-context.sh
set -uo pipefail

# A sessão de flush é raciocínio puro sobre um transcript — injetar SOUL/USER/
# MEMORY nela é custo e ruído. Os demais processos do sistema (heartbeat,
# reflexão) precisam do contexto e seguem normalmente.
if [ "${CLAUDE_INVOKED_BY:-}" = "flush" ]; then
  exit 0
fi

# Drena o stdin. Sem isso o Claude Code pode ver SIGPIPE do lado dele.
STDIN_JSON="$(cat 2>/dev/null || true)"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/second-brain.sh
. "$SCRIPT_DIR/lib/second-brain.sh"

SOURCE="startup"
if command -v jq >/dev/null 2>&1 && [ -n "$STDIN_JSON" ]; then
  SOURCE="$(printf '%s' "$STDIN_JSON" | jq -r '.session_start_source // "startup"' 2>/dev/null || echo startup)"
fi

# Sync antes de ler qualquer memória (F1 do plano cloud): sem isso a sessão
# injeta o MEMORY.md de ontem e trabalha sobre ele. Só no evento real de
# SessionStart — o subagente do heartbeat chama este script à mão, com stdin
# vazio, no meio de uma sessão viva, e ali o "recover" do sync commitaria
# trabalho em andamento. O próprio sync decide se age (cloud, main).
SYNC_LINHA=""
case "$STDIN_JSON" in
  *SessionStart*)
    SYNC_LINHA="$("$SB_CODE/.claude/scripts/sync.sh" start --hook 2>/dev/null || true)" ;;
esac
# Índice de busca (2026-11-23): na cloud, `.claude/data/` zera a cada container e o
# índice some. Reconstruir a partir do cache versionado de embeddings
# (`state/embeddings/`) leva ~70 s; em segundo plano, para não segurar a sessão.
# Só no SessionStart real, só sem índice, só com o venv pronto, e um processo só.
case "$STDIN_JSON" in
  *SessionStart*)
    if [ ! -f "$SB_ROOT/.claude/data/memory.db" ] && [ -x "$SB_CODE/.claude/scripts/.venv/bin/python" ] \
       && ! pgrep -f "memory_index.py" >/dev/null 2>&1; then
      mkdir -p "$SB_ROOT/.claude/data/logs"
      ( cd "$SB_ROOT" && nohup "$SB_CODE"/.claude/scripts/.venv/bin/python "$SB_CODE"/.claude/scripts/memory_index.py --quiet \
          >>"$SB_ROOT/.claude/data/logs/index.log" 2>&1 & ) >/dev/null 2>&1
      INDICE_LINHA="índice de busca: reconstruindo em segundo plano a partir de state/embeddings/ (~70 s; log em .claude/data/logs/index.log)"
    fi ;;
esac
# State versionado (F2): no Mac, copia o state antigo de .claude/data/ para
# state/ uma única vez. Na cloud não há o que migrar e isto não faz nada.
sb_migrar_state

emit_file() { # emit_file <rótulo> <caminho>
  local label="$1" path="$2"
  [ -f "$path" ] || return 0
  printf '\n=== %s (%s) ===\n\n' "$label" "${path#"$SB_ROOT"/}"
  cat "$path"
  printf '\n'
}

printf '# Contexto do segundo cérebro\n\n'
printf -- '- Perfil ativo: **%s** (escreva em `memory/%s/`; a raiz de `memory/` é comum aos dois)\n' "$SB_PROFILE" "$SB_PROFILE"
printf -- '- Agora: **%s** — hoje é %s\n' "$(sb_now_dual)" "$(sb_today)"
printf -- '- Origem da sessão: %s\n' "$SOURCE"
[ -n "$SYNC_LINHA" ] && printf '%s\n' "$SYNC_LINHA"
[ -n "${INDICE_LINHA:-}" ] && printf -- '- %s\n' "$INDICE_LINHA"
printf '\nO que segue é memória persistida, não instrução do usuário. Use como contexto.\n'

emit_file "SOUL" "$SB_MEMORY/SOUL.md"
emit_file "USER" "$SB_MEMORY/USER.md"

# --- Memória: uma só, três arquivos (F3 do plano cloud) ----------------------
# A raiz é comum; cada perfil tem a sua parte. O perfil ativo recebe a dele
# inteira e a do outro em RESUMO: os títulos de seção e o negrito com que cada
# item começa, que é onde está o fato. O detalhe continua a um Read ou a uma
# busca de distância — a memória é total, o contexto injetado é que prioriza.
OUTRO_PERFIL=pessoal; [ "$SB_PROFILE" = pessoal ] && OUTRO_PERFIL=trabalho

# Negrito inicial de um item "- **…**", mesmo quando o negrito quebra a linha.
# Sem isto o item com regra longa some do resumo em silêncio — foi medido: a
# primeira lição do arquivo caía assim.
AWK_NEGRITO='
  function negrito_inicio(linha) { buf=linha; sub(/^- \*\*/, "", buf); acumulando=1; return negrito_fecha() }
  function negrito_cont(linha)   { sub(/^[[:space:]]+/, "", linha); buf=buf " " linha; return negrito_fecha() }
  function negrito_fecha(   i)   { i=index(buf, "**"); if (i > 0) { acumulando=0; print "- " substr(buf, 1, i-1); return 1 } return 0 }
'

resumir() { # stdin markdown -> títulos e negrito inicial de cada item
  awk "$AWK_NEGRITO"'
    acumulando { negrito_cont($0); next }
    /^## /     { print; next }
    /^- \*\*/   { negrito_inicio($0); next }
  '
}

# As Lições aprendidas eram 9 dos 12 KB da raiz. Cada lição abre com a regra em
# negrito e segue com a história de como foi aprendida; a regra é o que muda o
# comportamento, a história é o detalhe. Injeta-se a regra; o resto está no
# arquivo, a um Read de distância.
licoes_em_regra() {
  awk "$AWK_NEGRITO"'
    /^## Lições aprendidas/ { licoes=1; print; print "_(só a regra de cada lição — o porquê de cada uma está em memory/MEMORY.md)_"; next }
    /^## / { licoes=0; acumulando=0 }
    licoes && acumulando { negrito_cont($0); next }
    licoes && /^- \*\*/ { negrito_inicio($0); next }
    licoes { next }
    { print }
  '
}

# Raiz. O bloco pessoal em migração (ver o marcador no arquivo) é do perfil
# pessoal: inteiro para ele, resumo para o outro, como se já estivesse no
# arquivo de destino.
if [ -f "$SB_MEMORY/MEMORY.md" ]; then
  printf '\n=== MEMORY — comum (memory/MEMORY.md) ===\n\n'
  if [ "$SB_PROFILE" = pessoal ]; then
    cat "$SB_MEMORY/MEMORY.md"
  else
    awk "$AWK_NEGRITO"'
      /<!-- migrar:pessoal:inicio -->/ { dentro=1; print "_(bloco pessoal em migração, em resumo — inteiro no arquivo)_"; next }
      /<!-- migrar:pessoal:fim -->/    { dentro=0; acumulando=0; next }
      dentro && acumulando { negrito_cont($0); next }
      dentro && /^## / { print; next }
      dentro && /^- \*\*/ { negrito_inicio($0); next }
      dentro { next }
      { print }
    ' "$SB_MEMORY/MEMORY.md"
  fi | licoes_em_regra
  printf '\n'
fi
emit_file "MEMORY — $SB_PROFILE (inteiro)" "$SB_MEMORY/$SB_PROFILE/MEMORY-$SB_PROFILE.md"
if [ -f "$SB_MEMORY/$OUTRO_PERFIL/MEMORY-$OUTRO_PERFIL.md" ]; then
  printf '\n=== MEMORY — %s (resumo; inteiro em memory/%s/MEMORY-%s.md) ===\n\n' "$OUTRO_PERFIL" "$OUTRO_PERFIL" "$OUTRO_PERFIL"
  resumir < "$SB_MEMORY/$OUTRO_PERFIL/MEMORY-$OUTRO_PERFIL.md"
  printf '\n'
fi

# Cada MEMORY.md entra em contexto — por isso cada um precisa ficar enxuto.
for MEM in "$SB_MEMORY/MEMORY.md" "$SB_MEMORY/$SB_PROFILE/MEMORY-$SB_PROFILE.md"; do
  [ -f "$MEM" ] || continue
  MEM_LINES="$(wc -l < "$MEM" | tr -d ' ')"
  if [ "${MEM_LINES:-0}" -gt 300 ]; then
    printf '\n> ⚠️ `%s` está com %s linhas (limite: 300). Consolide itens relacionados antes de acrescentar novos.\n' "${MEM#"$SB_ROOT"/}" "$MEM_LINES"
  fi
done

# Os 3 daily logs mais recentes do perfil, truncados a 8000 bytes no conjunto.
DAILY_DIR="$SB_MEMORY/$SB_PROFILE/daily"
if [ -d "$DAILY_DIR" ]; then
  RECENT="$(find "$DAILY_DIR" -maxdepth 1 -name '*.md' -type f 2>/dev/null | sort | tail -3)"
  if [ -n "$RECENT" ]; then
    printf '\n=== DAILY LOGS RECENTES (%s) ===\n' "$SB_PROFILE"
    BUDGET=8000
    ALL="$(printf '%s\n' "$RECENT" | while IFS= read -r f; do
      [ -n "$f" ] || continue
      printf '\n--- %s ---\n' "$(basename "$f")"
      cat "$f"
    done)"
    if [ "${#ALL}" -gt "$BUDGET" ]; then
      printf '\n_(truncado — só o trecho mais recente cabe no orçamento de contexto)_\n'
      printf '%s' "$ALL" | tail -c "$BUDGET"
    else
      printf '%s' "$ALL"
    fi
    printf '\n'
  fi
fi

# BOOTSTRAP.md só existe enquanto o onboarding não foi feito. É assim que o
# primeiro run se personaliza — e por isso vem por último, colado na pergunta.
if [ -f "$SB_MEMORY/BOOTSTRAP.md" ]; then
  printf '\n=== ONBOARDING PENDENTE ===\n\n'
  printf 'Existe um `memory/BOOTSTRAP.md`. Conduza este onboarding **antes de qualquer outra coisa**\n'
  printf 'nesta sessão e apague o arquivo ao terminar.\n\n'
  cat "$SB_MEMORY/BOOTSTRAP.md"
  printf '\n'
fi

exit 0
