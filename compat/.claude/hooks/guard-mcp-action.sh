#!/usr/bin/env bash
# PreToolUse — barra ação externa irreversível em ferramenta MCP (Fase 7.1 do PRD).
#
# Por que existe: na arquitetura MCP-first não há costura entre a fonte externa e
# o contexto — o retorno do servidor MCP entra direto. Não dá para sanitizar a
# entrada, então o controle é sobre a AÇÃO. Injeção de prompt só importa se
# conseguir causar efeito externo; bloqueada a ação, o texto malicioso vira ruído.
#
# E é também o limite explícito do Aurelio: rascunho sim, envio não. Enviar,
# publicar, compartilhar e apagar exigem ele na frente do teclado.
#
# Uma exceção, e só uma: envio no self-DM dele (SECOND_BRAIN_SLACK_SELF_DM), onde não há
# destinatário. Ver o bloco "Exceção do self-DM" abaixo.
#
# Desenho: allowlist por padrão (D6). Nega por VERBO no nome da ferramenta, não
# por lista enumerada de nomes — nome de ferramenta MCP muda quando o provedor
# atualiza o conector, e denylist por nome falha em ABERTO nesse dia.
#
# Contrato: {tool_name, tool_input, ...} em stdin. Exit 0 sempre; decisão no JSON.
# Matcher: mcp__.*
#
# Teste manual:
#   echo '{"tool_name":"mcp__claude_ai_Gmail__send_message"}' | .claude/hooks/guard-mcp-action.sh
#   echo '{"tool_name":"mcp__claude_ai_Gmail__create_draft"}' | .claude/hooks/guard-mcp-action.sh
set -uo pipefail

GUARD_STDIN="$(cat 2>/dev/null || true)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/second-brain.sh
. "$SCRIPT_DIR/lib/second-brain.sh"
# shellcheck source=lib/guard.sh
. "$SCRIPT_DIR/lib/guard.sh"
guard_init "guard-mcp-action"

T="$GUARD_TOOL"

# Falha fechada: se o nome não saiu do payload mas o payload fala de ferramenta
# MCP, decidir por omissão seria liberar tudo. Nega.
if [ -z "$T" ]; then
  case "$GUARD_STDIN" in
    *mcp__*) guard_deny 'Não foi possível identificar a ferramenta MCP nesta chamada, e o guard de ação externa não libera o que não consegue inspecionar.' "tool_name irrecuperável no payload" ;;
    *) guard_allow ;;
  esac
fi

# Não é ferramenta MCP: o matcher errou, ou é chamada direta. Fora do escopo.
case "$T" in
  mcp__*) ;;
  *) guard_allow ;;
esac

# --- Exceções, avaliadas ANTES dos verbos -----------------------------------
# `slack_send_message_draft` contém "send" e é justamente o caminho aprovado;
# `untrash`/`unmark_..._spam` contêm o verbo destrutivo e são a reversão dele.
# Sem estas linhas, o hook bloquearia exatamente o fluxo que ele existe para
# viabilizar.
case "$T" in
  *_send_message_draft|*create_draft|*update_draft|*get_draft|*list_drafts) guard_allow ;;
  *untrash*|*unmark_*_spam|*unarchive*|*undelete*|*undo*)                   guard_allow ;;
esac

# --- Exceção do self-DM: ele mandando mensagem para ele mesmo ----------------
# A regra continua sendo "rascunho sim, envio não". A exceção é estreita e tem
# um argumento próprio: no self-DM não existe destinatário. Nada sai para
# terceiro, nada é publicado, e o pior caso de um envio indevido é ruído na
# própria caixa dele — reversível apagando a mensagem.
#
# É a ÚNICA exceção de envio do sistema, e ela é verificada por ARGUMENTO, não
# por nome de ferramenta. Por isso `slack_send_message` teve de sair da `deny`
# do settings.json: a `deny` age antes do hook e não enxerga `channel_id`, então
# ela só sabe dizer "sempre" ou "nunca" — e "nunca" mataria o fechamento diário.
# Tirar da `deny` só é seguro porque este bloco existe; as duas mudanças andam
# juntas, e quem reverter uma tem de reverter a outra.
#
# Falha FECHADA: canal que não pôde ser extraído do payload é negado. Liberar o
# que não se consegue inspecionar transformaria a exceção em buraco geral.
# Sem o canal configurado não há exceção: todo envio é negado.
SB_SELF_DM="$(sb_setting SLACK_SELF_DM)"

