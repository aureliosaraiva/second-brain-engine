#!/usr/bin/env bash
# Stop — a sessão na `main` não termina com trabalho fora do remoto (F1).
#
# Duas contas escrevem no mesmo repositório. Commit que não subiu é trabalho que
# o próximo processo não enxerga, e o container cloud é recolhido logo depois:
# o que ficou nele some. Este hook recusa encerrar enquanto houver mudança não
# commitada ou commit à frente do remoto na `main`, e diz o comando que resolve.
#
# Só olha a `main`. Sessão interativa em branch de feature tem o próprio fluxo
# (e o ambiente cloud já tem a checagem dele para isso).
#
# Contrato: JSON em stdin; `stop_hook_active: true` quer dizer que já
# bloqueamos uma vez e o modelo está tentando de novo — aí deixa passar, senão
# vira laço. Saída vazia permite; {"decision":"block",…} segura.
set -uo pipefail

ENTRADA="$(cat 2>/dev/null || true)"
case "$ENTRADA" in *'"stop_hook_active":true'*|*'"stop_hook_active": true'*) exit 0 ;; esac
# Só na cloud, onde o container some depois da sessão. No Mac o evento Stop
# dispara a cada turno, e cobrar push a cada resposta seria atrito sem ganho.
# SB_SYNC_ENFORCE=1 força (os testes usam); =0 desliga em qualquer lugar.
[ "${SB_SYNC_ENFORCE:-}" = 0 ] && exit 0
[ "${SB_SYNC_ENFORCE:-}" = 1 ] || [ "${CLAUDE_CODE_REMOTE:-}" = true ] || exit 0

RAIZ="${SB_REPO_DIR:-${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}}"
g() { git -C "$RAIZ" "$@"; }
g rev-parse --git-dir >/dev/null 2>&1 || exit 0
[ "$(g symbolic-ref --quiet --short HEAD 2>/dev/null)" = main ] || exit 0

# Ruído do plugin harness não é trabalho (sai na F7).
g ls-files --error-unmatch -- .claude/context.json >/dev/null 2>&1 && g checkout -q -- .claude/context.json 2>/dev/null

motivo=""
[ -n "$(g status --porcelain 2>/dev/null)" ] && motivo="há mudança não commitada"
if g rev-parse --verify -q origin/main >/dev/null; then
  frente="$(g rev-list --count origin/main..HEAD 2>/dev/null || echo 0)"
  [ "$frente" != 0 ] && motivo="${motivo:+$motivo e }há $frente commit(s) que não subiram"
fi
[ -z "$motivo" ] && exit 0

printf '{"decision":"block","reason":"Sessão na main com %s. Rode `.claude/scripts/sync.sh finish` (com pathspec se houver código) antes de encerrar: o próximo processo só enxerga o que está no remoto."}\n' "$motivo"
exit 0
