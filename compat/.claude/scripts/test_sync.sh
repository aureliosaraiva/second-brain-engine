#!/usr/bin/env bash
# Suíte do protocolo de sync (F1 do plano cloud).
#
# Monta um repositório bare local e dois clones — conta T (trabalho) e conta P
# (pessoal) — e faz os dois escreverem ao mesmo tempo, de verdade. Sem rede e
# sem tocar no repositório real.
#
#   .claude/scripts/test_sync.sh        # -v imprime também o que passa
set -uo pipefail

AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SYNC="$AQUI/sync.sh"
GUARD="$AQUI/../hooks/sync-stop-guard.sh"
VERBOSO=""; [ "${1:-}" = "-v" ] && VERBOSO=1
OK=0; ERRO=0

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
export SB_SYNC_BACKOFF=0 SB_SYNC_TAREFA=0 SB_SYNC_REGERAR=0 SB_SYNC_TENTATIVAS=3
export SB_SYNC_HOOK=1 SB_SYNC_ENFORCE=1
unset CLAUDE_CODE_REMOTE
export GIT_CONFIG_GLOBAL="$TMP/gitconfig" GIT_CONFIG_NOSYSTEM=1
git config --global user.name teste; git config --global user.email teste@x
git config --global init.defaultBranch main
git config --global advice.detachedHead false

confere() { # $1 = descrição, $2… = comando que deve sair 0
  local d="$1"; shift
  if "$@" >/dev/null 2>&1; then OK=$((OK + 1)); [ -n "$VERBOSO" ] && printf '  ok     %s\n' "$d"
  else ERRO=$((ERRO + 1)); printf '  FALHA  %s\n' "$d"; fi
}
titulo() { printf '\n%s\n' "$1"; }

# Conta T e conta P: mesmo repositório, perfis diferentes.
T() { SECOND_BRAIN_PROFILE=trabalho SB_REPO_DIR="$TMP/t" "$SYNC" "$@"; }
P() { SECOND_BRAIN_PROFILE=pessoal  SB_REPO_DIR="$TMP/p" "$SYNC" "$@"; }
gt() { git -C "$TMP/t" "$@"; }
gp() { git -C "$TMP/p" "$@"; }

novo_cenario() {
  rm -rf "$TMP/remoto.git" "$TMP/semente" "$TMP/t" "$TMP/p"
  git init -q --bare "$TMP/remoto.git"
  git init -q "$TMP/semente"
  local s="$TMP/semente"
  mkdir -p "$s/memory/trabalho/daily" "$s/memory/pessoal/daily" "$s/_raw" "$s/.claude"
  cp "$AQUI/../../.gitattributes" "$s/.gitattributes"
  printf '.claude/data/\n' > "$s/.gitignore"
  printf '# MEMORY\n\nlinha de decisão: original\n\nfim\n' > "$s/memory/MEMORY.md"
  printf '# Tarefas (gerado)\n\n- #1 original\n' > "$s/memory/tarefas.md"
  printf '# 2026-10-31\n\n- abertura\n' > "$s/memory/trabalho/daily/2026-10-31.md"
  printf '{"evento":"ingestao","id":"a"}\n' > "$s/_raw/manifest.ndjson"
  printf '{"current_branch":"main"}\n' > "$s/.claude/context.json"
  printf 'echo v1\n' > "$s/.claude/x.sh"
  git -C "$s" add -A && git -C "$s" commit -q -m semente
  git -C "$s" push -q "$TMP/remoto.git" main
  git clone -q "$TMP/remoto.git" "$TMP/t"
  git clone -q "$TMP/remoto.git" "$TMP/p"
}

remoto_tem() { git -C "$TMP/remoto.git" show "main:$1" | grep -qF -- "$2"; }

