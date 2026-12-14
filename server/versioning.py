"""The engine is the single writer of a vault and the one that versions it.

Every operation that writes makes one commit containing only the paths it
touched. Pushing is a separate step (`push`), enabled with PERSONAL_OS_PUSH=1,
because it needs a write credential for the remote.
"""
from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path

AUTHOR_NAME = "Personal OS Engine"
AUTHOR_EMAIL = "engine@personal-os.invalid"
_LOCK = threading.Lock()


def _git(root: Path, *args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "core.autocrlf=false", *args],
        capture_output=True, text=True, timeout=timeout,
        env={**os.environ, "GIT_AUTHOR_NAME": AUTHOR_NAME, "GIT_AUTHOR_EMAIL": AUTHOR_EMAIL,
             "GIT_COMMITTER_NAME": AUTHOR_NAME, "GIT_COMMITTER_EMAIL": AUTHOR_EMAIL,
             "GIT_TERMINAL_PROMPT": "0"},
    )


def is_versionable(root: Path) -> bool:
    return (root / ".git").exists() and os.access(root, os.W_OK)


def commit(root: Path, paths: list[str], message: str) -> str:
    """Commit the given paths. Returns the short hash, or '' when nothing changed.

    Raises RuntimeError when git refuses. The file is already on disk by then,
    so nothing is lost; the caller decides what to tell the agent.
    """
    with _LOCK:
        added = _git(root, "add", "--", *paths)
        if added.returncode != 0:
            raise RuntimeError(f"git add failed: {(added.stderr or added.stdout).strip()[-300:]}")
        if _git(root, "diff", "--cached", "--quiet", "--", *paths).returncode == 0:
            return ""
        done = _git(root, "commit", "-q", "-m", message, "--", *paths)
        if done.returncode != 0:
            raise RuntimeError(f"git commit failed: {(done.stderr or done.stdout).strip()[-300:]}")
        return _git(root, "rev-parse", "--short", "HEAD").stdout.strip()


def push(root: Path) -> str:
    """Push the current branch when PERSONAL_OS_PUSH=1. Never forces."""
    if os.environ.get("PERSONAL_OS_PUSH", "").strip() != "1":
        return "push disabled"
    with _LOCK:
        result = _git(root, "push", "origin", "HEAD", timeout=180)
    return "pushed" if result.returncode == 0 else f"push failed: {(result.stderr or result.stdout).strip()[-200:]}"
