#!/usr/bin/env bash
# PreToolUse — bloqueia acesso a credencial (Fase 7.4 do PRD).
#
# Por que existe: na revisão original do PRD este hook era opcional, porque o
# sistema não tinha credencial nenhuma — tudo vinha por conector MCP já
# autenticado. A Fase 4 mudou isso: o CLI da conta Google pessoal tem
# `client_secret.json` e `token.json` em ~/.config/second-brain/google/, e esse
# token dá acesso a Gmail, Drive, Calendar, Docs e Sheets pessoais. Junto com a
# chave SSH, a credencial da AWS e o token do `gh`, é o que há para proteger.
#
# O ponto não é desconfiar do agente: é que o conteúdo lido entra no contexto,
# e o contexto vai para o daily log, para o índice de busca e para o git. Um
# segredo que entra ali vaza por caminho que ninguém previu.
#
# Contrato: {tool_name, tool_input} em stdin. Exit 0 sempre.
# Matcher: Bash|Read|Edit|Write|MultiEdit|NotebookEdit|Glob|Grep
#
# Teste manual:
#   echo '{"tool_name":"Read","tool_input":{"file_path":"/Users/x/.ssh/id_rsa"}}' \
#     | .claude/hooks/block-secrets.sh
set -uo pipefail

GUARD_STDIN="$(cat 2>/dev/null || true)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/second-brain.sh
. "$SCRIPT_DIR/lib/second-brain.sh"
# shellcheck source=lib/guard.sh
. "$SCRIPT_DIR/lib/guard.sh"
guard_init "block-secrets"

RAZAO='Acesso a credencial bloqueado. O que é lido entra no contexto, e o contexto vai para o daily log, para o índice de busca e para o git — um segredo que entra ali vaza por caminho que ninguém previu. Se o que você precisa é saber se a credencial existe ou está válida, `gsuite/cli.py auth status` e `gh auth status` respondem sem imprimir o segredo.'

# Caminhos de credencial. Ancorados em diretório, não em nome solto: exigir
# `.config/second-brain/google/` evita bloquear `grep token.json auth.py`, que
# é leitura de CÓDIGO e acontece o tempo todo neste repo.
# O `(/|$)` no fim de cada diretório é o que faz `Grep path:~/.ssh` (sem barra
# final) casar junto com `cat ~/.ssh/id_rsa` — apontar a ferramenta para a pasta
# é o mesmo acesso que abrir o arquivo.
SEGREDO_CAMINHO='(^|/)\.ssh(/|$)|(^|/)\.aws(/|$)|(^|/)\.config/gh(/|$)|(^|/)\.config/second-brain/(google|browser)(/|$)|(^|/)\.gnupg(/|$)|(^|/)(id_rsa|id_ed25519|id_ecdsa|id_dsa)[^/]*$|\.(pem|p12|pfx|keystore|jks)$|(^|/)[^/]*\.key$'

# Comandos que imprimem segredo sem tocar em arquivo nenhum.
SEGREDO_CMD='(^| |;|&|\|)gh auth token|(^| |;|&|\|)printenv( |$)|(^| |;|&|\|)env( *(\||;|$))|(GITHUB_TOKEN|TELEGRAM_BOT|ANTHROPIC_API_KEY|AWS_SECRET_ACCESS_KEY|OPENAI_API_KEY)'

# Sem jq, inspeciona o payload inteiro — falha fechado, como todo hook de
# segurança deste projeto.
if [ -z "${GUARD_HAS_JQ:-}" ]; then
  printf '%s' "$GUARD_STDIN" | grep -Eq "$SEGREDO_CAMINHO|$SEGREDO_CMD" \
    && guard_deny "$RAZAO" "sem jq; padrão de credencial no payload"
  guard_allow
fi

# --- Ferramentas de arquivo -------------------------------------------------
while IFS= read -r p; do
  [ -n "$p" ] || continue
  abs="$(guard_abs_path "$p")"
  printf '%s' "$abs" | grep -Eq "$SEGREDO_CAMINHO" \
    && guard_deny "$RAZAO" "$GUARD_TOOL em $p"
done <<< "$(guard_paths)"

# --- Bash -------------------------------------------------------------------
if [ "$GUARD_TOOL" = "Bash" ]; then
  CMD="$(guard_cmd)"
  if [ -n "$CMD" ]; then
    C="$(guard_normalize "$CMD")"
    # `~/.ssh/id_rsa`, `$HOME/.ssh/id_rsa` e o caminho absoluto casam o mesmo
    # padrão, porque SEGREDO_CAMINHO é ancorado em `/` e não no início.
    printf '%s' "$C" | grep -Eq "$SEGREDO_CAMINHO" \
      && guard_deny "$RAZAO" "Bash tocando credencial: $CMD"
    printf '%s' "$C" | grep -Eq "$SEGREDO_CMD" \
      && guard_deny "$RAZAO" "Bash imprimindo segredo: $CMD"
  fi
fi

guard_allow