# ============================================================================
titulo "start — o hook só sincroniza a main"
# ============================================================================
novo_cenario
gt checkout -q -b feature
printf 'x\n' >> "$TMP/t/memory/MEMORY.md"
T start --hook > "$TMP/out" 2>&1
confere "hook em branch de feature não muda de branch"      test "$(gt symbolic-ref --short HEAD)" = feature
confere "hook em branch de feature não commita nada"        test -n "$(gt status --porcelain)"
confere "hook em branch de feature sai 0"                   T start --hook

novo_cenario
printf -- '- edição local em andamento\n' >> "$TMP/t/memory/trabalho/daily/2026-10-31.md"
SB_SYNC_HOOK= T start --hook >/dev/null 2>&1
confere "fora da cloud o hook não commita edição local"     test -n "$(gt status --porcelain)"
confere "fora da cloud o Stop não cobra push"               test -z "$(cd "$TMP/t" && printf '{}' | SB_SYNC_ENFORCE= SB_REPO_DIR="$TMP/t" "$GUARD")"
confere "na cloud o Stop cobra"                             sh -c "cd '$TMP/t' && printf '{}' | SB_SYNC_ENFORCE= CLAUDE_CODE_REMOTE=true SB_REPO_DIR='$TMP/t' '$GUARD' | grep -q block"

novo_cenario
mkdir -p "$TMP/p/memory/pessoal/daily"
printf -- '- da conta P\n' > "$TMP/p/memory/pessoal/daily/2026-10-31.md"
P finish --mensagem "chore(memory): p" >/dev/null 2>&1
T start --hook > "$TMP/out" 2>&1
confere "start traz o commit da outra conta"                test -f "$TMP/t/memory/pessoal/daily/2026-10-31.md"
confere "start no hook imprime a linha de contexto"         grep -q 'Sync: `main` atualizada' "$TMP/out"

# ============================================================================
titulo "finish — append-only se resolve por union"
# ============================================================================
novo_cenario
printf -- '- linha T\n' >> "$TMP/t/memory/trabalho/daily/2026-10-31.md"
printf -- '- linha P\n' >> "$TMP/p/memory/trabalho/daily/2026-10-31.md"
printf '{"evento":"ingestao","id":"t1"}\n' >> "$TMP/t/_raw/manifest.ndjson"
printf '{"evento":"ingestao","id":"p1"}\n' >> "$TMP/p/_raw/manifest.ndjson"
T finish --mensagem "chore(memory): t" >/dev/null 2>&1
P finish --mensagem "chore(memory): p" > "$TMP/out" 2>&1; rc=$?
confere "segundo finish sai 0 depois do rebase"             test "$rc" = 0
confere "daily log tem a linha de T"                        remoto_tem memory/trabalho/daily/2026-10-31.md '- linha T'
confere "daily log tem a linha de P"                        remoto_tem memory/trabalho/daily/2026-10-31.md '- linha P'
confere "manifest tem os dois eventos"                      sh -c "git -C '$TMP/remoto.git' show main:_raw/manifest.ndjson | grep -c ingestao | grep -qx 3"
confere "nenhuma branch de conflito"                        test -z "$(git -C "$TMP/remoto.git" branch --list 'conflito/*')"
confere "commit leva o trailer da Creditas"                 sh -c "git -C '$TMP/remoto.git' log -1 --format=%B main | grep -qx 'AI-Assisted: yes'"
confere "commit leva o perfil que escreveu"                 sh -c "git -C '$TMP/remoto.git' log -1 --format=%B main | grep -qx 'Profile: pessoal'"
confere "clone P terminou limpo e igual ao remoto"          test -z "$(gp status --porcelain)" -a "$(gp rev-parse HEAD)" = "$(git -C "$TMP/remoto.git" rev-parse main)"

