#!/usr/bin/env bash
# Helpers comuns dos hooks do segundo cérebro (Fase 2 do PRD).
# Este arquivo é `source`ado, nunca executado direto.
#
# Convenções que ele centraliza:
#   - resolução da raiz do projeto
#   - perfil ativo (trabalho | pessoal) — ver D16 do PRD
#   - fuso duplo Madrid / BRT — ver D9
#   - lock de arquivo sem flock (macOS não tem flock(1))

# --- Raiz do projeto --------------------------------------------------------
# ${CLAUDE_PROJECT_DIR} é injetado pelo Claude Code nos hooks. Fora dele
# (teste manual, worker desanexado), deriva do caminho deste arquivo.
# Sem o Claude Code, SECOND_BRAIN_ROOT diz onde está o vault quando o código
# mora em outro repositório (o engine).
if [ -n "${CLAUDE_PROJECT_DIR:-}" ] && [ -d "${CLAUDE_PROJECT_DIR}" ]; then
  SB_ROOT="$CLAUDE_PROJECT_DIR"
elif [ -n "${SECOND_BRAIN_ROOT:-}" ] && [ -d "${SECOND_BRAIN_ROOT}" ]; then
  SB_ROOT="$SECOND_BRAIN_ROOT"
else
  SB_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
fi

# Código e vault podem morar em repositórios diferentes. SB_CODE é a árvore que
# contém .claude/{scripts,hooks,prompts,deploy}; SB_ROOT é o vault. Os scripts
# Python recebem o vault por SECOND_BRAIN_ROOT.
SB_CODE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
export SECOND_BRAIN_ROOT="$SB_ROOT"

# Configuração do workspace (identificadores, nunca segredos): a variável de
# ambiente SECOND_BRAIN_<NOME> vence; depois <vault>/workspace/config.env.
sb_setting() { # $1 = NOME sem o prefixo, $2 = padrão
  local nome="SECOND_BRAIN_$1" v arq="$SB_ROOT/workspace/config.env"
  v="${!nome:-}"
  if [ -z "$v" ] && [ -f "$arq" ]; then
    v="$(sed -nE "s/^[[:space:]]*${nome}[[:space:]]*=[[:space:]]*//p" "$arq" | tail -1 | sed -E "s/^[\"']//; s/[\"'][[:space:]]*\$//")"
  fi
  printf '%s' "${v:-${2:-}}"
}

SB_MEMORY="$SB_ROOT/memory"
SB_DATA="$SB_ROOT/.claude/data"
# .claude/data/ é gitignored e, na cloud, zera a cada sessão. Fica aqui só o que
# não precisa sobreviver: stamp de dedup do flush, lock local, log de depuração,
# staging de ingestão. O que precisa — o state dos ciclos — mora em state/ (F2).
SB_STATE="$SB_DATA/state"
SB_LOCKS="$SB_DATA/locks"
SB_LOGS="$SB_DATA/logs"
SB_TMP="$SB_DATA/tmp"

# --- Perfil ativo -----------------------------------------------------------
# Declarado no `env` do settings.json de cada CLAUDE_CONFIG_DIR:
#   { "env": { "SECOND_BRAIN_PROFILE": "pessoal" } }
# Deliberadamente NÃO definido no settings.json do projeto: settings de projeto
# têm precedência sobre os do usuário e anulariam o marcador do perfil pessoal.
# Sem marcador, assume `trabalho` — o perfil primário desta máquina.
# Um vault com workspace/config.env é de um perfil só, e o arquivo vence a
# variável: abrir o vault pessoal numa sessão configurada para trabalho não pode
# fazê-lo escrever como trabalho. Sem o arquivo (vault legado), vale a variável.
SB_PROFILE=""
if [ -f "$SB_ROOT/workspace/config.env" ]; then
  SB_PROFILE="$(SECOND_BRAIN_PROFILE='' sb_setting PROFILE)"
fi
SB_PROFILE="${SB_PROFILE:-${SECOND_BRAIN_PROFILE:-trabalho}}"
case "$SB_PROFILE" in
  trabalho|pessoal) ;;
  *) SB_PROFILE="trabalho" ;;
esac

