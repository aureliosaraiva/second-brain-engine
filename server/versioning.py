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
import time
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


def _remote_args(root: Path) -> list[str] | None:
    """Extra git arguments to reach 'origin', or None when it cannot be reached (no remote, no key)."""
    remote = _git(root, "remote", "get-url", "origin").stdout.strip()
    if not remote:
        return None
    if remote.startswith(("git@", "ssh://")):
        command = _ssh_command()
        return None if command is None else ["-c", f"core.sshCommand={command}"]
    return []


# Called with the vault root after a sync brought new commits in (the server refreshes the search index).
on_update: list = []
_last_sync: dict[str, float] = {}


def sync(root: Path, max_age: float = 0) -> str:
    """Bring the vault up to date with its remote, fast-forward only.

    The engine is the single writer, so the remote normally only has what the
    engine pushed. When someone else pushed (the owner editing a note), the
    engine takes it before writing; it never merges and never rebases. Returns
    'disabled', 'fresh', 'up to date', 'updated', 'ahead' (local commits were
    pushed), 'unreachable: ...' or 'diverged: ...'.
    """
    if os.environ.get("PERSONAL_OS_PUSH", "").strip() != "1" or not is_versionable(root):
        return "disabled"
    key = str(root)
    if max_age and time.monotonic() - _last_sync.get(key, -1e9) < max_age:
        return "fresh"
    extra = _remote_args(root)
    if extra is None:
        return "disabled"
    with _LOCK:
        fetched = _git(root, *extra, "fetch", "--quiet", "origin", timeout=120)
        if fetched.returncode != 0:
            return f"unreachable: {(fetched.stderr or fetched.stdout).strip()[-160:]}"
        _last_sync[key] = time.monotonic()
        branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        upstream = f"origin/{branch}"
        if _git(root, "rev-parse", "--verify", "--quiet", upstream).returncode != 0:
            return "up to date"  # nothing on the remote yet
        behind = _git(root, "rev-list", "--count", f"HEAD..{upstream}").stdout.strip() or "0"
        ahead = _git(root, "rev-list", "--count", f"{upstream}..HEAD").stdout.strip() or "0"
        if behind == "0":
            if ahead != "0":
                _git(root, *extra, "push", "origin", "HEAD", timeout=180)
                return "ahead"
            return "up to date"
        if ahead != "0":
            return f"diverged: {ahead} local commit(s) not on the remote and {behind} remote commit(s) not here"
        merged = _git(root, "merge", "--ff-only", "--quiet", upstream)
        if merged.returncode != 0:
            return f"diverged: the vault has local changes in the way ({(merged.stderr or merged.stdout).strip()[-120:]})"
    for callback in on_update:
        try:
            callback(root)
        except Exception:  # a failed index refresh must not fail the call that triggered the sync
            pass
    return "updated"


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
