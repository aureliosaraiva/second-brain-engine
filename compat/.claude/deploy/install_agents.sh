#!/usr/bin/env bash
# Instalação dos LaunchAgents do segundo cérebro (Fase 9 do PRD).
#
#   install_agents.sh status                 # o que está instalado e carregado
#   install_agents.sh install [alvo...]      # instala e carrega
#   install_agents.sh uninstall [alvo...]    # descarrega e remove
#
# Alvos: heartbeat, fechamento, logrotate, all (padrão: all).
#
# LaunchAgent é o caminho SECUNDÁRIO do heartbeat. O primário é `/loop` numa
# sessão viva (D2): zero infra, contexto acumulado, e você vê o que acontece.
# Instale o heartbeat aqui só para cobertura sem terminal — e nunca com um
# `/loop` do mesmo perfil rodando ao mesmo tempo, porque o lock de
# heartbeat-run.sh cobre dois runs headless, não headless contra sessão viva.
#
# O logrotate é independente e barato: não chama `claude`, não usa conector.
# Instalar só ele faz sentido mesmo com o heartbeat vivendo no `/loop`.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
TEMPLATES="$SCRIPT_DIR/launchd"
DEST="$HOME/Library/LaunchAgents"
PREFIX="com.aureliosaraiva.second-brain"
UID_NUM="$(id -u)"

ok()   { printf '  \033[32m✔\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
erro() { printf '  \033[31m✘\033[0m %s\n' "$*"; }

# --- PATH para o agente -----------------------------------------------------
# launchd não herda o PATH do login. Montar a partir do diretório real de cada
# binário é mais honesto que copiar o $PATH desta sessão, que pode carregar
# caminho de worktree e de ferramenta efêmera.
montar_path() {
  local p="" d
  for bin in claude uv gh git jq; do
    d="$(command -v "$bin" 2>/dev/null)" || continue
    d="$(dirname "$d")"
    case ":$p:" in *":$d:"*) ;; *) p="${p:+$p:}$d" ;; esac
  done
  for d in /opt/homebrew/bin /usr/local/bin /usr/bin /bin /usr/sbin /sbin; do
    case ":$p:" in *":$d:"*) ;; *) p="${p:+$p:}$d" ;; esac
  done
  printf '%s' "$p"
}

alvo_plist()   { printf '%s/%s.%s.plist' "$TEMPLATES" "$PREFIX" "$1"; }
destino_plist(){ printf '%s/%s.%s.plist' "$DEST" "$PREFIX" "$1"; }
label()        { printf '%s.%s' "$PREFIX" "$1"; }

carregado() { launchctl print "gui/$UID_NUM/$(label "$1")" >/dev/null 2>&1; }

