#!/usr/bin/env bash
# Health check do segundo cérebro (Fase 9 do PRD).
#
#   doctor.sh            # tudo
#   doctor.sh --quick    # pula o que vai à rede (conectores MCP, Google pessoal)
#   doctor.sh --quiet    # só o que não está ✔
#
# Existe porque as falhas deste sistema são silenciosas por natureza: o token do
# Google expira de madrugada, o conector do Slack pede reautenticação sozinho, o
# índice fica com o modelo de embedding errado, o LaunchAgent descarrega e some.
# Nenhuma delas grita. Esta é a única superfície que pergunta por todas de uma vez.
#
# Exit: 0 se nada falhou, 1 se houve ✘.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../hooks/lib/second-brain.sh
. "$SCRIPT_DIR/../hooks/lib/second-brain.sh"

QUICK=0
QUIET=0
for arg in "$@"; do
  case "$arg" in
    --quick) QUICK=1 ;;
    --quiet) QUIET=1 ;;
    -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) printf 'flag desconhecida: %s\n' "$arg"; exit 2 ;;
  esac
done

N_OK=0; N_WARN=0; N_FAIL=0

ok()   { N_OK=$((N_OK+1));     [ "$QUIET" -eq 1 ] || printf '  \033[32m✔\033[0m %s\n' "$*"; }
warn() { N_WARN=$((N_WARN+1)); printf '  \033[33m!\033[0m %s\n' "$*"; }
fail() { N_FAIL=$((N_FAIL+1)); printf '  \033[31m✘\033[0m %s\n' "$*"; }
info() { [ "$QUIET" -eq 1 ] || printf '    %s\n' "$*"; }
secao(){ [ "$QUIET" -eq 1 ] || printf '\n\033[1m%s\033[0m\n' "$*"; }

tamanho() { stat -f %z "$1" 2>/dev/null || stat -c %s "$1" 2>/dev/null || echo 0; }

# Campo escalar de topo de um JSON. Devolve string vazia para null/ausente — o
# grep cru do fallback precisa distinguir `"x": "v"` de `"x": null`, senão o
# valor literal `null` vaza para a mensagem e vira "último ciclo há null".
campo_json() {
  local arq="$1" chave="$2" v
  if command -v jq >/dev/null 2>&1; then
    v="$(jq -r --arg k "$chave" '.[$k] // empty' "$arq" 2>/dev/null)"
  else
    v="$(grep -o "\"$chave\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" "$arq" 2>/dev/null | head -1 | sed 's/.*"\([^"]*\)"$/\1/')"
    # Valor numérico não vem entre aspas, e o bloco do grafo é só número. O
    # padrão exige dígito, então `null` continua devolvendo vazio — que é a
    # razão de este fallback existir.
    [ -n "$v" ] || v="$(grep -o "\"$chave\"[[:space:]]*:[[:space:]]*-\{0,1\}[0-9][0-9.]*" "$arq" 2>/dev/null | head -1 | sed 's/.*:[[:space:]]*//')"
  fi
  printf '%s' "$v"
}
campo_json_aninhado() {
  # Como `campo_json`, mas para uma chave dentro de um objeto aninhado
  # (`last_checked.<chave>`) — `campo_json` só lê topo de JSON. O fallback sem
  # `jq` reusa o mesmo grep cru da chave, que não liga para profundidade.
  local arq="$1" objeto="$2" chave="$3" v
  if command -v jq >/dev/null 2>&1; then
    v="$(jq -r --arg o "$objeto" --arg k "$chave" '.[$o][$k] // empty' "$arq" 2>/dev/null)"
  else
    v="$(grep -o "\"$chave\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" "$arq" 2>/dev/null | head -1 | sed 's/.*"\([^"]*\)"$/\1/')"
  fi
  printf '%s' "$v"
}
idade_h() { # horas desde um timestamp ISO UTC (…Z)
  local ts="$1" t now
  t="$(TZ=UTC date -j -f '%Y-%m-%dT%H:%M:%SZ' "$ts" +%s 2>/dev/null)" || \
  t="$(date -d "$ts" +%s 2>/dev/null)" || { echo -1; return; }
  now="$(date +%s)"
  echo $(( (now - t) / 3600 ))
}

printf '\033[1mSegundo cérebro — health check\033[0m\n'
printf 'perfil: %s · %s · %s\n' "$SB_PROFILE" "$(sb_now_dual)" "$(sb_today)"
[ "$QUICK" -eq 1 ] && printf 'modo: --quick (sem checagem de rede)\n'

# --- 1. Estrutura do cofre --------------------------------------------------
secao '1. Cofre'
for f in SOUL.md USER.md MEMORY.md HABITS.md HEARTBEAT.md; do
  if [ -f "$SB_MEMORY/$f" ]; then ok "memory/$f"
  else fail "memory/$f ausente — o SessionStart injeta esse arquivo; sem ele a sessão acorda cega"; fi
