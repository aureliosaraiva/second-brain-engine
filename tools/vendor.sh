#!/usr/bin/env bash
# Copia o engine para dentro de um vault, numa versão identificada.
#
#   tools/vendor.sh <caminho-do-vault> [--simular]
#
# Por que copiar em vez de apontar: numa sessão Claude na nuvem com mais de um
# repositório, hooks, permissões e env do .claude/settings.json dos repositórios
# NÃO são lidos. Um vault só mantém os guardas de segurança se for um
# repositório único e autocontido, como era o legado. O engine continua sendo a
# fonte; o vault carrega uma cópia fixada, e .claude/ENGINE_VERSION diz qual.
#
# Só toca no que é do engine: .claude/{scripts,hooks,prompts,agents,commands,
# deploy}, .claude/settings.json e Makefile. Não toca em memory/, _raw/,
# state/, workspace/, .claude/skills nem .claude/data.
set -euo pipefail

AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ORIGEM="$AQUI/compat"
VAULT="${1:?uso: tools/vendor.sh <caminho-do-vault> [--simular]}"
SIMULAR=""; [ "${2:-}" = "--simular" ] && SIMULAR="--dry-run"

[ -f "$VAULT/workspace/config.env" ] || { echo "não é um vault (falta workspace/config.env): $VAULT" >&2; exit 2; }
if [ -n "$(git -C "$AQUI" status --porcelain -- compat)" ]; then
  echo "compat/ tem mudança não commitada: a versão gravada no vault não corresponderia a um commit." >&2; exit 2
fi
VERSAO="$(git -C "$AQUI" rev-parse HEAD)"

mkdir -p "$VAULT/.claude"
for d in scripts hooks prompts agents commands deploy; do
  rsync -a --delete $SIMULAR \
    --exclude '.venv/' --exclude '__pycache__/' --exclude '*.pyc' \
    "$ORIGEM/.claude/$d/" "$VAULT/.claude/$d/"
done
rsync -a $SIMULAR "$ORIGEM/.claude/settings.json" "$VAULT/.claude/settings.json"
rsync -a $SIMULAR "$ORIGEM/Makefile" "$VAULT/Makefile"

if [ -z "$SIMULAR" ]; then
  printf '%s\n' "$VERSAO" > "$VAULT/.claude/ENGINE_VERSION"
  echo "engine $VERSAO copiado para $VAULT"
else
  echo "simulação: engine $VERSAO → $VAULT (nada gravado)"
fi