# --- Tempo ------------------------------------------------------------------
# O delta Madrid↔BRT oscila entre 4h e 5h ao longo do ano (D9). Nunca calcule
# offset: peça as duas horas ao `date` com TZ explícito.
SB_TZ_HOME="Europe/Madrid"
SB_TZ_WORK="America/Sao_Paulo"

sb_today()     { TZ="$SB_TZ_HOME" date +%F; }
sb_now_dual()  { printf '%s Madrid / %s BRT' "$(TZ="$SB_TZ_HOME" date +%H:%M)" "$(TZ="$SB_TZ_WORK" date +%H:%M)"; }
sb_epoch()     { date +%s; }

# Daily log do perfil ativo, do dia corrente no fuso de residência.
sb_daily_file() { printf '%s/%s/daily/%s.md' "$SB_MEMORY" "$SB_PROFILE" "$(sb_today)"; }

sb_mkdirs() { mkdir -p "$SB_STATE" "$SB_LOCKS" "$SB_LOGS" "$SB_TMP" 2>/dev/null || true; }

# --- State versionado (F2 do plano cloud) ------------------------------------
# Duas contas, cada uma em containers que somem. O state dos ciclos (o que já
# foi visto, quando foi a última reflexão, o último fechamento, o checkpoint das
# reuniões) tem de ir para o git, senão todo ciclo acha que tudo é novo.
#
#   state/<perfil>/ciclo.json    o state dos ciclos do perfil — um escritor só
#   state/<perfil>/runs.ndjson   uma linha por execução agendada (merge=union)
#   state/graph-historico.ndjson série da densidade do grafo (merge=union)
#
# Nada de segredo nem conteúdo de terceiro aqui: id, timestamp e faixa.
SB_STATE_GIT="$SB_ROOT/state"
SB_STATE_PERFIL="$SB_STATE_GIT/$SB_PROFILE"
sb_ciclo_file() { printf '%s/ciclo.json' "$SB_STATE_PERFIL"; }

# Migração única do Mac: o state antigo, se existir e o novo ainda não, é
# copiado para o lugar versionado. Na cloud não há o que migrar.
sb_migrar_state() {
  local antigo novo
  mkdir -p "$SB_STATE_PERFIL" 2>/dev/null || return 0
  antigo="$SB_STATE/heartbeat-state-$SB_PROFILE.json"; novo="$(sb_ciclo_file)"
  [ -f "$antigo" ] && [ ! -f "$novo" ] && cp "$antigo" "$novo"
  antigo="$SB_DATA/graph-historico.ndjson"; novo="$SB_STATE_GIT/graph-historico.ndjson"
  [ -f "$antigo" ] && [ ! -f "$novo" ] && cp "$antigo" "$novo"
  return 0
}

sb_log() {
  sb_mkdirs
  printf '[%s] [%s] %s\n' "$(date -u +%FT%TZ)" "${SB_LOG_TAG:-hook}" "$*" >> "$SB_LOGS/${SB_LOG_FILE:-second-brain.log}"
}

# --- Lock -------------------------------------------------------------------
# macOS não tem flock(1) — é util-linux. `mkdir` é atômico em qualquer POSIX e
# entrega a mesma garantia: ou o diretório é criado por você, ou já era de outro.
# Uso: sb_lock <nome> [timeout_s] ... sb_unlock
sb_lock() {
  local name="$1" timeout="${2:-30}" lock waited owner
  lock="$SB_LOCKS/$name.lock"
  waited=0
  sb_mkdirs
  while ! mkdir "$lock" 2>/dev/null; do
    # Lock órfão: dono registrado que não existe mais (worker morto, reboot).
    owner="$(cat "$lock/pid" 2>/dev/null || true)"
    if [ -n "$owner" ] && ! kill -0 "$owner" 2>/dev/null; then
      rm -rf "$lock" 2>/dev/null || true
      continue
    fi
    waited=$((waited + 1))
    if [ "$waited" -ge $((timeout * 5)) ]; then
      return 1
    fi
    sleep 0.2
  done
  printf '%s' "$$" > "$lock/pid" 2>/dev/null || true
  SB_HELD_LOCK="$lock"
  return 0
}

sb_unlock() {
  [ -n "${SB_HELD_LOCK:-}" ] && rm -rf "$SB_HELD_LOCK" 2>/dev/null
  SB_HELD_LOCK=""
  return 0
}
