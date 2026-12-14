"""The engine is the single writer of a vault and the one that versions it.

Every operation that writes makes one commit containing only the paths it
touched. Pushing is a separate step (`push`), enabled with PERSONAL_OS_PUSH=1,
because it needs a write credential for the remote.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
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


def message_with_trailers(subject: str, trailers: dict[str, str]) -> str:
    """Commit message whose trailers say the change came from an agent session."""
    lines = [f"{key}: {' '.join(str(value).split())[:120]}" for key, value in trailers.items() if value]
    return subject + ("\n\n" + "\n".join(lines) if lines else "")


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


def engine_version() -> str:
    version_file = Path(__file__).resolve().parents[1] / "VERSION"
    return version_file.read_text().strip() if version_file.is_file() else "unknown"


def commit_from_agent(root: Path, paths: list[str], subject: str, *, tool: str, client: str, workspace: str) -> str:
    """Commit paths written by a tool, with the trailers that mark an agent session."""
    message = message_with_trailers(subject, {
        "Agentic-Session": "yes",
        "Agent-Client": client,
        "Engine-Tool": tool,
        "Engine-Version": engine_version(),
        "Workspace": workspace,
        "AI-Assisted": "yes",
    })
    return commit(root, paths, message)


def changed_paths(root: Path, paths: list[str]) -> list[str]:
    """Files under the given paths that differ from HEAD or are untracked."""
    out = _git(root, "status", "--porcelain", "-z", "--untracked-files=all", "--", *paths).stdout
    return sorted(entry[3:] for entry in out.split("\0") if len(entry) > 3)


def _ssh_command() -> str | None:
    """ssh command using the workspace deploy key, or None when there is no key.

    The key arrives on a mounted volume, where its owner and mode may not satisfy
    ssh. It is copied once to a private file inside the container.
    """
    source = Path(os.environ.get("PERSONAL_OS_DEPLOY_KEY", "/runtime/deploy_key"))
    if not source.is_file():
        return None
    private = Path(tempfile.gettempdir()) / "personal-os-deploy-key"
    if not private.exists() or private.read_bytes() != source.read_bytes():
        fd = os.open(private, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(source.read_bytes())
    known_hosts = Path(os.environ.get("SECOND_BRAIN_DATA_DIR", tempfile.gettempdir())) / "known_hosts"
    return (f"ssh -i {private} -o IdentitiesOnly=yes -o BatchMode=yes "
            f"-o UserKnownHostsFile={known_hosts} -o StrictHostKeyChecking=accept-new")


def push(root: Path) -> str:
    """Push the current branch when PERSONAL_OS_PUSH=1. Never forces, never rebases."""
    if os.environ.get("PERSONAL_OS_PUSH", "").strip() != "1":
        return "push disabled"
    remote = _git(root, "remote", "get-url", "origin").stdout.strip()
    if not remote:
        return "push skipped: the vault has no 'origin' remote"
    extra: list[str] = []
    if remote.startswith(("git@", "ssh://")):
        command = _ssh_command()
        if command is None:
            return "push skipped: no deploy key at /runtime/deploy_key"
        extra = ["-c", f"core.sshCommand={command}"]
    with _LOCK:
        result = _git(root, *extra, "push", "origin", "HEAD", timeout=180)
    if result.returncode == 0:
        return "pushed"
    return f"push failed (the commit is saved locally): {(result.stderr or result.stdout).strip()[-200:]}"
