"""Resolução das raízes do engine.

Duas raízes, que no legado eram a mesma pasta:

- **código** (`CODE_ROOT`): a árvore que contém `.claude/scripts`. Sempre
  derivada da localização deste arquivo.
- **vault** (`vault_root()`): onde vivem `memory/`, `_raw/`, `_normalized/`,
  `state/` e `.claude/data/`. Vem de `SECOND_BRAIN_ROOT`; sem a variável, é a
  própria raiz do código — o comportamento de quando o código morava dentro
  do vault.

Todo script chama `vault_root()` uma vez, no import, e guarda o resultado na
sua constante `ROOT`/`RAIZ`. Os testes continuam podendo trocar essa constante.
"""
from __future__ import annotations

import os
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parent
ENV_ROOT = "SECOND_BRAIN_ROOT"


ENV_PREFIX = "SECOND_BRAIN_"
CONFIG_REL = Path("workspace") / "config.env"


def setting(name: str, default: str = "") -> str:
    """Configuração do workspace (identificadores, nunca segredos).

    Ordem: variável de ambiente `SECOND_BRAIN_<name>`; depois a linha
    `SECOND_BRAIN_<name>=valor` de `<vault>/workspace/config.env`; depois o
    padrão. O código não carrega identificador de planilha, canal ou
    repositório: eles pertencem ao workspace.
    """
    chave = ENV_PREFIX + name
    valor = os.environ.get(chave, "").strip()
    if valor:
        return valor
    arquivo = vault_root() / CONFIG_REL
    if arquivo.is_file():
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if linha.startswith("#") or "=" not in linha:
                continue
            k, _, v = linha.partition("=")
            if k.strip() == chave:
                valor = v.strip().strip("\"'")
    return valor or default


def data_dir() -> Path:
    """Dados locais reconstruíveis (índice de busca, staging, logs).

    `SECOND_BRAIN_DATA_DIR` quando o engine roda como serviço, fora do vault;
    sem ela, `<vault>/.claude/data`, que é o layout legado.
    """
    bruto = os.environ.get(ENV_PREFIX + "DATA_DIR", "").strip()
    return Path(bruto).expanduser() if bruto else vault_root() / ".claude" / "data"


def models_dir() -> Path:
    """Cache do modelo de embeddings: `SECOND_BRAIN_MODELS_DIR` ou `<vault>/.claude/models`."""
    bruto = os.environ.get(ENV_PREFIX + "MODELS_DIR", "").strip()
    return Path(bruto).expanduser() if bruto else vault_root() / ".claude" / "models"


def _vault_do_cwd() -> Path | None:
    """O vault que contém o diretório atual, reconhecido por `workspace/config.env`."""
    try:
        aqui = Path.cwd().resolve()
    except OSError:
        return None
    for pasta in (aqui, *aqui.parents):
        if (pasta / CONFIG_REL).is_file():
            return pasta
    return None


def profile() -> str:
    """Perfil do workspace: `trabalho` ou `pessoal`.

    Um vault com `workspace/config.env` é de um perfil só, e o arquivo vence a
    variável de ambiente: abrir o vault pessoal numa sessão configurada para
    trabalho não pode fazê-lo escrever como trabalho. Sem o arquivo (o vault
    legado, com os dois perfis), vale `SECOND_BRAIN_PROFILE`.
    """
    arquivo = vault_root() / CONFIG_REL
    valor = ""
    if arquivo.is_file():
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            k, sep, v = linha.strip().partition("=")
            if sep and k.strip() == ENV_PREFIX + "PROFILE":
                valor = v.strip().strip("\"'")
    valor = valor or os.environ.get(ENV_PREFIX + "PROFILE", "").strip()
    return valor if valor in ("trabalho", "pessoal") else "trabalho"


def vault_root() -> Path:
    """Raiz do vault deste processo.

    Ordem: `SECOND_BRAIN_ROOT`; o vault que contém o diretório atual (é o caso
    de um comando rodado de dentro do vault, com o código em outro repositório);
    por fim a árvore do código, que é o comportamento legado.
    """
    bruto = os.environ.get(ENV_ROOT, "").strip()
    if not bruto:
        return _vault_do_cwd() or CODE_ROOT
    raiz = Path(bruto).expanduser().resolve()
    if not raiz.is_dir():
        raise SystemExit(f"{ENV_ROOT} aponta para um diretório que não existe: {raiz}")
    return raiz