done
for d in trabalho/reunioes trabalho/time trabalho/daily pessoal/financas pessoal/daily; do
  [ -d "$SB_MEMORY/$d" ] || warn "memory/$d/ não existe"
done

# MEMORY.md entra em todo contexto; passar de 300 linhas é custo em toda sessão.
if [ -f "$SB_MEMORY/MEMORY.md" ]; then
  L="$(wc -l < "$SB_MEMORY/MEMORY.md" | tr -d ' ')"
  if [ "$L" -gt 300 ]; then warn "MEMORY.md com $L linhas (> 300) — consolide em vez de acrescentar"
  else ok "MEMORY.md com $L linhas (teto 300)"; fi
fi

# Daily log do dia, no perfil ativo.
DAILY="$(sb_daily_file)"
if [ -f "$DAILY" ]; then ok "daily log de hoje: ${DAILY#"$SB_ROOT"/}"
else info "sem daily log hoje ainda (${DAILY#"$SB_ROOT"/}) — normal antes do primeiro flush"; fi

# --- 2. Ferramentas ---------------------------------------------------------
secao '2. Ferramentas no PATH'
for b in claude gh git uv jq sqlite3; do
  if command -v "$b" >/dev/null 2>&1; then ok "$b → $(command -v "$b")"
  else
    case "$b" in
      claude|git) fail "$b ausente" ;;
      jq)  fail "jq ausente — os hooks de segurança caem para grep cru e ficam mais grosseiros" ;;
      *)   warn "$b ausente" ;;
    esac
  fi
done

# --- 3. Conectores MCP ------------------------------------------------------
secao '3. Conectores MCP (conta Creditas)'
ESSENCIAIS='Gmail|Google Calendar|Google Drive|Slack|Notion|Atlassian'
if [ "$QUICK" -eq 1 ]; then
  info 'pulado (--quick)'
elif ! command -v claude >/dev/null 2>&1; then
  fail 'sem `claude` no PATH, não dá para listar conectores'
else
  MCP_OUT="$(claude mcp list 2>&1)"
  for nome in Gmail "Google Calendar" "Google Drive" Slack Notion Atlassian; do
    linha="$(printf '%s\n' "$MCP_OUT" | grep -F "claude.ai $nome:" | head -1)"
    if [ -z "$linha" ]; then
      fail "$nome não aparece em \`claude mcp list\`"
    elif printf '%s' "$linha" | grep -q 'Connected'; then
      ok "$nome conectado"
    else
      fail "$nome sem conexão — reautentique em claude.ai${linha:+ ($(printf '%s' "$linha" | sed 's/.* - //'))}"
    fi
  done
fi

# --- 4. GitHub --------------------------------------------------------------
secao '4. GitHub'
if command -v gh >/dev/null 2>&1; then
  GH_OUT="$(gh auth status 2>&1)"
  if printf '%s' "$GH_OUT" | grep -q 'Logged in'; then
    ok "gh autenticado como $(printf '%s' "$GH_OUT" | grep -o 'account [^ ]*' | head -1 | cut -d' ' -f2)"
    # gh roda por GITHUB_TOKEN nesta máquina, não pelo keychain: se a variável
    # sumir do ambiente, o sintoma aparece aqui antes de aparecer no briefing.
    printf '%s' "$GH_OUT" | grep -q 'GITHUB_TOKEN' && info 'via GITHUB_TOKEN (não keychain)'
  else
    fail 'gh não autenticado — `gh search prs` do briefing volta vazio, sem erro'
  fi
else
  warn 'gh ausente — sem PRs no briefing'
fi

# --- 5. Índice de busca -----------------------------------------------------
secao '5. Índice de busca (RAG)'
DB="$SB_DATA/memory.db"
MODELO_ESPERADO='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
if [ ! -f "$DB" ]; then
  fail "banco ausente ($DB) — rode memory_index.py"
elif ! command -v sqlite3 >/dev/null 2>&1; then
  warn 'sqlite3 ausente, não dá para inspecionar o índice'
