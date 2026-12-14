"""O engine é o único escritor do vault e é quem o versiona.

Cada operação que grava faz um commit só com os caminhos que tocou. O push é
uma etapa separada (`enviar`), ligada por PERSONAL_OS_PUSH=1, porque exige
credencial de escrita no remoto.
"""
from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path

AUTOR = "Personal OS Engine <engine@personal-os.invalid>"
_TRAVA = threading.Lock()


def _git(raiz: Path, *args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(raiz), "-c", "core.autocrlf=false", *args],
        capture_output=True, text=True, timeout=timeout,
        env={**os.environ, "GIT_AUTHOR_NAME": "Personal OS Engine", "GIT_AUTHOR_EMAIL": "engine@personal-os.invalid",
             "GIT_COMMITTER_NAME": "Personal OS Engine", "GIT_COMMITTER_EMAIL": "engine@personal-os.invalid",
             "GIT_TERMINAL_PROMPT": "0"},
    )


def versionavel(raiz: Path) -> bool:
    return (raiz / ".git").exists() and os.access(raiz, os.W_OK)


def registrar(raiz: Path, caminhos: list[str], mensagem: str) -> str:
    """Faz commit dos caminhos dados. Devolve o hash curto, ou '' se nada mudou.

    Levanta RuntimeError se o git recusar: quem chama decide o que dizer ao agente,
    mas o arquivo já está em disco e nada se perde.
    """
    with _TRAVA:
        add = _git(raiz, "add", "--", *caminhos)
        if add.returncode != 0:
            raise RuntimeError(f"git add falhou: {(add.stderr or add.stdout).strip()[-300:]}")
        if _git(raiz, "diff", "--cached", "--quiet", "--", *caminhos).returncode == 0:
            return ""
        commit = _git(raiz, "commit", "-q", "-m", mensagem, "--", *caminhos)
        if commit.returncode != 0:
            raise RuntimeError(f"git commit falhou: {(commit.stderr or commit.stdout).strip()[-300:]}")
        return _git(raiz, "rev-parse", "--short", "HEAD").stdout.strip()


def enviar(raiz: Path) -> str:
    """Push do ramo atual, se PERSONAL_OS_PUSH=1. Nunca força."""
    if os.environ.get("PERSONAL_OS_PUSH", "").strip() != "1":
        return "push desligado"
    with _TRAVA:
        r = _git(raiz, "push", "origin", "HEAD", timeout=180)
    return "enviado" if r.returncode == 0 else f"push falhou: {(r.stderr or r.stdout).strip()[-200:]}"
