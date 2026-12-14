# second-brain-engine

Código do Personal OS: ingestão, parsers, ledger, tarefas, grafo, busca, sync, hooks de segurança e prompts. Não contém conhecimento nem dados; estes ficam nos vaults `second-brain-personal` e `second-brain-work`.

## Estrutura

- `compat/`: o código extraído do repositório legado `second-brain`, com a mesma estrutura relativa (`.claude/scripts`, `.claude/hooks`, `.claude/prompts`, `Makefile`). Ver `compat/PROVENANCE.md`.
- `compat/workspace.example/config.env`: modelo da configuração de um vault.
- `tools/vendor.sh`: copia uma versão do engine para dentro de um vault.

## Como o engine encontra o vault

1. `SECOND_BRAIN_ROOT`, se definida;
2. o vault que contém o diretório atual (reconhecido por `workspace/config.env`);
3. a própria árvore do código, quando o engine está copiado dentro do vault.

## Por que os vaults carregam uma cópia do engine

Numa sessão Claude na nuvem com mais de um repositório, hooks, permissões e `env` do `.claude/settings.json` dos repositórios não são lidos. Os guardas de segurança são hooks. Para mantê-los, cada vault é um repositório único e autocontido: `tools/vendor.sh <vault>` copia o engine para dentro dele e grava o commit em `.claude/ENGINE_VERSION`. Mudança de código se faz aqui e se propaga por novo `vendor`.

## Testes

Quatorze suítes em `compat/.claude/scripts` (`test_*.sh`, `test_*.py`, `gsuite/test_gsuite.py`, `browser/test_browser.py`), sem rede e sem credencial.