# Resolve os placeholders do template num arquivo de destino e valida o XML.
# Separado de `instalar` para que `render` exercite exatamente o mesmo caminho
# sem tocar no launchd — é o que torna o instalador testável.
renderizar() {
  local nome="$1" dst="$2" tpl agent_path intervalos fechamento_int
  tpl="$(alvo_plist "$nome")"
  [ -f "$tpl" ] || { erro "template não existe: $tpl"; return 1; }

  # `|` como separador porque todo valor é caminho absoluto e conteria `/`.
  agent_path="$(montar_path)"
  # O bloco de horas é gerado, não substituído por string: converter a janela de
  # Madrid para o fuso do sistema é a única forma de o agendamento continuar certo
  # depois de uma viagem ou de uma virada de horário de verão.
  intervalos="$(intervalos_xml)" || { erro "falhou ao calcular o horário local"; return 1; }
  fechamento_int="$(printf '<dict>\n    <key>Hour</key><integer>%d</integer>\n    <key>Minute</key><integer>%d</integer>\n  </dict>' \
    "$((10#$(hora_local_de "$FECHAMENTO_MADRID")))" "$MINUTO")" \
    || { erro "falhou ao calcular o horário do fechamento"; return 1; }
  sed \
    -e "s|__PROJECT_DIR__|$PROJECT_DIR|g" \
    -e "s|__HOME__|$HOME|g" \
    -e "s|__PATH__|$agent_path|g" \
    "$tpl" > "$dst" || { erro "falhou ao escrever $dst"; return 1; }
  if grep -q '__CALENDAR_INTERVALS__\|__FECHAMENTO_INTERVAL__' "$dst"; then
    python3 - "$dst" "$intervalos" "$fechamento_int" <<'SUBST' || { erro "falhou ao injetar o horário"; return 1; }
import pathlib, sys
p = pathlib.Path(sys.argv[1])
p.write_text(p.read_text()
             .replace("__CALENDAR_INTERVALS__", sys.argv[2])
             .replace("__FECHAMENTO_INTERVAL__", sys.argv[3]), encoding="utf-8")
SUBST
  fi

  if grep -q '__GITHUB_TOKEN__' "$dst"; then
    python3 - "$dst" <<'SUBST2' || { erro "falhou ao injetar o GITHUB_TOKEN"; return 1; }
import os, pathlib, sys
p = pathlib.Path(sys.argv[1])
p.write_text(p.read_text().replace("__GITHUB_TOKEN__", os.environ.get("GITHUB_TOKEN", "")),
             encoding="utf-8")
SUBST2
    if [ -z "${GITHUB_TOKEN:-}" ]; then
      warn "GITHUB_TOKEN nao esta definido neste shell -- instalando sem ele"
      warn "  gh e tarefas.py continuam mudos no ciclo headless ate voce exportar"
      warn "  GITHUB_TOKEN (onde o shell interativo ja exporta) e reinstalar"
    fi
  fi

  if grep -q '__[A-Z_]*__' "$dst"; then
    erro "sobrou placeholder não resolvido em $dst"
    return 1
  fi

  # plutil pega XML quebrado antes de o launchd engolir em silêncio.
  if command -v plutil >/dev/null 2>&1; then
    plutil -lint "$dst" >/dev/null 2>&1 || { erro "plist inválido: $dst"; return 1; }
  fi
  # Credencial em texto puro dentro deste arquivo recebe a mesma protecao
  # de permissao que as demais credenciais locais do projeto.
  chmod 600 "$dst" 2>/dev/null || true
  return 0
}

# A janela dele é em Madrid; o launchd só entende o fuso do SISTEMA, e o fuso da
# máquina muda quando ele viaja (medido: -03 em 16/09, +02 em 18/09). Por isso as
# horas são CALCULADAS na instalação, não escritas no template — número fixo ali
# fica errado na próxima viagem, e o erro é silencioso: ciclo fora da janela
# encerra com HEARTBEAT_OK, que é sucesso.
JANELA_MADRID_INICIO=13
JANELA_MADRID_FIM=19
MINUTO=7
FECHAMENTO_MADRID=5   # 05:07 Madrid — de madrugada, depois do último ciclo do dia

# Uma hora de Madrid -> a hora local equivalente, hoje. Por epoch, nunca por
# aritmética de offset: o delta muda com o horário de verão dos dois lados.
hora_local_de() {
  local epoch
  epoch="$(TZ=Europe/Madrid date -j -f '%Y-%m-%d %H:%M' \
    "$(TZ=Europe/Madrid date +%Y-%m-%d) $(printf '%02d' "$1"):$(printf '%02d' "$MINUTO")" +%s 2>/dev/null)" || return 1
  date -r "$epoch" +%H
}

# Converte cada hora da janela Madrid para a hora local equivalente, hoje.
horas_locais() {
  local h epoch hoje
  hoje="$(TZ=Europe/Madrid date +%Y-%m-%d)"
  for h in $(seq "$JANELA_MADRID_INICIO" "$JANELA_MADRID_FIM"); do
    epoch="$(TZ=Europe/Madrid date -j -f '%Y-%m-%d %H:%M' \
      "$hoje $(printf '%02d' "$h"):$(printf '%02d' "$MINUTO")" +%s 2>/dev/null)" || return 1
    date -r "$epoch" +%H
  done
}

# Bloco XML do StartCalendarInterval, com a hora Madrid em comentário ao lado.
intervalos_xml() {
  local locais m=$JANELA_MADRID_INICIO
  locais="$(horas_locais)" || return 1
  printf '<array>\n'
  while read -r hl; do
    printf '    <dict><key>Hour</key><integer>%d</integer><key>Minute</key><integer>%d</integer></dict>  <!-- %02d:%02d Madrid -->\n' \
      "$((10#$hl))" "$MINUTO" "$m" "$MINUTO"
    m=$((m + 1))
  done <<< "$locais"
  printf '  </array>'
}

# Imprime as duas colunas. É o que torna visível um desalinho de fuso — inclusive
# o que aparece sozinho depois de uma viagem, sem ninguém ter mexido em nada.
horario_efetivo() {
  local nome="$1" dst="$2" horas="" h epoch madrid="" hoje
  [ "$nome" = "heartbeat" ] || [ "$nome" = "fechamento" ] || return 0
  [ -f "$dst" ] || return 0
  horas="$(grep -oE '<key>Hour</key><integer>[0-9]+' "$dst" | grep -oE '[0-9]+$' | tr '\n' ' ')"
  [ -n "$horas" ] || return 0
  hoje="$(date +%Y-%m-%d)"
  for h in $horas; do
    epoch="$(date -j -f '%Y-%m-%d %H:%M' "$hoje $(printf '%02d' "$((10#$h))"):$(printf '%02d' "$MINUTO")" +%s 2>/dev/null)" \
      && madrid="$madrid$(TZ=Europe/Madrid date -r "$epoch" +%H) " \
      || madrid="$madrid?? "
  done
  # Toda linha de prosa começa com `#`: a saída inteira desta função é colável sem
  # efeito colateral, e só o comando de correção executa.
  printf '  \033[2m#\033[0m dispara  %s(%s, fuso do sistema)\n' "$horas" "$(date +%Z)"
  printf '  \033[2m#\033[0m =        %s(Europe/Madrid)\n' "$madrid"
  # Cada agente tem a própria régua, e aplicar a do heartbeat aos dois produz
  # alarme falso permanente: o fechamento dispara uma hora só (05 Madrid) e
  # jamais bateria com a janela 13-19. Medido em 2026-09-21, com o fechamento
  # instalado e CORRETO sendo acusado de desalinho.
  local esperado
  if [ "$nome" = "heartbeat" ]; then
    esperado="$(seq -f '%02g' $JANELA_MADRID_INICIO $JANELA_MADRID_FIM | tr '\n' ' ' | sed 's/ $//')"
  else
    esperado="$(printf '%02d' "$FECHAMENTO_MADRID")"
  fi
  if [ "${madrid% }" != "$esperado" ]; then
    # Bloco inteiro seguro de colar. Duas tentativas anteriores falharam: primeiro
    # "\`install\` de novo corrige" (e `install` É um binário do macOS, que respondeu
    # com usage), depois a prosa junto do comando (`zsh: command not found: a`).
    # A prosa vai como comentário shell, então colar as três linhas executa só a
    # terceira. Medido as duas vezes, em 2026-09-18, com ele colando de verdade.
    printf '  \033[33m#\033[0m %s\n' "desalinho de fuso: o horário instalado não é mais $esperado Madrid"
    printf '  \033[33m#\033[0m %s\n' "a máquina mudou de fuso desde a instalação. Para corrigir, rode:"
    printf '  %s/.claude/deploy/install_agents.sh install %s\n' "$PROJECT_DIR" "$nome"
  fi
}

instalar() {
  local nome="$1" dst lbl
  dst="$(destino_plist "$nome")"
  lbl="$(label "$nome")"

  # Os dois agentes que chamam `claude` falhariam a cada disparo sem ele no PATH;
  # o logrotate é shell puro e não precisa.
  if { [ "$nome" = "heartbeat" ] || [ "$nome" = "fechamento" ]; } && ! command -v claude >/dev/null 2>&1; then
    erro "\`claude\` não está no PATH — o agente do $nome carregaria e falharia a cada disparo"
    return 1
  fi

  mkdir -p "$DEST" "$PROJECT_DIR/.claude/data/logs"
  renderizar "$nome" "$dst" || return 1

  # bootout antes de bootstrap: reinstalar por cima sem descarregar deixa a
  # definição antiga viva até o próximo logout. Erro aqui é esperado quando o
  # agente ainda não estava carregado.
  launchctl bootout "gui/$UID_NUM/$lbl" >/dev/null 2>&1 || true

  if launchctl bootstrap "gui/$UID_NUM" "$dst" 2>/dev/null; then
    ok "$lbl instalado e carregado"
    horario_efetivo "$nome" "$dst"
  else
    erro "$lbl copiado para $dst mas o bootstrap falhou — veja \`launchctl print gui/$UID_NUM/$lbl\`"
    return 1
  fi
  return 0
}

desinstalar() {
  local nome="$1" dst lbl
  dst="$(destino_plist "$nome")"
  lbl="$(label "$nome")"

  launchctl bootout "gui/$UID_NUM/$lbl" >/dev/null 2>&1 || true
  if [ -f "$dst" ]; then
    rm -f "$dst" && ok "$lbl descarregado e removido"
  else
    warn "$lbl não estava instalado"
  fi
  return 0
}

estado() {
  local nome="$1" dst lbl
  dst="$(destino_plist "$nome")"
  lbl="$(label "$nome")"
  if [ ! -f "$dst" ]; then
    printf '  %-12s não instalado\n' "$nome"
  elif carregado "$nome"; then
    printf '  %-12s instalado e carregado (%s)\n' "$nome" "$dst"
    horario_efetivo "$nome" "$dst"
  else
    printf '  %-12s instalado mas NÃO carregado — \`install\` de novo resolve\n' "$nome"
  fi
}

# --- Entrada ----------------------------------------------------------------
ACAO="${1:-status}"
shift 2>/dev/null || true
ALVOS=("$@")
if [ "${#ALVOS[@]}" -eq 0 ] || [ "${ALVOS[0]}" = "all" ]; then
  ALVOS=(heartbeat fechamento logrotate)
fi

for a in "${ALVOS[@]}"; do
  case "$a" in
    heartbeat|fechamento|logrotate) ;;
    *) erro "alvo desconhecido: $a (use heartbeat, fechamento, logrotate ou all)"; exit 2 ;;
  esac
