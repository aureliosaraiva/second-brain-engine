"""Server policy: the rules every tool call goes through.

These rules used to be Claude Code hooks living in the vault (profile boundary,
protected files, secret blocking, the guard on external actions). A hook only
binds the one client that runs it. Here they are enforced by the server, so they
hold for any agent.

What the policy does:

- every tool declares its effect: "read", "write" (the vault) or "external"
  (anything that reaches a third party). A tool is published only through
  `tool()`, so none exists without a declared effect;
- no "external" tool can be registered: there is no rule for external effects
  yet, and the server fails closed until one is written;
- a "write" tool is refused when the vault is read-only or when the audit log
  cannot be written: nothing is written without a record;
- a write may only land in the area its tool owns, never in the other
  workspace's memory, the identity document, the workspace configuration or Git
  internals, and never through a link that leaves the vault;
- text about to be stored is scanned for credentials: what enters the vault goes
  to Git and to the search index;
- every call is recorded in <data dir>/audit.ndjson with argument sizes, never
  argument content.
"""
from __future__ import annotations

import functools
import inspect
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import versioning
from sb_paths import data_dir, profile, vault_root

EFFECTS = ("read", "write", "external")
SYNC_READS_EVERY = 300  # seconds between syncs triggered by reads
WORKSPACE_NAMES = {"pessoal": "personal", "trabalho": "work"}
PROFILES = tuple(WORKSPACE_NAMES)

# tool name -> effect, filled as tools are registered.
REGISTRY: dict[str, str] = {}

# The only places each writing tool may touch, as vault-relative prefixes.
WRITE_AREAS: dict[str, tuple[str, ...]] = {
    "capture_create": ("00-Inbox/cowork/",),
    "document_ingest": ("_raw/",),
    "meeting_ingest": ("_raw/reunioes/",),
    "meeting_capture_finish": ("state/trabalho/ciclo.json", "memory/trabalho/reunioes/indice"),
    "daily_log_append": ("memory/{profile}/daily/",),
    "note_create": ("memory/{profile}/",),
    # Each vault's copy of the root memory files belongs to its own workspace.
    "note_edit": ("memory/{profile}/", "memory/MEMORY.md", "memory/USER.md", "memory/HABITS.md"),
    "graph_derive": ("memory/{profile}/",),
    "graph_link_paths": ("memory/{profile}/", "memory/MEMORY.md", "memory/USER.md", "memory/HABITS.md"),
    "report_generate": ("_reports/",),
    "triage_mark": ("state/{profile}/ciclo.json",),
    "notify_link_confirm": ("state/telegram.json",),
    "inbox_mark_triaged": ("00-Inbox/cowork/",),
    "run_record": ("state/{profile}/runs.ndjson",),
    "release_channels_register": ("state/trabalho/releases-canais.json",),
    "release_messages_ingest": ("_raw/releases/", "_normalized/releases/", "memory/trabalho/releases/", "state/trabalho/releases-canais.json"),
    "task_propose": ("state/{profile}/tasks.ndjson", "memory/tarefas.md"),
    "task_add": ("state/{profile}/tasks.ndjson", "memory/tarefas.md"),
    "task_decide": ("state/{profile}/tasks.ndjson", "memory/tarefas.md"),
    "task_update": ("state/{profile}/tasks.ndjson", "memory/tarefas.md"),
    "finance_summary": ("memory/pessoal/financas/", "_raw/manifest.ndjson"),
    "finance_collect": ("_raw/financas/", "_raw/manifest.ndjson", "_normalized/financas/", "memory/pessoal/financas/"),
}

# Extra areas a tool has in one workspace only. The personal vault keeps the
# owner's writing at the memory root.
WORKSPACE_AREAS: dict[str, dict[str, tuple[str, ...]]] = {
    "note_create": {"personal": ("memory/conteudo/", "memory/respostas/")},
    "note_edit": {"personal": ("memory/conteudo/", "memory/respostas/")},
    "graph_link_paths": {"personal": ("memory/conteudo/", "memory/respostas/")},
}