else
  MODELO="$(sqlite3 "$DB" "select value from meta where key='embed_model';" 2>/dev/null)"
  CHUNKS="$(sqlite3 "$DB" "select count(*) from chunks;" 2>/dev/null)"
  ARQS="$(sqlite3 "$DB" "select count(*) from files;" 2>/dev/null)"
  INDEXADO="$(sqlite3 "$DB" "select value from meta where key='indexed_at';" 2>/dev/null)"

  if [ "$MODELO" = "$MODELO_ESPERADO" ]; then
    ok "modelo de embedding correto ($ARQS arquivos, $CHUNKS chunks)"
  elif [ "$MODELO" = "nenhum" ]; then
    warn "índice só por palavra-chave ($ARQS arquivos, $CHUNKS chunks): o modelo de embedding não carregou. Na cloud, libere huggingface.co no environment"
  elif [ -z "$MODELO" ]; then
    fail 'banco sem embed_model em meta — índice corrompido, rebuild completo'
  else
    fail "índice gravado com outro modelo ($MODELO) — a busca recusa rodar; rebuild completo"
  fi
  [ "${CHUNKS:-0}" -eq 0 ] && fail 'índice vazio — memory_index.py nunca completou'
  [ -n "$INDEXADO" ] && info "última indexação: $INDEXADO"

  # Arquivo do cofre mais novo que a última indexação = busca desatualizada.
  if [ -n "$INDEXADO" ]; then
    NOVOS="$(find "$SB_MEMORY" -name '*.md' -newermt "$INDEXADO" 2>/dev/null | wc -l | tr -d ' ')"
    if [ "${NOVOS:-0}" -gt 0 ]; then
      warn "$NOVOS arquivo(s) de memory/ mudaram desde a última indexação — rode memory_index.py --incremental"
    else
      ok 'índice em dia com memory/'
    fi
  fi
fi

# --- 6. Conta Google pessoal ------------------------------------------------
secao '6. Conta Google pessoal (CLI gsuite)'
TOKEN="$HOME/.config/second-brain/google/token.json"
SECRET="$HOME/.config/second-brain/google/client_secret.json"
if [ ! -f "$SECRET" ]; then
  warn 'client_secret.json ausente — `auth login` explica o setup no GCP'
elif [ ! -f "$TOKEN" ]; then
  warn 'sem token — rode `gsuite/cli.py auth login`'
elif [ "$QUICK" -eq 1 ]; then
  info 'pulado (--quick)'
elif ! command -v uv >/dev/null 2>&1; then
  warn 'uv ausente, não dá para rodar o CLI'
else
  AUTH_OUT="$(cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python "$SB_CODE"/.claude/scripts/gsuite/cli.py auth status 2>&1)"
  if printf '%s' "$AUTH_OUT" | grep -q 'válido: *sim'; then
    ok "autenticado como $(printf '%s' "$AUTH_OUT" | grep '^conta:' | awk '{print $2}')"
  else
    fail 'token do Google pessoal inválido — se o app do GCP estiver em modo Testing o refresh token morre em 7 dias; `auth ajuda` explica'
    info "$(printf '%s' "$AUTH_OUT" | head -3)"
  fi
  # Permissão do diretório de credenciais: é a única credencial de terceiro do
  # sistema, e ela vive fora do repositório justamente por isso.
  PERM="$(stat -f %Lp "$TOKEN" 2>/dev/null || stat -c %a "$TOKEN" 2>/dev/null)"
  case "$PERM" in
    600|400) ok "token.json com permissão $PERM" ;;
    *) warn "token.json com permissão $PERM — deveria ser 600" ;;
  esac
fi

# --- 7. Heartbeat -----------------------------------------------------------
secao '7. Heartbeat e execuções'
for p in trabalho pessoal; do
  # Versionado desde a F2 do plano cloud; o caminho antigo só existe no Mac
  # que ainda não migrou, e o session-start-context.sh migra sozinho.
  ST="$SB_STATE_GIT/$p/ciclo.json"
  [ -f "$ST" ] || ST="$SB_STATE/heartbeat-state-$p.json"
  if [ ! -f "$ST" ]; then
    info "perfil $p: sem state ainda"
    continue
  fi
  LAST="$(campo_json "$ST" last_run)"
  REFL="$(campo_json "$ST" last_reflection)"
  if [ -z "$LAST" ]; then
    # Perfil que não é o ativo pode simplesmente não ser usado nesta máquina —
    # não é defeito, é ausência de uso.
    if [ "$p" = "$SB_PROFILE" ]; then warn "perfil $p: nenhum ciclo registrado"
    else info "perfil $p: nenhum ciclo registrado (não é o perfil ativo)"; fi
  else
    H="$(idade_h "$LAST")"
    if [ "$H" -lt 0 ]; then info "perfil $p: último ciclo $LAST"
    elif [ "$H" -le 24 ]; then ok "perfil $p: último ciclo há ${H}h ($LAST)"
    else warn "perfil $p: último ciclo há ${H}h — o heartbeat não está rodando"; fi
  fi
  if [ "$p" = "$SB_PROFILE" ]; then
    if [ "$REFL" = "$(sb_today)" ]; then ok "reflexão de hoje já rodou"
    else info "reflexão ainda não rodou hoje (última: ${REFL:-nunca}) — o próximo ciclo a executa antes de qualquer outra coisa"; fi
  fi
done