# ============================================================================
titulo "finish — arquivo gerado fica com o remoto, o resto do commit sobrevive"
# ============================================================================
novo_cenario
printf -- '- #2 visto por T\n' >> "$TMP/t/memory/tarefas.md"
printf -- '- #3 visto por P\n' >> "$TMP/p/memory/tarefas.md"
printf -- '- P também escreveu no log\n' >> "$TMP/p/memory/trabalho/daily/2026-10-31.md"
T finish >/dev/null 2>&1
P finish > "$TMP/out" 2>&1; rc=$?
confere "gerado em conflito não escala"                     test "$rc" = 0
confere "gerado ficou com a versão do remoto (T)"           remoto_tem memory/tarefas.md '#2 visto por T'
confere "a versão de P do gerado foi descartada"            sh -c "! git -C '$TMP/remoto.git' show main:memory/tarefas.md | grep -q '#3'"
confere "o resto do commit de P chegou"                     remoto_tem memory/trabalho/daily/2026-10-31.md 'P também escreveu'

# ============================================================================
titulo "finish — memória curada em conflito escala, e nada se perde"
# ============================================================================
novo_cenario
perl -pi -e 's/original/versão de T/' "$TMP/t/memory/MEMORY.md"
perl -pi -e 's/original/versão de P/' "$TMP/p/memory/MEMORY.md"
T finish >/dev/null 2>&1
P finish > "$TMP/out" 2>&1; rc=$?
BR="$(git -C "$TMP/remoto.git" branch --list 'conflito/pessoal/*' | tr -d ' *')"
confere "curado em conflito sai 1"                          test "$rc" = 1
confere "a saída anuncia CONFLITO_ESCALADO"                 grep -q '^CONFLITO_ESCALADO conflito/pessoal/' "$TMP/out"
confere "a branch conflito/pessoal/… subiu"                 test -n "$BR"
confere "o trabalho de P está na branch"                    sh -c "git -C '$TMP/remoto.git' show '$BR:memory/MEMORY.md' | grep -q 'versão de P'"
confere "a main do remoto ficou com T, intacta"             remoto_tem memory/MEMORY.md 'versão de T'
confere "o clone P voltou a espelhar o remoto"              test "$(gp rev-parse HEAD)" = "$(git -C "$TMP/remoto.git" rev-parse main)"
confere "o clone P não ficou com rebase em curso"           test ! -d "$TMP/p/.git/rebase-merge"

titulo "finish --deixar-conflito — o agente faz o merge lendo os dois lados"
novo_cenario
perl -pi -e 's/original/versão de T/' "$TMP/t/memory/MEMORY.md"
perl -pi -e 's/original/versão de P/' "$TMP/p/memory/MEMORY.md"
T finish >/dev/null 2>&1
P finish --deixar-conflito > "$TMP/out" 2>&1; rc=$?
confere "sai 3 e deixa o rebase em curso"                   test "$rc" = 3 -a -d "$TMP/p/.git/rebase-merge"
P finish > "$TMP/out2" 2>&1; rc=$?
confere "finish com marcador ainda presente recusa (3)"     test "$rc" = 3
printf '# MEMORY\n\nlinha de decisão: versão de T, com o acréscimo de P\n\nfim\n' > "$TMP/p/memory/MEMORY.md"
gp add memory/MEMORY.md
P finish > "$TMP/out3" 2>&1; rc=$?
confere "depois do merge manual, finish sai 0"              test "$rc" = 0
confere "a main tem o merge"                                remoto_tem memory/MEMORY.md 'com o acréscimo de P'

# ============================================================================
titulo "start — recupera o que a sessão anterior deixou sem commit"
# ============================================================================
novo_cenario
printf -- '- deixado para trás\n' >> "$TMP/p/memory/trabalho/daily/2026-10-31.md"
P start > "$TMP/out" 2>&1; rc=$?
confere "start sai 0"                                       test "$rc" = 0
confere "o resto da sessão morta subiu"                     remoto_tem memory/trabalho/daily/2026-10-31.md 'deixado para trás'
confere "o commit diz que é recuperação"                    sh -c "git -C '$TMP/remoto.git' log -1 --format=%s main | grep -q recover"

