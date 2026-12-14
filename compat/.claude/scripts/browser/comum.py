"""Saída do CLI — texto PT-BR por padrão, `--json` para consumo programático.

Duplica de propósito as três funções equivalentes de `gsuite/common.py`, em vez
de importá-las. O motivo é medido, não estético: os dois CLIs são pacotes flat,
e pôr `gsuite/` no `sys.path` daqui faz `import cli` resolver para o cli do
Google — que foi exatamente o que a suíte pegou na primeira execução. É a mesma
família do gotcha que obrigou `calendar.py` a virar `gcalendar.py` na Fase 4:
módulo irmão no path colide por nome, e a colisão é silenciosa.
"""

from __future__ import annotations

import json
import sys


def emit(data, text: str, as_json: bool) -> int:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    else:
        print(text)
    return 0


def fail(message: str, code: int = 1) -> int:
    print(message, file=sys.stderr)
    return code


def truncate(text: str, width: int) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= width else flat[: width - 1].rstrip() + "…"