# The only tools allowed to reach outside the vault, each with the rule that
# makes it acceptable and how many times a day it may succeed. Anything else
# declared "external" is refused at registration.
EXTERNAL_RULES: dict[str, dict] = {
    "notify_owner": {
        "rule": "reaches only the owner's own chat; the tool has no recipient parameter",
        "daily_limit": 40,
    },
    "notify_link_confirm": {
        "rule": "links only the private chat that sent a one-time code to the bot, and tells the chat it replaces",
        "daily_limit": 5,
    },
}

# Never written by a tool, whatever its area says. The identity document changes
# only by the owner's hand; the configuration decides which workspace this is.
PROTECTED_FILES = ("memory/SOUL.md",)
PROTECTED_PREFIXES = (".git/", "workspace/")

# High-precision credential shapes. A match is reported by label, never echoed.
SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("Slack token", re.compile(r"\bxox[abeprs]-[A-Za-z0-9-]{20,}")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("OpenAI API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{40,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Telegram bot token", re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b")),
)

_AUDIT_LOCK = threading.Lock()


class PolicyError(Exception):
    """A rule refused the operation. The message is safe to show to the agent."""


def workspace_name() -> str:
    return WORKSPACE_NAMES.get(profile(), profile())


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

def find_secret(text: str) -> str | None:
    """Label of the first credential shape found in the text, or None."""
    for label, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            return label
    return None


def refuse_secrets(text: str, what: str = "content") -> None:
    label = find_secret(text or "")
    if label:
        raise PolicyError(
            f"the {what} looks like it contains a credential ({label}). What is stored in the "
            "workspace goes to Git and to the search index; remove the secret and try again."
        )


def check_write(tool: str, rel: str) -> Path:
    """Absolute path for a vault-relative write by this tool, or PolicyError."""
    areas = tuple(area.format(profile=profile()) for area in WRITE_AREAS.get(tool, ()))
    areas += WORKSPACE_AREAS.get(tool, {}).get(workspace_name(), ())
    if not areas:
        raise PolicyError(f"the tool '{tool}' owns no writable area in the workspace.")
    root = vault_root().resolve()
    clean = Path(rel).as_posix()
    if Path(rel).is_absolute() or ".." in Path(rel).parts:
        raise PolicyError("the path must be relative to the workspace and stay inside it.")
    target = (root / clean).resolve()
    if root != target and root not in target.parents:
        raise PolicyError("the path leaves the workspace (through a link).")
    resolved = target.relative_to(root).as_posix()
    # Both spellings are checked: the one asked for and the one a link resolves to.
    for candidate in {clean, resolved}:
        if not candidate.startswith(areas):
            raise PolicyError(f"'{tool}' may only write under {', '.join(areas)}.")
        if candidate in PROTECTED_FILES or candidate.startswith(PROTECTED_PREFIXES):
            raise PolicyError(f"'{candidate}' is protected: it only changes by the owner's hand.")
        for other in PROFILES:
            if other != profile() and candidate.startswith(f"memory/{other}/"):
                raise PolicyError(
                    f"'{candidate}' belongs to the {WORKSPACE_NAMES[other]} workspace; "
                    f"this server serves the {workspace_name()} one."
                )
    return target


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------

def audit_path() -> Path:
    return data_dir() / "audit.ndjson"


def audit(record: dict) -> None:
    """Append one line to the audit log. Raises OSError when it cannot."""
    line = json.dumps(
        {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "workspace": workspace_name(), **record},
        ensure_ascii=False, sort_keys=True,
    )
    path = audit_path()
    with _AUDIT_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    if os.environ.get("PERSONAL_OS_AUDIT_STDOUT", "").strip() == "1":
        print(f"audit {line}", file=sys.stderr, flush=True)  # reaches the container log, kept outside the machine


def _succeeded_today(tool: str) -> int:
    """How many times a tool ended 'ok' today (UTC), from the audit log. Unreadable log counts as the limit."""
    path = audit_path()
    if not path.is_file():
        return 0
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        return sum(1 for line in path.read_text(encoding="utf-8").splitlines()
                   if f'"tool": "{tool}"' in line and '"outcome": "ok"' in line and f'"at": "{today}' in line)
    except OSError:
        return 10 ** 9


def client_name(ctx) -> str:
    """Name and version the MCP client declared when it connected, or 'unknown'."""
    try:
        params = ctx.session.client_params
        info = getattr(params, "client_info", None) or getattr(params, "clientInfo", None)
        name, version = getattr(info, "name", ""), getattr(info, "version", "")
        return " ".join(f"{name} {version}".split())[:120] or "unknown"
    except Exception:
        return "unknown"


def _describe(bound: dict) -> tuple[str, dict]:
    """(client, argument sizes) for the audit line. Content is never recorded."""
    client, sizes = "unknown", {}
    for name, value in bound.items():
        if hasattr(value, "session"):
            client = client_name(value)
        elif isinstance(value, str):
            sizes[name] = len(value)
        elif isinstance(value, (bool, int, float)) or value is None:
            sizes[name] = value
        else:
            sizes[name] = type(value).__name__
    return client, sizes


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def tool(server, *, effect: str, description: str):
    """Publish a tool with a declared effect, under the rules above."""
    if effect not in EFFECTS:
        raise ValueError(f"unknown effect '{effect}'; use one of {EFFECTS}")
    def decorate(fn):
        name = fn.__name__.removesuffix("_tool")  # lets a module keep a plain function of the same name
        fn.__name__ = name
        if effect == "external" and name not in EXTERNAL_RULES:
            raise PolicyError(
                f"'{name}' cannot be registered with an external effect: the server has no rule for it. "
                "Sending, publishing, deleting and sharing stay with the agent's own connectors."
            )
        signature = inspect.signature(fn)
        REGISTRY[name] = effect

        @functools.wraps(fn)
        def guarded(*args, **kwargs):
            started = time.monotonic()
            client, sizes = _describe(signature.bind_partial(*args, **kwargs).arguments)
            base = {"tool": name, "effect": effect, "client": client, "args": sizes}

            def finish(outcome: str) -> None:
                record = {**base, "outcome": outcome, "ms": int((time.monotonic() - started) * 1000)}
                if effect in ("write", "external"):
                    audit(record)
                    return
                try:
                    audit(record)
                except OSError:
                    pass  # a read is not refused because the log is unavailable

            if effect == "external" and _succeeded_today(name) >= EXTERNAL_RULES[name]["daily_limit"]:
                finish("refused")
                return f"refused: '{name}' reached its limit of {EXTERNAL_RULES[name]['daily_limit']} a day."
            if effect == "write" and not os.access(vault_root(), os.W_OK):
                return "refused: this server serves the workspace read-only."
            # Take what is on the remote first: always before a write, at most every few minutes before a read.
            synced = versioning.sync(vault_root(), max_age=0 if effect == "write" else SYNC_READS_EVERY)
            if effect == "write" and synced.startswith("diverged"):
                finish("refused")
                return (f"refused: the workspace and its remote have {synced}. Nothing was written. "
                        "The owner has to reconcile the vault; reading still works.")
            if effect in ("write", "external"):
                try:
                    audit({**base, "outcome": "started"})
                except OSError:
                    return "refused: the audit log cannot be written, and nothing is written without a record."
            try:
                result = fn(*args, **kwargs)
                if effect == "external" and isinstance(result, str) and result.startswith("failed"):
                    finish("failed")
                    return result
            except PolicyError as refusal:
                result = f"refused: {refusal}"
            except BaseException:
                try:
                    finish("error")
                except OSError:
                    pass
                raise
            try:
                finish("refused" if isinstance(result, str) and result.startswith("refused") else "ok")
            except OSError:
                return f"{result}\n(warning: the audit log could not record the end of this call.)"
            return result

        return server.tool(description=description)(guarded)

    return decorate
