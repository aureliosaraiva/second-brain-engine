#!/usr/bin/env bash
# PreToolUse — guard de comando de shell (Fase 7.3 do PRD).
#
# Por que existe: a `deny` do settings.json casa a string crua do comando, então
# `$(rm -rf ~)` e `/bin/rm -rf ~` escapam dela. Este hook normaliza antes de
# casar (ver guard_normalize) e cobre o que a lista de permissões não alcança.
#
# Duas decisões, não uma:
#   deny — irreversível ou fora do escopo do projeto. Não há caso legítimo.
#   ask  — destrutivo porém recuperável, ou atividade normal de desenvolvimento
#          que merece um humano olhando. Negar tudo aqui só ensinaria a
#          contornar o hook.
#
# Contrato: {tool_name, tool_input.command} em stdin. Exit 0 sempre.
# Matcher: Bash
#
# Teste manual:
#   echo '{"tool_name":"Bash","tool_input":{"command":"$(rm -rf ~)"}}' | .claude/hooks/guard-bash.sh
set -uo pipefail

GUARD_STDIN="$(cat 2>/dev/null || true)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/second-brain.sh
. "$SCRIPT_DIR/lib/second-brain.sh"
# shellcheck source=lib/guard.sh
. "$SCRIPT_DIR/lib/guard.sh"
guard_init "guard-bash"

[ "$GUARD_TOOL" = "Bash" ] || guard_allow

# guard_cmd extrai o comando com jq e, sem ele, por regex do próprio bash.
# Cair para "inspeciona o payload inteiro" seria falha ABERTA aqui: em
# {"command":"sudo id"} o `sudo` vem precedido de `:`, e todo padrão deste hook
# é ancorado em início de comando.
CMD="$(guard_cmd)"
[ -n "$CMD" ] || guard_allow

C="$(guard_normalize "$CMD")"
casa() { printf '%s' "$C" | grep -Eq "$1"; }

# Início de comando: começo da linha ou depois de separador/pipe/redireção.
INI='(^| |;|&|\||\(|\{)'

# --- Privilégio -------------------------------------------------------------
casa "${INI}sudo( |$)"        && guard_deny 'Escalada de privilégio (sudo) bloqueada. O segundo cérebro opera como o usuário e nada mais; se a tarefa precisa de root, é tarefa do Aurelio.' "sudo: $CMD"
casa "${INI}su( |$)"          && guard_deny 'Troca de usuário (su) bloqueada pela mesma razão que sudo.' "su: $CMD"
casa 'chmod [^;&|]*(777|a\+w|o\+w)' && guard_deny 'chmod 777 / world-writable bloqueado: abre o arquivo para qualquer processo da máquina.' "chmod aberto: $CMD"
casa 'chown [^;&|]*root'      && guard_deny 'chown para root bloqueado.' "chown root: $CMD"

# --- Destruição irreversível ------------------------------------------------
casa "${INI}dd [^;&|]*if="    && guard_deny 'dd bloqueado: sobrescreve dispositivo sem confirmação e sem volta.' "dd: $CMD"
casa "${INI}mkfs"             && guard_deny 'mkfs bloqueado: formata sistema de arquivos.' "mkfs: $CMD"
casa "${INI}shred"            && guard_deny 'shred bloqueado: apaga sem recuperação possível.' "shred: $CMD"
casa "${INI}gh repo delete"   && guard_deny 'gh repo delete bloqueado: apaga o repositório remoto inteiro.' "gh repo delete: $CMD"
casa 'git clean [^;&|]*-[a-zA-Z]*f' && guard_deny 'git clean -f bloqueado: apaga arquivo não rastreado, inclusive o que ainda não foi commitado. Use `git clean -n` para ver o que seria apagado e traga a lista.' "git clean: $CMD"
casa 'git reset [^;&|]*--hard' && guard_deny 'git reset --hard bloqueado: descarta trabalho não commitado sem aviso. Se precisa desfazer, `git stash` preserva.' "git reset --hard: $CMD"
casa 'git push [^;&|]*(--force|--force-with-lease|-f( |$))' && guard_deny 'git push --force bloqueado: reescreve histórico remoto.' "push force: $CMD"

# `rm -r` na raiz ou no home é categoricamente diferente de `rm -r` numa pasta
# de build do projeto. O primeiro nunca tem caso legítimo; o segundo tem.
#
# O `-r` tem de ser um TOKEN de opção do rm: precedido de espaço e feito só de letras
# (`-rf`, `-fR`, `-r`), ou `--recursive`, em qualquer posição (o GNU aceita opção
# depois do operando).
# A versão anterior, `rm [^;&|]*-[a-zA-Z]*r`, casava qualquer hífen seguido de "r" no
# resto da linha: em 2026-11-22 `rm $S/p2.tmp` pediu confirmação numa tarefa agendada
# por causa do `-user` de `/root/.claude/projects/-home-user-…` na mesma linha.
RM_R="${INI}rm( [^;&|]*)? +(-[a-zA-Z]*[rR][a-zA-Z]*|--recursive)( |$)"
if casa "$RM_R"; then
  casa "${INI}rm [^;&|]* (/|~|\\\$HOME)( |/?$)" \
    && guard_deny 'rm -r sobre / ou $HOME bloqueado.' "rm -r em raiz/home: $CMD"
  guard_ask 'rm -r é destrutivo e não tem desfazer. Confirme o alvo antes de liberar — e, se der, prefira mover para uma pasta temporária.' "rm -r: $CMD"
