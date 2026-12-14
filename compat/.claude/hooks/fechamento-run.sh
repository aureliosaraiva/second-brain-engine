#!/usr/bin/env bash
# Executa o fechamento do dia sem sessão interativa.
#
#   fechamento-run.sh            # fecha o dia brasileiro que acabou de terminar
#
# Ao contrário do heartbeat, aqui NÃO existe caminho primário por `/loop`: o
# gatilho é meia-noite BRT (05:00–06:00 Madrid), hora em que não há terminal
# aberto por definição. O LaunchAgent é o único caminho.
#
# **Roda num perfil só, e lê os dois.** O fechamento é a única peça do sistema
# que cruza a fronteira de perfil de propósito — o prompt lê
# `memory/trabalho/daily/` e `memory/pessoal/daily/` juntos, porque a página que
# ele vai ler no celular é uma leitura da vida inteira. Instalar este agente nos
# dois perfis produz duas páginas por dia para o mesmo dia, não uma de cada lado:
# a separação entre trabalho e pessoal está nas duas databases do Notion, não em
# dois runs. Não duplique regra aqui — dia a fechar, roteamento e publicação
# vivem em prompts/fechamento.md.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/second-brain.sh
. "$SCRIPT_DIR/lib/second-brain.sh"

SB_LOG_TAG="fechamento-run"
SB_LOG_FILE="fechamento.log"
sb_mkdirs

# Contrato anti-recursão: esta é uma sessão Claude e vai disparar SessionEnd ao
# terminar. Sem o marcador, o flush entra e resume o próprio fechamento — que é
# um resumo. Resumo de resumo entra no daily log e é o que o fechamento de
# amanhã vai ler como se fosse o dia.
export CLAUDE_INVOKED_BY=fechamento

PROMPT="$SB_CODE/.claude/prompts/fechamento.md"
[ -f "$PROMPT" ] || { sb_log "prompt ausente: $PROMPT"; exit 1; }
command -v claude >/dev/null 2>&1 || { sb_log "claude não está no PATH"; exit 1; }

# Um fechamento que demora mais que o esperado não pode empilhar em cima do
# seguinte: dois ciclos leem o mesmo `last_fechamento` e os dois publicam.
if ! sb_lock "fechamento-$SB_PROFILE" 5; then
  sb_log "fechamento anterior ainda rodando (perfil=$SB_PROFILE); pulando este"
  exit 0
fi
trap sb_unlock EXIT

sb_log "fechamento iniciado (perfil=$SB_PROFILE, $(sb_now_dual))"

# Os conectores MCP são o ponto — Notion publica, Slack rascunha. Não desabilite.
OUT="$(cd "$SB_ROOT" && claude -p < "$PROMPT" 2>>"$SB_LOGS/fechamento.log")"
RC=$?

CLEAN="$(printf '%s' "$OUT" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"

if [ $RC -ne 0 ]; then
  sb_log "claude -p falhou (rc=$RC)"
elif [ "$CLEAN" = "FECHAMENTO_OK" ]; then
  sb_log "dia já estava fechado"
elif [ "$CLEAN" = "FECHAMENTO_VAZIO" ]; then
  sb_log "nada registrado no dia; nenhuma página publicada"
elif [ -z "$CLEAN" ]; then
  # Saída vazia com rc=0 não é sucesso silencioso: é o modelo tendo terminado
  # sem dizer o que fez. Às 5 da manhã ninguém vê isso acontecer.
  sb_log "ATENÇÃO: fechamento terminou sem resposta — verifique o Notion na mão"
else
  sb_log "$(printf '%s' "$CLEAN" | head -c 300)"
fi

exit 0