# --- Resposta automática em DM (decisão dele, 2026-11-22) --------------------
# A segunda exceção, e a única que fala com terceiro. Quem escreve a mensagem que
# provoca a resposta é outra pessoa, então TODA trava mora aqui, onde o modelo não
# alcança — o prompt decide se a mensagem merece resposta; o hook decide se ela
# pode sair. Falha fechada em cada passo: sem config, sem jq, sem texto extraível,
# modo diferente de "ativo" → nega, e o fluxo cai no rascunho.
#
#   config  state/trabalho/autoresposta.json  {"modo":"sombra|ativo|desligado",
#           "limite_dia":15,"limite_pessoa_dia":3,"max_chars":600}
#   log     state/trabalho/autoresposta.ndjson — escrito AQUI, a cada envio
#           liberado; é dele que saem as contagens. O modelo não precisa lembrar
#           de registrar, e não consegue deixar de registrar.
SB_AR_ASSINATURA='— resposta automática do assistente do Aurelio'
sb_autoresposta() {
  local ch="$1" cfg="$SB_ROOT/state/trabalho/autoresposta.json"
  local log="$SB_ROOT/state/trabalho/autoresposta.ndjson"
  SB_AR_MOTIVO=''
  command -v jq >/dev/null 2>&1 || { SB_AR_MOTIVO='sem jq'; return; }
  [ -f "$cfg" ] || { SB_AR_MOTIVO='sem config'; return; }
  local modo; modo="$(jq -r '.modo // "desligado"' "$cfg" 2>/dev/null)"
  [ "$modo" = "ativo" ] || { SB_AR_MOTIVO="modo $modo"; return; }
  # DM 1:1 tem ID com prefixo D. Group DM e canal têm C/G — ver Armadilhas.
  [[ "$ch" =~ ^D[A-Z0-9]{6,}$ ]] || { SB_AR_MOTIVO='não é DM 1:1'; return; }
  local txt; txt="$(printf '%s' "$GUARD_STDIN" | jq -r '.tool_input.text // .tool_input.message // empty' 2>/dev/null)"
  [ -n "$txt" ] || { SB_AR_MOTIVO='texto não extraído'; return; }
  local max; max="$(jq -r '.max_chars // 600' "$cfg")"
  [ "${#txt}" -le "$max" ] || { SB_AR_MOTIVO="texto acima de $max"; return; }
  [[ "$txt" == *"$SB_AR_ASSINATURA" ]] || { SB_AR_MOTIVO='sem assinatura no fim'; return; }
  # Sem link e sem marcação do Slack (<@U…>, <!channel>, <url|…>): resposta
  # automática não aponta para lugar nenhum nem notifica mais ninguém.
  if [[ "$txt" == *'<'* ]] || [[ "$txt" =~ https?:// ]] || [[ "$txt" =~ www\. ]]; then
    SB_AR_MOTIVO='link ou marcação no texto'; return
  fi
  local hoje; hoje="$(TZ=Europe/Madrid date +%F)"
  local lim_dia lim_pessoa n_dia=0 n_pessoa=0
  lim_dia="$(jq -r '.limite_dia // 15' "$cfg")"
  lim_pessoa="$(jq -r '.limite_pessoa_dia // 3' "$cfg")"
  if [ -f "$log" ]; then
    n_dia="$(jq -s --arg d "$hoje" '[.[]|select(.dia==$d)]|length' "$log" 2>/dev/null || echo 999)"
    n_pessoa="$(jq -s --arg d "$hoje" --arg c "$ch" '[.[]|select(.dia==$d and .canal==$c)]|length' "$log" 2>/dev/null || echo 999)"
  fi
  [ "$n_dia" -lt "$lim_dia" ] || { SB_AR_MOTIVO="limite diário ($lim_dia)"; return; }
  [ "$n_pessoa" -lt "$lim_pessoa" ] || { SB_AR_MOTIVO="limite por pessoa ($lim_pessoa)"; return; }
  mkdir -p "$(dirname "$log")"
  jq -cn --arg d "$hoje" --arg c "$ch" --arg t "$txt" \
    --arg ts "$(date -u +%FT%TZ)" '{dia:$d,ts:$ts,canal:$c,acao:"enviado",texto:$t}' >>"$log" \
    || { SB_AR_MOTIVO='log não gravou'; return; }
  guard_allow
}

case "$T" in
*__slack_send_message)
  CH="$(guard_field '.tool_input.channel_id')"
  # Sem jq, extração em bash puro — mesma razão do `tool_name` e do `command`:
  # o dado de que a decisão depende não pode ficar refém de binário externo.
  if [ -z "$CH" ] && [[ "$GUARD_STDIN" =~ \"channel_id\"[[:space:]]*:[[:space:]]*\"([^\"]*)\" ]]; then
    CH="${BASH_REMATCH[1]}"
  fi
  [ -n "$SB_SELF_DM" ] && [ "$CH" = "$SB_SELF_DM" ] && guard_allow
  sb_autoresposta "$CH"   # libera e sai, ou devolve com o motivo em SB_AR_MOTIVO
  guard_deny 'Envio bloqueado: o segundo cérebro só envia no self-DM do Aurelio ('"$SB_SELF_DM"') ou como resposta automática dentro das travas (autoresposta: '"${SB_AR_MOTIVO:-?}"'). Crie um rascunho com slack_send_message_draft e deixe o disparo para ele.' "envio barrado: $T (channel=${CH:-<não extraído>}, autoresposta=${SB_AR_MOTIVO:-?})"
  ;;
esac

# --- Regras por argumento (F0 do plano cloud, 2026-10-31) --------------------
# O inventário das sessões cloud trouxe ferramentas que o verbo no nome não pega
# e que mesmo assim têm efeito externo. Cruzadas uma a uma contra este hook em
# 2026-10-31; as quatro famílias abaixo passavam livres. O padrão é o do self-DM:
# a decisão depende do argumento, e argumento que não se consegue ler é negado.

# Valor cru de uma chave no payload, sem jq: é o mesmo fallback do `channel_id`.
campo_cru() { # $1 = chave
  if [[ "$GUARD_STDIN" =~ \"$1\"[[:space:]]*:[[:space:]]*\"([^\"]*)\" ]]; then
    printf '%s' "${BASH_REMATCH[1]}"
  fi
}
campo() { # $1 = chave de .tool_input
  local v; v="$(guard_field ".tool_input.$1")"
  [ -n "$v" ] || v="$(campo_cru "$1")"
  printf '%s' "$v"
}

# 1. Calendário: convite e resposta de convite notificam terceiros.
#    Evento só na própria agenda (sem convidado) é anotação e continua livre;
#    com convidado, pede aprovação (ask); responder e cancelar, negados.
#    A detecção de convidado roda pelos dois caminhos (jq e regex) e basta um
#    deles achar: um array não vazio de attendees, attendeeEmails ou resources —
#    com qualquer prefixo (`addedAttendees`, `removedAttendeeEmails` do update_event:
#    sem isso o update com convidado passava calado, achado em 2026-11-23)
#    em qualquer nível — o Notion os aninha dentro de `events[]`.
RAZAO_CONVITE='Resposta ou cancelamento de convite bloqueado: notifica os outros participantes, e isso é envio. Criar ou alterar evento com convidado passa por aprovação dele; responder e cancelar ficam com o Aurelio.'
case "$T" in
*__respond_to_event|*cancel-events|*cancel_event*)
  guard_deny "$RAZAO_CONVITE" "convite: $T" ;;
*__create_event|*__update_event|*calendar-create-events|*calendar-update-events)
  com_convidado=""
  if [ -n "${GUARD_HAS_JQ:-}" ]; then
    n="$(printf '%s' "$GUARD_STDIN" | jq '[.tool_input | .. | objects | to_entries[] | select(.key | test("(?i)(attendees|attendeeemails|resources)$")) | .value | select(type == "array" and length > 0)] | length' 2>/dev/null || echo 1)"
    [ "${n:-1}" != "0" ] && com_convidado=1
  fi
  if [[ "$GUARD_STDIN" =~ \"[A-Za-z]*([Aa]ttendees|[Aa]ttendeeEmails|[Rr]esources)\"[[:space:]]*:[[:space:]]*\[[[:space:]]*[^][:space:]] ]]; then
    com_convidado=1
  fi
  # Convidado não é negado: é PERGUNTADO (decisão dele, 2026-11-23 — "permitir
  # inserir convidado no invite quando eu pedir"). O hook não distingue o pedido
  # dele de um texto injetado que mande convidar alguém; quem distingue é ele,
  # no prompt de permissão, vendo a lista de e-mails. Sem ninguém para aprovar
  # (sessão agendada, headless), o `ask` não se resolve e o convite não sai.
  # Responder e cancelar convite continuam negados acima.
  if [ -n "$com_convidado" ]; then
    quem=""
    if [ -n "${GUARD_HAS_JQ:-}" ]; then
      quem="$(printf '%s' "$GUARD_STDIN" | jq -r '[.tool_input | .. | objects | to_entries[] | select(.key | test("(?i)(attendees|attendeeemails|resources)$")) | .value | select(type == "array") | .[] | (if type == "object" then .email else . end) | select(. != null)] | unique | join(", ")' 2>/dev/null)"
    fi
    guard_ask "Convite com convidado: ${quem:-<e-mails não extraídos>}. Cada convidado recebe notificação do Google/Notion. Aprove só se foi você que pediu este convite nesta conversa." "convite pedido para aprovação: $T (${quem:-?})"
  fi
  guard_allow ;;
esac

# 2. Sheets: limpar intervalo apaga dado. O fluxo do ledger precisa disso só nas
#    abas que são do agente (o nubank.py reescreve `saldos` inteira); as abas
#    dele (contas, categorias, orcamento, produtos, recorrentes), a `transacoes`
#    — que é o histórico — e qualquer outra planilha ficam fora.
# Sem o ledger configurado, nenhuma limpeza é permitida.
SB_LEDGER_ID="$(sb_setting LEDGER_ID)"
RAZAO_CLEAR='Limpeza de planilha bloqueada: só as abas que o agente mantém no ledger (saldos, tickets, ticket_itens, _meta) podem ser limpas, e só para serem regravadas no mesmo ciclo. As abas do Aurelio, a transacoes e qualquer outra planilha são dele.'
case "$T" in
*__batch_clear_values|*__clear_values)
  sid="$(campo spreadsheetId)"
  { [ -n "$SB_LEDGER_ID" ] && [ "$sid" = "$SB_LEDGER_ID" ]; } || guard_deny "$RAZAO_CLEAR" "clear fora do ledger: ${sid:-<não extraído>}"
  if [ -n "${GUARD_HAS_JQ:-}" ]; then
    abas="$(printf '%s' "$GUARD_STDIN" | jq -r '(.tool_input.ranges // []) | if length == 0 then "<vazio>" else .[] end' 2>/dev/null || echo '<ilegível>')"
  else
    # Sem jq não há como enumerar o array com segurança: falha fechada.
    abas='<sem jq>'
  fi
  while IFS= read -r intervalo; do
    aba="${intervalo%%!*}"; aba="${aba#\'}"; aba="${aba%\'}"
    [ "$aba" != "$intervalo" ] || aba='<sem aba>'
    case "$aba" in
      saldos|tickets|ticket_itens|_meta) ;;
      *) guard_deny "$RAZAO_CLEAR" "clear em aba protegida: $intervalo" ;;
    esac
  done <<< "$abas"
  guard_allow ;;
esac

# 3. Delegação a agente externo: uma sessão de agente do Notion age com as
#    permissões dela, fora deste hook. Liberar seria abrir uma rota que contorna
#    tudo o que está abaixo.
case "$T" in
*notion-spawn-session|*notion-upload-skill|*notion-update-enabled-skills)
  guard_deny 'Delegação a agente externo bloqueada: um agente do Notion age fora dos guards do segundo cérebro. Faça a tarefa aqui, com as ferramentas que passam por eles.' "delegação: $T" ;;
esac

# 4. GitHub: leitura livre; escrita só no próprio repositório do cérebro.
#    PR, review, comentário e push em repositório da Creditas são publicação
#    para colegas. Merge é dele em qualquer repositório.
# Sem o repositório configurado, toda escrita no GitHub é negada.
SB_TASKS_REPO="$(sb_setting TASKS_REPO)"
SB_REPO_OWNER="${SB_TASKS_REPO%%/*}"; SB_REPO_NAME="${SB_TASKS_REPO#*/}"
case "$T" in
mcp__*[Gg]ithub*__*)
  acao="${T##*__}"
  case "$acao" in
    get_*|list_*|search_*|*_read|run_secret_scanning) guard_allow ;;
    merge_pull_request|enable_pr_auto_merge|disable_pr_auto_merge|create_repository|fork_repository)
      guard_deny 'Ação bloqueada: merge, auto-merge, criação e fork de repositório são do Aurelio, em qualquer repositório.' "github reservado: $T" ;;
  esac
  dono="$(campo owner)"; repo="$(campo repo)"
  if [ -z "$SB_TASKS_REPO" ] || [ "$dono" != "$SB_REPO_OWNER" ] || [ "$repo" != "$SB_REPO_NAME" ]; then
    guard_deny 'Escrita no GitHub bloqueada fora do repositório do cérebro: PR, review, comentário, issue e push em outro repositório são publicação para colegas. Prepare o texto e deixe o envio para o Aurelio.' "github fora do cérebro: $T (${dono:-?}/${repo:-?})"
  fi
  ;;  # repositório do cérebro: segue para a checagem por verbo abaixo