# Execuções agendadas (F2): o `sync.sh finish --tarefa <nome>` grava uma linha
# por execução em state/<perfil>/runs.ndjson. Na cloud é a única pista de que a
# scheduled task rodou — o log do container some com ele.
for p in trabalho pessoal; do
  RUNS="$SB_STATE_GIT/$p/runs.ndjson"
  [ -f "$RUNS" ] || { info "perfil $p: nenhuma execução agendada registrada"; continue; }
  if command -v jq >/dev/null 2>&1; then
    while IFS=$'\t' read -r TAREFA FIM RES; do
      H="$(idade_h "$FIM")"
      if [ "$RES" != ok ]; then warn "perfil $p: $TAREFA terminou com '$RES' ($FIM)"
      elif [ "$H" -ge 0 ] && [ "$H" -le 26 ]; then ok "perfil $p: $TAREFA há ${H}h"
      else info "perfil $p: $TAREFA há ${H}h ($FIM)"; fi
    done < <(jq -rs 'group_by(.tarefa)[] | max_by(.fim) | [.tarefa, .fim, .resultado] | @tsv' "$RUNS" 2>/dev/null)
  else
    info "perfil $p: $(wc -l < "$RUNS" | tr -d ' ') execução(ões) registradas (sem jq para detalhar)"
  fi
done

# Execução que não disparou não deixa linha nenhuma — o laço acima só enxerga a
# última que rodou. O execucoes.py compara o runs.ndjson com o cron de cada tarefa.
if command -v python3 >/dev/null 2>&1; then
  FALTAS="$(python3 "$SB_CODE/.claude/scripts/execucoes.py" faltas --dias 2 2>&1)"
  case $? in
    0) ok "nenhuma execução agendada perdida desde anteontem" ;;
    1) warn "$(printf '%s\n' "$FALTAS" | head -1)"
       printf '%s\n' "$FALTAS" | sed -n '2,8p' | while IFS= read -r L; do info "  $L"; done ;;
    *) warn "execucoes.py falhou: $(printf '%s\n' "$FALTAS" | tail -1)" ;;
  esac
fi

# --- 8. Agendamento ---------------------------------------------------------
secao '8. LaunchAgents'
LA="$HOME/Library/LaunchAgents"
U="$(id -u)"
for nome in heartbeat fechamento logrotate; do
  LBL="com.aureliosaraiva.second-brain.$nome"
  if [ ! -f "$LA/$LBL.plist" ]; then
    case "$nome" in
      heartbeat) info "$nome: não instalado — normal, \`/loop\` é o caminho primário (D2)" ;;
      fechamento) warn "$nome: não instalado — o dia não fecha sozinho, e não há caminho por \`/loop\`: às 05:00 não existe terminal aberto. \`install_agents.sh install fechamento\`" ;;
      logrotate) info "$nome: não instalado — sem ele, rode rotate-logs.sh à mão de vez em quando" ;;
    esac
  elif launchctl print "gui/$U/$LBL" >/dev/null 2>&1; then
    ok "$nome instalado e carregado"
  else
    fail "$nome com plist em $LA mas NÃO carregado — \`install_agents.sh install $nome\`"
  fi
done

# As horas são calculadas do fuso do sistema NA INSTALAÇÃO, e o launchd não segue
# fuso nomeado: viajar depois de instalar desalinha em silêncio — o ciclo passa a
# cair fora da janela e encerra com HEARTBEAT_OK, que é sucesso, não erro. Quem
# conhece a régua de cada agente é o instalador (janela 13-19 para o heartbeat,
# hora única 05 para o fechamento); aqui só se consome o veredito dele, para que
# a régua não exista em dois lugares.
TMP_SCHED="$(mktemp)"
"$SB_CODE/.claude/deploy/install_agents.sh" status >"$TMP_SCHED" 2>&1 || true
DESALINHADOS="$(grep -oE 'install_agents\.sh install [a-z]+' "$TMP_SCHED" | awk '{print $NF}' | sort -u)"
if [ -n "$DESALINHADOS" ]; then
  # Fora de pipe de propósito: `while` atrás de pipe roda em subshell, e ali o
  # contador de `fail` morreria com ele — o doctor sairia 0 com ✘ na tela.
  while IFS= read -r n; do
    [ -n "$n" ] || continue
    fail "$n: horário desalinhado — a máquina mudou de fuso desde a instalação. \`install_agents.sh install $n\`"
  done <<EOF_SCHED
$DESALINHADOS
EOF_SCHED
elif [ -f "$LA/com.aureliosaraiva.second-brain.heartbeat.plist" ] \
  || [ -f "$LA/com.aureliosaraiva.second-brain.fechamento.plist" ]; then
  ok 'horário dos agentes ainda bate com a régua de Madrid'
fi
rm -f "$TMP_SCHED"

