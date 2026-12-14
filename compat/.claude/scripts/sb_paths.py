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


def vault_root() -> Path:
    """Raiz do vault deste processo."""
    bruto = os.environ.get(ENV_ROOT, "").strip()
    if not bruto:
        return CODE_ROOT
    raiz = Path(bruto).expanduser().resolve()
    if not raiz.is_dir():
        raise SystemExit(f"{ENV_ROOT} aponta para um diretório que não existe: {raiz}")
    return raiz