esac

RAZAO_ENVIO='Ação de envio/publicação bloqueada por política do segundo cérebro: rascunho sim, envio não. Crie um rascunho nativo (Gmail__create_draft, Slack__slack_send_message_draft) e deixe o disparo para o Aurelio. Se ele pediu o envio nesta conversa, ele mesmo executa.'
RAZAO_EXCLUSAO='Ação de exclusão/arquivamento bloqueada por política do segundo cérebro. Apagar é irreversível e só o Aurelio decide. Relate o que seria apagado e por quê; não tente outro caminho para o mesmo efeito.'
RAZAO_COMPART='Compartilhamento/permissão externa bloqueado por política do segundo cérebro. Dar acesso a terceiro é decisão do Aurelio.'

case "$T" in
  # --- Envio e publicação ---------------------------------------------------
  *__*send*|*__*reply*|*__*forward*|*__*schedule_message*|*__*publish*|*__*post_*|*__*_post)
    guard_deny "$RAZAO_ENVIO" "envio: $T" ;;

  # --- Exclusão e destruição ------------------------------------------------
  *__*delete*|*__*trash*|*__*remove*|*__*destroy*|*__*purge*|*__*archive*|*__*spam*|*__*revoke*)
    guard_deny "$RAZAO_EXCLUSAO" "exclusão: $T" ;;

  # --- Compartilhamento -----------------------------------------------------
  *__*share*|*__*_permissions_update*)
    guard_deny "$RAZAO_COMPART" "compartilhamento: $T" ;;
esac

guard_allow