fi
casa 'find [^;&|]*-delete'    && guard_ask 'find -delete apaga tudo que casar o filtro, e o filtro erra fácil. Rode primeiro sem -delete e mostre a lista.' "find -delete: $CMD"
casa 'truncate [^;&|]*-s *0'  && guard_ask 'truncate -s 0 zera o arquivo no lugar.' "truncate: $CMD"
casa "${INI}gh pr close"      && guard_ask 'Fechar PR é ação visível para o time.' "gh pr close: $CMD"

# --- Agendamento (launchd) --------------------------------------------------
# A Fase 9 deu ao sistema um instalador de LaunchAgent, e com ele a capacidade
# de descarregar serviços do usuário. Descarregar um agente do próprio segundo
# cérebro é rotina; descarregar qualquer outro é mexer no login da máquina —
# backup, sincronização, VPN, agente do trabalho — e o sintoma aparece dias
# depois, quando algo simplesmente parou de rodar.
if casa "${INI}launchctl [^;&|]*(bootout|unload|remove|disable)"; then
  printf '%s' "$C" | grep -q 'com\.aureliosaraiva\.second-brain' \
    || guard_ask 'launchctl bootout/unload sobre um agente que não é do segundo cérebro. Confirme o label — um serviço de login descarregado por engano só dá sinal dias depois.' "launchctl em agente de terceiro: $CMD"
fi

# --- Exfiltração ------------------------------------------------------------
casa '(curl|wget)[^;&|]*\| *(ba|z|k)?sh' && guard_deny 'Baixar e executar direto (curl | sh) bloqueado: é execução de código não revisado vindo da rede.' "pipe para shell: $CMD"
casa "${INI}(nc|ncat|netcat|telnet)( |$)" && guard_deny 'Canal de rede cru (nc/telnet) bloqueado: é o caminho clássico de exfiltração.' "netcat: $CMD"
casa "${INI}(scp|rsync)[^;&|]*[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+:" && guard_ask 'Cópia para host remoto — confirme o destino.' "cópia remota: $CMD"

# curl/wget para host fora da allowlist. A lista está em allowed-hosts.txt,
# versionada, porque é ela que define o que conta como exfiltração.
if casa "${INI}(curl|wget)( |$)"; then
  HOSTS_FILE="$SCRIPT_DIR/allowed-hosts.txt"
  # Percorre PALAVRA a palavra, não por substring. Medido: com `grep -oE` solto,
  # `curl https://api.github.com -o /Users/aurelio.saraiva/out` era negado —
  # `aurelio.saraiva` casa a forma de um host e "saraiva" não é extensão de
  # arquivo conhecida. Exigir que a palavra INTEIRA seja um host descarta
  # qualquer coisa dentro de um caminho, que sempre começa por `/` ou `.`.
  for url in $C; do
    case "$url" in
      http://*|https://*) ;;
      [A-Za-z0-9]*.*)
        # Sem esquema explícito, três filtros antes de tratar como host:
        cand="${url%%/*}"
        case "$cand" in *.*) ;; *) continue ;; esac
        # 1. O que vem depois do último ponto tem de parecer TLD. Sem isto,
        #    uma palavra de texto terminada em ponto ("credencial.") vira host
        #    — aconteceu na própria Fase 7, ao editar este arquivo.
        tld="${cand##*.}"
        case "$tld" in
          [A-Za-z][A-Za-z]*) case "$tld" in *[!A-Za-z]*) continue ;; esac ;;
          # IPv4 cru (`curl 10.0.0.1/x`) não tem TLD e continua sendo host.
          [0-9]*) case "$cand" in *[!0-9.]*) continue ;; esac ;;
          *) continue ;;
        esac
        # 2. `curl -o saida.json https://…` tem duas palavras com ponto e só
        #    uma é host; extensão conhecida é nome de arquivo.
        case "$tld" in
          json|txt|md|sh|py|html|htm|xml|csv|log|yaml|yml|toml|zip|gz|tgz|tar|png|jpg|jpeg|pdf|db|jsonl|lock|cfg|ini|env) continue ;;
        esac ;;
      *) continue ;;
    esac
    host="${url#*://}"; host="${host%%/*}"; host="${host%%:*}"; host="${host%%\?*}"
    [ -n "$host" ] || continue
    ok=""
    if [ -r "$HOSTS_FILE" ]; then
      while IFS= read -r permitido; do
        case "$permitido" in ''|\#*) continue ;; esac
        case "$host" in "$permitido"|*".$permitido") ok=1; break ;; esac
      done < "$HOSTS_FILE"
    fi
    [ -n "$ok" ] || guard_deny "Requisição para \`$host\`, que não está em .claude/hooks/allowed-hosts.txt. Se o host é legítimo, acrescente-o à allowlist num commit à parte — não contorne o hook." "host fora da allowlist ($host): $CMD"
  done
fi

# --- Instalação -------------------------------------------------------------
# `ask`, não `deny`: instalar dependência é atividade normal e o Aurelio aprova
# na hora. Em processo headless (heartbeat, flush) não há quem aprove, e é
# exatamente ali que instalação silenciosa não deveria acontecer mesmo.
casa "${INI}(pip3?|pipx) install"                  && guard_ask 'Instalação de pacote Python — confirme o pacote e o ambiente.' "pip install: $CMD"
casa "${INI}(npm|pnpm|yarn) (install|add|i)( |$)"  && guard_ask 'Instalação de pacote Node — confirme.' "npm install: $CMD"
casa "${INI}brew (install|upgrade|uninstall)"      && guard_ask 'brew altera a máquina inteira, não só o projeto.' "brew: $CMD"
casa "${INI}uv (add|remove|pip install)"           && guard_ask 'uv add mexe no pyproject.toml e no uv.lock do RAG — confirme.' "uv add: $CMD"
casa "${INI}(gem|cargo) install"                   && guard_ask 'Instalação global de pacote — confirme.' "install global: $CMD"

guard_allow