# --- 9. Logs ----------------------------------------------------------------
secao '9. Logs'
MAX_BYTES="${SECOND_BRAIN_LOG_MAX_BYTES:-10485760}"
TOTAL=0
for f in "$SB_LOGS"/*.log; do
  [ -f "$f" ] || continue
  S="$(tamanho "$f")"
  TOTAL=$((TOTAL + S))
  if [ "$S" -gt "$MAX_BYTES" ]; then
    warn "$(basename "$f") com $((S / 1048576)) MB (acima do teto) — rotate-logs.sh resolve"
  fi
done
ok "$((TOTAL / 1024)) KB em .claude/data/logs/"

# --- 10. Hooks --------------------------------------------------------------
secao '10. Hooks'
HOOKS_ESPERADOS='session-start-context.sh pre-compact-flush.sh session-end-flush.sh flush-worker.sh heartbeat-run.sh notify.sh rotate-logs.sh protect-soul.sh guard-mcp-action.sh guard-bash.sh block-secrets.sh profile-boundary.sh'
N_HOOKS=0; N_HOOKS_RUIM=0
for h in $HOOKS_ESPERADOS; do
  N_HOOKS=$((N_HOOKS + 1))
  P="$SB_CODE/.claude/hooks/$h"
  if [ ! -f "$P" ]; then fail "hook ausente: $h"; N_HOOKS_RUIM=$((N_HOOKS_RUIM + 1))
  elif [ ! -x "$P" ]; then fail "hook sem bit de execução: $h (chmod +x)"; N_HOOKS_RUIM=$((N_HOOKS_RUIM + 1))
  fi
done
[ "$N_HOOKS_RUIM" -eq 0 ] && ok "os $N_HOOKS hooks presentes e executáveis"

SETTINGS="$SB_ROOT/.claude/settings.json"
for h in protect-soul guard-mcp-action guard-bash block-secrets profile-boundary; do
  grep -q "$h.sh" "$SETTINGS" 2>/dev/null || fail "$h.sh existe mas não está registrado no settings.json — hook não registrado não roda"
done

# --- 11. Git ----------------------------------------------------------------
secao '11. Git'
if git -C "$SB_ROOT" rev-parse --git-dir >/dev/null 2>&1; then
  # state/ entra junto desde a F2: o state dos ciclos não commitado é ciclo que
  # o container seguinte não vai enxergar.
  SUJO="$(git -C "$SB_ROOT" status --porcelain -- memory/ state/ | wc -l | tr -d ' ')"
  if [ "${SUJO:-0}" -gt 0 ]; then
    warn "$SUJO arquivo(s) de memory/ ou state/ não commitado(s) — registro no working tree se perde no próximo checkout. \`.claude/scripts/sync.sh finish\` resolve"
  else
    ok 'memory/ e state/ sem pendência de commit'
  fi
  AHEAD="$(git -C "$SB_ROOT" rev-list --count '@{u}..HEAD' 2>/dev/null || echo 0)"
  [ "${AHEAD:-0}" -gt 0 ] && info "$AHEAD commit(s) à frente do remoto (o repo é o backup — vale empurrar)"
else
  fail 'não é um repositório Git — não há backup'
fi

# --- 12. Camada de dados ----------------------------------------------------
secao '12. Camada de dados (_raw/ + ledger)'
RAW_DIR="$SB_ROOT/_raw"
MANIFEST="$RAW_DIR/manifest.ndjson"
if [ ! -d "$RAW_DIR" ]; then
  warn '_raw/ ausente — a camada de origem nunca foi montada'
elif [ ! -f "$MANIFEST" ]; then
  fail '_raw/ existe sem manifest.ndjson — arquivo sem manifest é arquivo que ninguém acha'
else
  # verify compara manifest x disco: sumiço, adulteração e órfão.
  # `while` atrás de pipe roda em subshell, e ali `fail` incrementaria um
  # contador que morre com o subshell — o doctor sairia 0 com ✘ na tela.
  # Por isso a saída passa por arquivo temporário, não por pipe.
  TMP_VERIFY="$(mktemp)"
  if (cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python \
        "$SB_CODE"/.claude/scripts/ingest.py verify >"$TMP_VERIFY" 2>&1); then
    ok "$(head -1 "$TMP_VERIFY")"
  else
    while IFS= read -r L; do
      case "$L" in
        *'✘'*) fail "$(printf '%s' "$L" | sed 's/^ *✘ *//')" ;;
        *'!'*) warn "$(printf '%s' "$L" | sed 's/^ *! *//')" ;;
      esac
    done < "$TMP_VERIFY"
  fi
  rm -f "$TMP_VERIFY"

  PEND="$(cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python \
      "$SB_CODE"/.claude/scripts/ingest.py status --pendentes 2>/dev/null | head -1)"
  case "$PEND" in
    'nada pendente'*) ok 'nada pendente de destilação' ;;
    '') : ;;
    *) info "$PEND — raw ingerido e não destilado não alimenta a memória" ;;
  esac
fi

