#!/usr/bin/env bash
# PreToolUse — impõe a fronteira de perfil na escrita (D16 / Fase 7.5 do PRD).
#
# Por que existe: o perfil de trabalho escreve em memory/trabalho/, o pessoal em
# memory/pessoal/, os dois na raiz comum. Isso é convenção, e convenção sozinha
# degrada em três semanas — basta uma sessão distraída gravar uma nota de
# reunião da Creditas em memory/pessoal/ para o cofre começar a misturar.
#
# NÃO é fronteira de segurança. Qualquer processo do Aurelio lê e escreve tudo;
# um `python -c` contorna isto em uma linha. É prevenção de acidente, que é o
# modo de falha real.
#
# Leitura continua livre de propósito: é o que dá valor ao cérebro único ("o que
# eu tenho hoje", cruzando os dois lados). Se um dia a política exigir separar
# leitura também, o matcher ganha Read|Grep|Glob e o custo é perder a busca
# cruzada.
#
# Contrato: {tool_name, tool_input} em stdin. Exit 0 sempre.
# Matcher: Edit|Write|MultiEdit|NotebookEdit|Bash
#
# Teste manual:
#   SECOND_BRAIN_PROFILE=trabalho \
#     echo '{"tool_name":"Write","tool_input":{"file_path":"memory/pessoal/x.md"}}' \
#     | .claude/hooks/profile-boundary.sh
set -uo pipefail

GUARD_STDIN="$(cat 2>/dev/null || true)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/second-brain.sh
. "$SCRIPT_DIR/lib/second-brain.sh"
# shellcheck source=lib/guard.sh
. "$SCRIPT_DIR/lib/guard.sh"
guard_init "profile-boundary"

case "$SB_PROFILE" in
  trabalho) OUTRO="pessoal" ;;
  pessoal)  OUTRO="trabalho" ;;
  *)        guard_allow ;;
esac

ALVO="$(guard_abs_path "$SB_MEMORY/$OUTRO")/"
RAZAO="O perfil ativo é \`$SB_PROFILE\` e esta escrita cai em \`memory/$OUTRO/\`, que pertence ao outro perfil. Grave em \`memory/$SB_PROFILE/\` — ou, se o conteúdo é estrutural e vale para os dois (SOUL, USER, MEMORY, HABITS, conteudo/, respostas/), na raiz de \`memory/\`. Se o conteúdo é mesmo do outro lado, abra a sessão com o perfil correto."

# Sem jq, inspeciona o payload inteiro. Falha fechado.
if [ -z "${GUARD_HAS_JQ:-}" ]; then
  printf '%s' "$GUARD_STDIN" | grep -q "memory/$OUTRO/" \
    && guard_deny "$RAZAO" "sem jq; memory/$OUTRO/ no payload"
  guard_allow
fi

# --- Ferramentas de arquivo -------------------------------------------------
while IFS= read -r p; do
  [ -n "$p" ] || continue
  case "$(guard_abs_path "$p")/" in
    "$ALVO"*) guard_deny "$RAZAO" "$GUARD_TOOL em $p (perfil $SB_PROFILE)" ;;
  esac
done <<< "$(guard_paths)"

# --- Bash -------------------------------------------------------------------
# Escrita por shell é o buraco que o protect-soul.sh já ensinou a fechar: o
# agente usa `cat >`, `tee` e `sed -i` o tempo todo. Leitura (`cat`, `grep`)
# passa, pela mesma razão que a leitura cruzada é permitida.
if [ "$GUARD_TOOL" = "Bash" ]; then
  CMD="$(guard_cmd)"
  if [ -n "$CMD" ]; then
    C="$(guard_normalize "$CMD")"
    ALVO_RE="memory/$OUTRO/"
    printf '%s' "$C" | grep -Eq \
      "(>>?[[:space:]]*[^|;&<>]*$ALVO_RE)|(\b(tee|truncate)\b[^|;&]*$ALVO_RE)|(\bsed\b[^|;&]*-i[^|;&]*$ALVO_RE)|(\b(mv|cp|rm|ln|install|mkdir|touch)\b[^|;&]*$ALVO_RE)" \
      && guard_deny "$RAZAO" "Bash escrevendo em memory/$OUTRO/: $CMD"
  fi
fi

guard_allow