# ============================================================================
titulo "finish — código nunca entra sem pathspec; ruído do harness é descartado"
# ============================================================================
novo_cenario
printf 'echo v2\n' > "$TMP/p/.claude/x.sh"
printf '{"current_branch":"outra"}\n' > "$TMP/p/.claude/context.json"
printf -- '- dado\n' >> "$TMP/p/memory/trabalho/daily/2026-10-31.md"
P finish > "$TMP/out" 2>&1
confere "o dado subiu"                                      remoto_tem memory/trabalho/daily/2026-10-31.md '- dado'
confere "o código não subiu"                                remoto_tem .claude/x.sh 'echo v1'
confere "o finish avisa que ficou código de fora"           grep -q 'ficou fora do commit' "$TMP/out"
confere "context.json voltou ao commit"                     sh -c "grep -q main '$TMP/p/.claude/context.json'"
P finish .claude/x.sh --mensagem "fix(agent): x" >/dev/null 2>&1
confere "com pathspec explícito, o código sobe"             remoto_tem .claude/x.sh 'echo v2'

# ============================================================================
titulo "lease — workflow pesado roda numa sessão só"
# ============================================================================
novo_cenario
T lease adquirir reunioes > "$TMP/out" 2>&1; rc=$?
confere "T pega o lease"                                    test "$rc" = 0 -a "$(cat "$TMP/out" | grep -c LEASE_OK)" = 1
confere "o lease está no remoto"                            sh -c "git -C '$TMP/remoto.git' show main:state/trabalho/lease/reunioes.json >/dev/null"
# Mesma conta, outra sessão: outro container.
mv "$TMP/p" "$TMP/p0"; git clone -q "$TMP/remoto.git" "$TMP/p"
SECOND_BRAIN_PROFILE=trabalho SB_REPO_DIR="$TMP/p" "$SYNC" lease adquirir reunioes > "$TMP/out" 2>&1; rc=$?
confere "outra sessão da mesma conta recebe 10"             test "$rc" = 10
confere "e a saída diz LEASE_OCUPADO"                       grep -q '^LEASE_OCUPADO reunioes' "$TMP/out"
printf -- '- lote 1 de reuniões\n' >> "$TMP/t/memory/trabalho/daily/2026-10-31.md"
T finish --manter-lease >/dev/null 2>&1
confere "commit intermediário sobe o trabalho"              remoto_tem memory/trabalho/daily/2026-10-31.md 'lote 1'
confere "e com --manter-lease o lease continua no remoto"   sh -c "git -C '$TMP/remoto.git' show main:state/trabalho/lease/reunioes.json >/dev/null"
printf -- '- reuniões ingeridas\n' >> "$TMP/t/memory/trabalho/daily/2026-10-31.md"
T finish >/dev/null 2>&1
confere "finish libera o lease no mesmo commit do trabalho" sh -c "! git -C '$TMP/remoto.git' show main:state/trabalho/lease/reunioes.json 2>/dev/null"
SECOND_BRAIN_PROFILE=trabalho SB_REPO_DIR="$TMP/p" "$SYNC" lease adquirir reunioes > "$TMP/out" 2>&1; rc=$?
confere "liberado, a outra sessão consegue"                 test "$rc" = 0
rm -rf "$TMP/p0"

novo_cenario
T lease adquirir financas --minutos 0 >/dev/null 2>&1
SECOND_BRAIN_PROFILE=trabalho SB_REPO_DIR="$TMP/p" "$SYNC" lease adquirir financas > "$TMP/out" 2>&1; rc=$?
confere "lease expirado é livre (sessão morta não trava)"   test "$rc" = 0

