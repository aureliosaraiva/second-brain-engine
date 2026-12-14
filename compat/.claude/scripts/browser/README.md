# browser/ — a sessão de Chrome (Fase 14), **só local**

**Decisão dele, 2026-11-22: esta peça continua rodando no Mac e fica separada do sistema
cloud.** Nenhuma tarefa agendada, nenhum prompt de ciclo (`heartbeat`, `reflect`,
`fechamento`, `agendado/*`) e nenhum hook chama nada daqui. Quem roda é ele, à mão, no
Mac (`make linkedin`, `make browser-verificar`).

Por que não vai para a cloud: o que autentica aqui é o cookie de um perfil de Chrome
logado por ele (`~/.config/second-brain/browser/chrome/`), e o container cloud não tem
navegador logado nem como ter um sem guardar credencial de terceiro no environment.

O que isso implica para o resto do sistema:

- **A única ponte é o arquivo.** `linkedin posts --salvar` faz append em
  `_normalized/conteudo/linkedin/metricas.ndjson`, que é versionado e tem `merge=union`
  no `.gitattributes`. Commitado e com push no Mac, a cloud lê de lá como lê qualquer
  outro dado.
- **No Mac, commite e dê push depois de coletar** (`.claude/scripts/sync.sh finish
  _normalized/conteudo`). O Mac agora é só mais um escritor do repositório, e coleta que
  fica no working tree local não existe para a cloud.
- **O `doctor.sh` pula o bloco 16 na cloud** (`CLAUDE_CODE_REMOTE=true`): lá não há
  Chrome por desenho, e avisar disso todo dia seria alarme falso.
- **Só leitura, sempre.** A proibição de `.click(`, `.fill(` etc. continua valendo e
  continua testada em `test_browser.py`.