done

RC=0
case "$ACAO" in
  install)
    printf 'Instalando LaunchAgents (uid %s)\n' "$UID_NUM"
    for a in "${ALVOS[@]}"; do instalar "$a" || RC=1; done
    printf '\nLogs em %s/.claude/data/logs/\n' "$PROJECT_DIR"
    ;;
  uninstall)
    printf 'Removendo LaunchAgents (uid %s)\n' "$UID_NUM"
    for a in "${ALVOS[@]}"; do desinstalar "$a" || RC=1; done
    ;;
  status)
    printf 'LaunchAgents do segundo cérebro (uid %s)\n' "$UID_NUM"
    for a in heartbeat fechamento logrotate; do estado "$a"; done
    ;;
  render)
    # Mostra o plist já resolvido, sem instalar nada. Serve para conferir os
    # caminhos absolutos e o PATH antes de entregar o arquivo ao launchd.
    #
    # Tarefa #42 mudou o que este comando carrega: heartbeat e fechamento agora
    # têm GITHUB_TOKEN em texto puro no arquivo renderizado. Um `cat` cru
    # imprimiria o segredo na tela (e em qualquer transcript/log de quem
    # chamou este script) — então a linha do valor é redigida antes de exibir,
    # nunca antes de escrever: o arquivo em disco continua com o valor real.
    TMP="$(mktemp -t sb-plist)"
    for a in "${ALVOS[@]}"; do
      renderizar "$a" "$TMP" && {
        printf '\n===== %s =====\n' "$(label "$a")"
        awk '
          /<key>GITHUB_TOKEN<\/key>/ { print; getline; print "    <string>***REDIGIDO***</string>"; next }
          { print }
        ' "$TMP"
      } || RC=1
    done
    rm -f "$TMP"
    ;;
  *)
    printf 'uso: install_agents.sh {status|install|uninstall|render} [heartbeat|fechamento|logrotate|all]\n'
    RC=2
    ;;
esac

exit "$RC"