if [ "$QUICK" -eq 0 ]; then
  LEDGER_INFO="$(cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python \
      .claude/scripts/ledger.py info 2>&1)"
  if printf '%s' "$LEDGER_INFO" | grep -q 'transacoes'; then
    N_TX="$(printf '%s' "$LEDGER_INFO" | grep transacoes | tr -s ' ' | cut -d' ' -f3)"
    ok "ledger acessível (${N_TX:-0} transação(ões))"
  else
    warn 'ledger inacessível — sem ele o relatório financeiro não sai. Confira: ledger.py info'
  fi
else
  info 'ledger não checado (--quick)'
fi

# --- 13. Grafo do cofre -----------------------------------------------------
# O modo de falha desta peça é silencioso por construção: nada quebra quando a
# rotina para de linkar. O cofre só vai ficando mais solto, e em três meses a
# memória volta a ser um monte de gaveta. O número aqui é o que denuncia.
secao '13. Grafo do cofre'

# campo_json lê arquivo, não string — o JSON vai para um temporário.
GRAFO="$SB_TMP/doctor-grafo-$$.json"
(cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python \
    "$SB_CODE"/.claude/scripts/graph.py status --json --sem-historico 2>/dev/null) > "$GRAFO"
if [ ! -s "$GRAFO" ]; then
  warn 'graph.py status não respondeu — sem ele não dá para saber se o cofre está conectando'
else
  G_NOS="$(campo_json "$GRAFO" nos)"
  G_ARE="$(campo_json "$GRAFO" arestas)"
  G_DEN="$(campo_json "$GRAFO" densidade)"
  G_ORF="$(campo_json "$GRAFO" orfaos)"
  G_PCT="$(campo_json "$GRAFO" orfaos_pct)"
  ok "grafo com ${G_NOS:-?} nós e ${G_ARE:-?} arestas (densidade ${G_DEN:-?})"

  # 15% é o ponto em que a fila de órfãos deixa de ser tratável em três por
  # ciclo de reflexão — passou disso, ela só cresce.
  if [ -n "$G_ORF" ] && [ "$G_ORF" -gt 0 ] 2>/dev/null; then
    if awk "BEGIN{exit !(${G_PCT:-0} > 15)}"; then
      warn "${G_ORF} nota(s) órfã(s) (${G_PCT}%) — a rotina parou de linkar. Rode: graph.py sugerir --orfaos"
    else
      info "${G_ORF} nota(s) órfã(s) (${G_PCT}%) — fila normal, a reflexão consome 3 por ciclo"
    fi
  else
    ok 'nenhuma nota órfã'
  fi

  # Tendência: densidade caindo é o sinal precoce, e só aparece na série.
  HIST="$SB_STATE_GIT/graph-historico.ndjson"
  if [ -f "$HIST" ] && [ "$(wc -l < "$HIST")" -ge 2 ]; then
    ANTES="$SB_TMP/doctor-grafo-antes-$$.json"
    tail -2 "$HIST" | head -1 > "$ANTES"
    D_ANTES="$(campo_json "$ANTES" densidade)"
    if [ -n "$D_ANTES" ] && awk "BEGIN{exit !(${G_DEN:-0} < $D_ANTES)}"; then
      warn "densidade caiu ($D_ANTES -> ${G_DEN}) — nota nova entrando sem aresta"
    else
      ok "densidade estável ou subindo (era $D_ANTES)"
    fi
  else
    info 'sem série histórica ainda — o status de cada reflexão vai construindo'
  fi
  rm -f "$SB_TMP/doctor-grafo-antes-$$.json" 2>/dev/null
fi
rm -f "$GRAFO" 2>/dev/null

# --- 14. Tarefas ------------------------------------------------------------
# Duas falhas silenciosas distintas. A primeira é a taxonomia divergindo — issue
# sem área, campo `Área` brigando com a label, item fechado que o projeto ainda
# mostra como aberto. A segunda é pior e não tem sintoma nenhum: o backlog parar
# de ser olhado. Um item vencido há duas semanas não reclama.
secao '14. Tarefas'

if [ "$QUICK" -eq 1 ]; then
  info 'tarefas não checadas (--quick) — vai à API do GitHub Projects'
