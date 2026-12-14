#!/usr/bin/env bash
# Lógica compartilhada pelos dois hooks de flush (PreCompact e SessionEnd).
# `source`ado, nunca executado direto. Requer lib/second-brain.sh já carregada.

# Extrai o texto da conversa de um transcript JSONL para stdout.
# Só mensagens de user/assistant com bloco de texto — tool_use e tool_result
# ficam de fora: são volume sem valor de memória.
sb_extract_transcript() { # $1 = caminho do .jsonl
  local t="$1"
  [ -f "$t" ] || return 1
  command -v jq >/dev/null 2>&1 || return 1
  jq -r '
    select(.type == "user" or .type == "assistant")
    | (.message.role // .type) as $role
    | (.message.content) as $c
    | (if   ($c | type) == "string" then $c
       elif ($c | type) == "array"  then ([$c[] | select(.type == "text") | .text] | join("\n"))
       else "" end) as $text
    | select(($text | length) > 0)
    | "\($role): \($text)"
  ' "$t" 2>/dev/null
}

# Dispara o flush, desanexado. Chamado pelos hooks; precisa retornar rápido.
sb_flush_dispatch() { # $1 = trigger (precompact | sessionend)
  local trigger="$1"
  local payload session_id transcript stamp now last extract max_chars

  payload="$(cat 2>/dev/null || true)"

  session_id="unknown"
  transcript=""
  if command -v jq >/dev/null 2>&1 && [ -n "$payload" ]; then
    session_id="$(printf '%s' "$payload" | jq -r '.session_id // "unknown"' 2>/dev/null || echo unknown)"
    transcript="$(printf '%s' "$payload" | jq -r '.transcript_path // ""' 2>/dev/null || echo '')"
  fi

  sb_mkdirs

  # Dedup: o mesmo session_id não faz dois flushes em menos de 60s.
  # Cobre o caso PreCompact seguido de SessionEnd logo depois.
  stamp="$SB_STATE/flush-${session_id}.stamp"
  now="$(sb_epoch)"
  if [ -f "$stamp" ]; then
    last="$(cat "$stamp" 2>/dev/null || echo 0)"
    case "$last" in (*[!0-9]*|'') last=0 ;; esac
    if [ $((now - last)) -lt 60 ]; then
      sb_log "flush ignorado (dedup <60s): trigger=$trigger session=$session_id"
      return 0
    fi
  fi

  if [ -z "$transcript" ] || [ ! -f "$transcript" ]; then
    sb_log "flush abortado (sem transcript): trigger=$trigger session=$session_id"
    return 0
  fi

  max_chars="${SECOND_BRAIN_FLUSH_MAX_CHARS:-80000}"
  extract="$SB_TMP/flush-${session_id}-${now}.txt"
  sb_extract_transcript "$transcript" | tail -c "$max_chars" > "$extract" 2>/dev/null

  if [ ! -s "$extract" ] || [ "$(wc -c < "$extract" | tr -d ' ')" -lt 500 ]; then
    sb_log "flush abortado (conversa curta demais): trigger=$trigger session=$session_id"
    rm -f "$extract" 2>/dev/null
    return 0
  fi

  printf '%s' "$now" > "$stamp"

  # Desanexado: o hook não pode segurar a sessão esperando o `claude -p`.
  # CLAUDE_INVOKED_BY=flush é o que impede a recursão — a sessão do worker
  # também dispara SessionEnd ao terminar.
  CLAUDE_INVOKED_BY=flush nohup "$SB_CODE/.claude/hooks/flush-worker.sh" \
    "$trigger" "$extract" "$session_id" >> "$SB_LOGS/flush.log" 2>&1 &
  disown 2>/dev/null || true

  sb_log "flush disparado: trigger=$trigger session=$session_id bytes=$(wc -c < "$extract" | tr -d ' ')"
  return 0
}
