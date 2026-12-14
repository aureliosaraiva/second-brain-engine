# second-brain-engine

Código do Personal OS: ingestão, parsers, ledger, tarefas, grafo, busca, sync, hooks de segurança e prompts. Não contém conhecimento nem dados; estes ficam nos vaults `second-brain-personal` e `second-brain-work`.

## Estrutura

- `compat/`: o código extraído do repositório legado `second-brain`, com a mesma estrutura relativa (`.claude/scripts`, `.claude/hooks`, `.claude/prompts`, `Makefile`). Ver `compat/PROVENANCE.md`.
- `compat/workspace.example/config.env`: modelo da configuração de um vault.
- `server/app.py`: o servidor MCP por HTTP. `server/smoke_test.py`: teste de autenticação, ferramentas e limites de acesso.
- `instructions/`: procedimentos servidos aos agentes (skills) e o índice de quais workspaces enxergam cada um.
- `Dockerfile`, `docker-compose.yml`: imagem e execução local, um container por workspace.

## Como o engine encontra o vault

1. `SECOND_BRAIN_ROOT`, se definida;
2. o vault que contém o diretório atual (reconhecido por `workspace/config.env`);
3. a própria árvore do código, quando o engine está copiado dentro do vault.

## Como os agentes usam o engine

Os agentes são clientes MCP. Nenhum deles roda dentro de um vault, e os vaults não têm código nem configuração de assistente. Cada instância do servidor atende um workspace: recebe o vault montado em `/vault`, lê o perfil de `workspace/config.env` e exige `Authorization: Bearer <token>`. As regras de acesso ficam no servidor e por isso valem para qualquer agente.

Ferramentas hoje: `workspace_info`, `instrucoes_listar`, `instrucao_ler`, `cofre_status`, `cofre_buscar`, `cofre_ler`, `cofre_contexto`, `cofre_anotar`.

### Rodar localmente

```sh
git rev-parse --short HEAD > VERSION
docker build -t personal-os-engine .
# ../runtime/<workspace>.env com PERSONAL_OS_TOKEN=<segredo de 24+ caracteres>
# ../runtime/<workspace>/models com o cache do modelo de embeddings
docker run --rm -v "$PWD/../second-brain-personal:/vault:ro" -v "$PWD/../runtime/personal:/runtime" personal-os-engine \
  /engine/compat/.claude/scripts/.venv/bin/python /engine/compat/.claude/scripts/memory_index.py
docker-compose up -d
compat/.claude/scripts/.venv/bin/python server/smoke_test.py http://127.0.0.1:8811 ../runtime/personal.env
```

Pessoal em `127.0.0.1:8811`, trabalho em `127.0.0.1:8812`, caminho `/mcp`. O engine é o único escritor dos vaults: cada operação que grava vira um commit feito por ele (`server/versionar.py`). O push fica desligado até `PERSONAL_OS_PUSH=1` e uma credencial de escrita no remoto. `server/write_test.py` exercita a gravação e deve rodar sempre contra um clone descartável.

## Testes

Quatorze suítes em `compat/.claude/scripts` (`test_*.sh`, `test_*.py`, `gsuite/test_gsuite.py`, `browser/test_browser.py`), sem rede e sem credencial.