else
  TAREFAS="$SB_TMP/doctor-tarefas-$$.json"
  (cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python \
      "$SB_CODE"/.claude/scripts/tarefas.py doctor --json 2>/dev/null) > "$TAREFAS"
  if [ ! -s "$TAREFAS" ]; then
    warn 'tarefas.py doctor não respondeu — token sem escopo `project`? Rode: tarefas.py doctor'
  else
    T_TOTAL="$(campo_json "$TAREFAS" total)"
    T_ABERTAS="$(campo_json "$TAREFAS" abertas)"
    T_PROB="$(grep -c '"codigo"' "$TAREFAS" 2>/dev/null || echo 0)"
    ok "projeto com ${T_TOTAL:-?} item(ns), ${T_ABERTAS:-?} aberto(s)"
    if [ "${T_PROB:-0}" -gt 0 ] 2>/dev/null; then
      warn "${T_PROB} divergência(s) na taxonomia — rode: tarefas.py doctor --reparar"
    else
      ok 'taxonomia consistente entre repo e projeto'
    fi
  fi
  rm -f "$TAREFAS" 2>/dev/null

  # Vencido é o que o backlog esconde melhor: ninguém abre o board para descobrir.
  VENCIDAS="$SB_TMP/doctor-vencidas-$$.txt"
  (cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python \
      "$SB_CODE"/.claude/scripts/tarefas.py pendente 2>/dev/null) > "$VENCIDAS"
  if grep -q '^🔴' "$VENCIDAS" 2>/dev/null; then
    warn "$(grep -c '^🔴' "$VENCIDAS") tarefa(s) com prazo vencido — rode: make tarefas-hoje"
  elif [ -s "$VENCIDAS" ] && ! grep -q 'nenhuma tarefa' "$VENCIDAS" 2>/dev/null; then
    info "$(grep -c '^' "$VENCIDAS") tarefa(s) vencendo em 48h"
  else
    ok 'nada vencido nem vencendo em 48h'
  fi
  rm -f "$VENCIDAS" 2>/dev/null
fi

# --- 15. Fontes de reunião --------------------------------------------------
# 1.376 reuniões e 4,2 milhões de palavras de transcrição entraram pelas Fases
# 10.9 e 10.10 e nunca tiveram bloco aqui. As duas fontes falham em silêncio por
# natureza: o parser deixa de entender um formato novo (o Gemini mudou o dele em
# 29/06 e 26 documentos pararam de parsear), um atalho do Drive devolve `{}` sem
# erro, uma página vem vazia na origem. Os dois `verificar` rodam sem rede e em
# menos de 0,3 s — barato o bastante para não precisar de guarda de `--quick`.
secao '15. Fontes de reunião'

for fonte in notion_reunioes:Notion gemini_notas:Gemini; do
  SCRIPT="${fonte%%:*}"
  ROTULO="${fonte##*:}"
  if [ ! -f "$SB_CODE/.claude/scripts/$SCRIPT.py" ]; then
    warn "$ROTULO: $SCRIPT.py ausente"
    continue
  fi
  TMP_REU="$(mktemp)"
  if (cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python \
        "$SB_CODE/.claude/scripts/$SCRIPT.py" verificar >"$TMP_REU" 2>&1); then
    ok "$ROTULO: $(grep -E 'reuni(ã|õ)' "$TMP_REU" | tail -1 | sed -e 's/^ *//' -e 's/^transcrição: //')"
  else
    # `verificar` sai 1 quando alguma das conferências não fecha, e nomeia o que
    # falta em vez de só contar. Repassar a linha inteira é o que faz a saída do
    # doctor ser acionável sem abrir o script.
    while IFS= read -r L; do
      case "$L" in
        *'✘'*|*'divergên'*|*'faltando'*|*'ausente'*)
          fail "$ROTULO: $(printf '%s' "$L" | sed -e 's/^ *[✘!] *//' -e 's/^ *//')" ;;
      esac
    done < "$TMP_REU"
    fail "$ROTULO: verificar saiu 1 — rode: $SCRIPT.py verificar"
  fi
  rm -f "$TMP_REU"
done

# O índice é o que faz a busca e o grafo enxergarem as reuniões; `_normalized/`
# fica fora do RAG de propósito, então sem ele o acervo é invisível ao cofre.
for idx in indice.md indice-gemini.md; do
  CAMINHO="$SB_MEMORY/trabalho/reunioes/$idx"
  if [ -f "$CAMINHO" ]; then
    ok "índice $idx presente ($(grep -c '^' "$CAMINHO") linhas)"
  else
    warn "índice $idx ausente — o acervo não aparece na busca. Rode: ${idx%%.*}"
  fi
done

# A captura incremental (reflect.md passo 6) grava `last_checked.reunioes_notion`
# e `last_checked.reunioes_gemini` no state de trabalho (reunião é trabalho,
# sempre). Ausência da chave não é falha — é "nunca rodou"; mais de 48h sem
# rodar já é esquisito o bastante para avisar, mesmo sem prazo vencido nenhum.
ST_TRABALHO="$SB_STATE_GIT/trabalho/ciclo.json"
[ -f "$ST_TRABALHO" ] || ST_TRABALHO="$SB_STATE/heartbeat-state-trabalho.json"
if [ -f "$ST_TRABALHO" ]; then
  for fonte in reunioes_notion:Notion reunioes_gemini:Gemini; do
    CHAVE="${fonte%%:*}"
    ROTULO="${fonte##*:}"
    TS="$(campo_json_aninhado "$ST_TRABALHO" last_checked "$CHAVE")"
    if [ -z "$TS" ]; then
      info "captura incremental de reuniões ($ROTULO): nunca rodou"
    else
      H="$(idade_h "$TS")"
      if [ "$H" -lt 0 ]; then
        info "captura incremental de reuniões ($ROTULO): último checkpoint $TS"
      elif [ "$H" -le 48 ]; then
        ok "captura incremental de reuniões ($ROTULO): há ${H}h ($TS)"
      else
        warn "captura incremental de reuniões ($ROTULO): há ${H}h sem rodar — reflect.md passo 6 não está capturando"
      fi
    fi
  done