titulo "lease — corrida: o push decide quem chegou primeiro"
novo_cenario
# P escreve um lease "dele" localmente, sem ver o de T; T publica primeiro.
mkdir -p "$TMP/p/state/trabalho/lease"
printf '{"workflow":"reunioes","sessao":"sessao-de-p","expira":%s}\n' "$(( $(date +%s) + 3600 ))" > "$TMP/p/state/trabalho/lease/reunioes.json"
T lease adquirir reunioes >/dev/null 2>&1
SECOND_BRAIN_PROFILE=trabalho SB_REPO_DIR="$TMP/p" "$SYNC" finish state >/dev/null 2>&1; rc=$?
DONO="$(git -C "$TMP/remoto.git" show main:state/trabalho/lease/reunioes.json | sed -nE 's/.*"sessao":"([^"]*)".*/\1/p')"
confere "o conflito de lease não escala"                    test "$rc" = 0
confere "venceu quem chegou primeiro ao remoto (T)"         test "$DONO" != "sessao-de-p" -a -n "$DONO"

# ============================================================================
titulo "state versionado (F2) — o ciclo seguinte, em outro container, enxerga o anterior"
# ============================================================================
novo_cenario
T start >/dev/null 2>&1
mkdir -p "$TMP/t/state/trabalho"
printf '{"schema_version":1,"seen":["slack:1730380000.000100"],"last_reflection":"2026-10-31"}\n' > "$TMP/t/state/trabalho/ciclo.json"
T finish --tarefa heartbeat --mensagem "chore(memory): heartbeat" > "$TMP/out" 2>&1; rc=$?
confere "finish --tarefa sai 0"                             test "$rc" = 0
confere "o state do ciclo subiu"                            remoto_tem state/trabalho/ciclo.json 'slack:1730380000.000100'
confere "a execução ficou registrada em runs.ndjson"        remoto_tem state/trabalho/runs.ndjson '"tarefa":"heartbeat"'
confere "o registro tem início (do start) e fim"            sh -c "git -C '$TMP/remoto.git' show main:state/trabalho/runs.ndjson | grep -qE '\"inicio\":\"20[0-9-]+T[0-9:]+Z\",\"fim\":\"20'"
confere "registro e trabalho estão no mesmo commit"         sh -c "git -C '$TMP/remoto.git' show --name-only --format= main | grep -qx state/trabalho/ciclo.json && git -C '$TMP/remoto.git' show --name-only --format= main | grep -qx state/trabalho/runs.ndjson"
# Container novo da mesma conta: o que o anterior viu já está visto.
git clone -q "$TMP/remoto.git" "$TMP/t2"
SECOND_BRAIN_PROFILE=trabalho SB_REPO_DIR="$TMP/t2" "$SYNC" start >/dev/null 2>&1
confere "o container seguinte recebe o seen do anterior"    grep -q 'slack:1730380000.000100' "$TMP/t2/state/trabalho/ciclo.json"
rm -rf "$TMP/t2"

novo_cenario
# Duas sessões do mesmo perfil terminam ao mesmo tempo: as duas linhas ficam.
git clone -q "$TMP/remoto.git" "$TMP/t2"
T finish --tarefa heartbeat >/dev/null 2>&1
SECOND_BRAIN_PROFILE=trabalho SB_REPO_DIR="$TMP/t2" "$SYNC" finish --tarefa reunioes > "$TMP/out" 2>&1; rc=$?
confere "runs.ndjson concorrente não escala (union)"        test "$rc" = 0
confere "as duas execuções estão registradas"               sh -c "git -C '$TMP/remoto.git' show main:state/trabalho/runs.ndjson | grep -c tarefa | grep -qx 2"
rm -rf "$TMP/t2"
T finish --tarefa 'Nome Ruim' > "$TMP/out" 2>&1; rc=$?
confere "--tarefa fora de [a-z0-9-] é recusada (2)"         test "$rc" = 2
P finish --tarefa fechamento --resultado parcial >/dev/null 2>&1
confere "o resultado declarado é gravado"                   remoto_tem state/pessoal/runs.ndjson '"resultado":"parcial"'

titulo "state versionado (F2) — migração única do Mac"
M="$TMP/mac"; mkdir -p "$M/.claude/data/state" "$M/.claude/hooks/lib"
printf '{"antigo":true}\n' > "$M/.claude/data/state/heartbeat-state-trabalho.json"
printf '{"densidade":7.7}\n' > "$M/.claude/data/graph-historico.ndjson"
migra() { CLAUDE_PROJECT_DIR="$M" SECOND_BRAIN_PROFILE=trabalho bash -c ". '$AQUI/../hooks/lib/second-brain.sh'; sb_migrar_state"; }
migra
confere "o state antigo virou state/trabalho/ciclo.json"    grep -q antigo "$M/state/trabalho/ciclo.json"
confere "o histórico do grafo virou state/…"                grep -q densidade "$M/state/graph-historico.ndjson"
printf '{"novo":true}\n' > "$M/state/trabalho/ciclo.json"
migra
confere "migrar de novo não sobrescreve o state novo"       grep -q novo "$M/state/trabalho/ciclo.json"
confere "graph.py lê a série de state/"                     grep -q 'HISTORICO = ROOT / "state" / "graph-historico.ndjson"' "$AQUI/graph.py"

# ============================================================================
titulo "start --agendado — um comando só, e ele vai para a main"
# ============================================================================
novo_cenario
# A sessão agendada nasce numa branch ccr-* criada pelo harness da cloud.
gt checkout -q -b ccr-feature-x
T start --agendado >/dev/null 2>&1
confere "de ccr-*: termina na main"                         test "$(gt symbolic-ref --short HEAD)" = main
T start --agendado >/dev/null 2>&1
confere "já na main: continua na main (idempotente)"        test "$(gt symbolic-ref --short HEAD)" = main
# Sem a main local — é o container recém-clonado com HEAD destacado.
gt checkout -q --detach origin/main && gt branch -q -D main
T start --agendado >/dev/null 2>&1
confere "sem main local: cria a partir de origin/main"      test "$(gt symbolic-ref --short HEAD)" = main
T start --agendado >/dev/null 2>&1; confere "sai 0 quando deu certo" test $? -eq 0
T start --opcao-que-nao-existe >/dev/null 2>&1; rc=$?
confere "opção desconhecida sai 2, não trabalha calada"     test "$rc" -eq 2
confere "o passo 1 do README é um comando allowlistado só" \
  sh -c "grep -q 'sync.sh start --agendado' '$AQUI/../prompts/agendado/README.md'"
# A prosa do README *cita* o comando composto como contraexemplo, então o teste
# olha só o bloco executável — senão ele falha por causa do próprio aviso.
confere "nenhum bloco bash do README chama git direto" \
  sh -c "! awk '/^   \`\`\`bash\$/{f=1;next} /^   \`\`\`\$/{f=0} f' '$AQUI/../prompts/agendado/README.md' | grep -q 'git '"

# ============================================================================
titulo "sync-stop-guard.sh — a sessão agendada não termina sem push"
# ============================================================================
novo_cenario
stop() { (cd "$1" && printf '%s' "${2:-{\}}" | SB_REPO_DIR="$1" "$GUARD"); }
confere "árvore limpa e em dia: deixa terminar"             test -z "$(stop "$TMP/t")"
printf -- '- sem push\n' >> "$TMP/t/memory/trabalho/daily/2026-10-31.md"
confere "árvore suja na main: bloqueia"                     sh -c "cd '$TMP/t' && printf '{}' | SB_REPO_DIR='$TMP/t' '$GUARD' | grep -q '\"decision\":\"block\"'"
gt add -A && gt commit -q -m local
confere "commit sem push na main: bloqueia"                 sh -c "cd '$TMP/t' && printf '{}' | SB_REPO_DIR='$TMP/t' '$GUARD' | grep -q 'sync.sh finish'"
confere "stop_hook_active: não bloqueia de novo (sem laço)" test -z "$(stop "$TMP/t" '{"stop_hook_active":true}')"
gt checkout -q -b feature
confere "branch de feature: não é com ele"                  test -z "$(stop "$TMP/t")"
gt checkout -q main
printf '{"current_branch":"x"}\n' > "$TMP/p/.claude/context.json"
confere "só o ruído do harness: deixa terminar"             test -z "$(stop "$TMP/p")"

printf '\n---------------------------------------------\nok: %s    falhas: %s\n' "$OK" "$ERRO"
[ "$ERRO" -eq 0 ]