fi

# --- 16. Navegador ----------------------------------------------------------
# A sessão de Chrome falha do jeito mais silencioso do sistema: o cookie expira
# do lado do servidor e a coleta seguinte devolve zero post — indistinguível de
# "não publicou nada". Sem este bloco, a série de métricas de conteúdo
# simplesmente para de crescer e ninguém repara.
secao '16. Navegador'

BROWSER_CLI="$SB_CODE/.claude/scripts/browser/cli.py"
BROWSER_PERFIL="$HOME/.config/second-brain/browser/chrome"
if [ "${CLAUDE_CODE_REMOTE:-}" = true ]; then
  # Decisão dele (2026-11-22): o coletor de LinkedIn é só local, no Mac.
  info 'navegador é só local (browser/README.md) — não se aplica na cloud'
elif [ ! -f "$BROWSER_CLI" ]; then
  info 'browser/cli.py ausente — a coleta web não está instalada'
else
  if [ -d "/Applications/Google Chrome.app" ]; then
    ok "Chrome instalado"
  else
    fail 'Google Chrome ausente. Rode: brew install --cask google-chrome'
  fi

  if (cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python -c 'import playwright' 2>/dev/null); then
    ok "playwright disponível"
  else
    fail "playwright ausente. Rode: uv add --project .claude/scripts 'playwright>=1.56'"
  fi

  # Lock preso é o que trava toda coleta seguinte, e o sintoma ("já há um
  # comando rodando") aponta para um processo que já morreu.
  BROWSER_LOCK="$HOME/.config/second-brain/browser/.lock"
  if [ -d "$BROWSER_LOCK" ]; then
    LOCK_PID="$(cat "$BROWSER_LOCK/pid" 2>/dev/null || echo '?')"
    if kill -0 "$LOCK_PID" 2>/dev/null; then
      info "há coleta em curso (pid $LOCK_PID)"
    else
      warn "lock órfão do navegador (pid $LOCK_PID já morreu). Rode: rm -rf '$BROWSER_LOCK'"
    fi
  fi

  if [ ! -d "$BROWSER_PERFIL/Default" ]; then
    warn 'perfil do navegador ainda não criado — nenhuma plataforma está logada. Rode:'
    info "# faça o login na janela que abrir, e feche-a ao terminar"
    info 'uv run --project .claude/scripts python .claude/scripts/browser/cli.py login linkedin'
  elif [ "$QUICK" -eq 1 ]; then
    # `status` não vai à rede; quem navega é `verificar`, e é esse que o
    # --quick pula.
    TMP_BR="$(cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python \
      "$BROWSER_CLI" status --json 2>/dev/null)"
    COM_COOKIE="$(printf '%s' "$TMP_BR" | jq -r '[.plataformas|to_entries[]|select(.value)|.key]|join(", ")' 2>/dev/null)"
    [ -n "$COM_COOKIE" ] && ok "perfil com cookie de: $COM_COOKIE" \
      || warn 'perfil existe, mas sem cookie de nenhuma plataforma conhecida'
  else
    TMP_BR="$(mktemp)"
    (cd "$SB_ROOT" && uv run --project "$SB_CODE"/.claude/scripts python "$BROWSER_CLI" verificar \
      >"$TMP_BR" 2>&1)
    while IFS= read -r L; do
      NOME="$(printf '%s' "$L" | sed -e 's/.*[✔✘] *//' -e 's/  *.*//')"
      case "$L" in
        *'✔'*) ok "sessão viva: $NOME" ;;
        # Plataforma em que ele nunca logou não é falha — é escolha. Avisar
        # sobre ela todo dia é o caminho mais curto para o doctor inteiro
        # virar ruído que se aprende a pular.
        *'sem cookie no perfil'*) info "$NOME: nunca logado neste perfil" ;;
        *'✘'*)
          warn "sessão caída: $NOME — a coleta vai voltar vazia. Rode:"
          info "uv run --project .claude/scripts python .claude/scripts/browser/cli.py login $(printf '%s' "$NOME" | tr 'A-Z' 'a-z')" ;;
      esac
    done < "$TMP_BR"
    rm -f "$TMP_BR"
  fi
fi

# --- Fecho ------------------------------------------------------------------
printf '\n\033[1m%s ✔  %s !  %s ✘\033[0m\n' "$N_OK" "$N_WARN" "$N_FAIL"
[ "$N_FAIL" -gt 0 ] && exit 1
exit 0
