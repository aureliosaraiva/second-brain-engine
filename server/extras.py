"""The graph of notes, HTML reports, triage state and linking the notification chat.

- Graph: measure it, list orphans, suggest and derive links (legacy graph.py).
- Reports: the interactive finance and grocery pages under _reports/ (personal).
- Triage state: for sources the agent reads with its own connectors (mail,
  calendar, chat, issue trackers) the engine keeps the cursor and the set of
  items already handled, so no agent surfaces the same thing twice. Drafting,
  labelling and replying stay with the agent's connector: the engine holds no
  mailbox credential.
- Linking the Telegram chat: the owner proves the chat is theirs by sending a
  one-time code to the bot from it.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import Context

import effects
import ingestion
import policy
import versioning
from sb_paths import data_dir, profile, vault_root

HOME = ZoneInfo("Europe/Madrid")
MAX_CHARS = 60_000
SOURCE = re.compile(r"^[a-z][a-z0-9_]{1,30}$")
ITEM_ID = re.compile(r"^[^\s\x00-\x1f]{1,200}$")
SEEN_DAYS = 90
CODE_MINUTES = 10
REPORTS = {"finance": ("relatorio_financeiro.py", "_reports/financeiro.html"), "market": ("dashboard_mercado.py", "_reports/mercado.html")}
LINK = "state/telegram.json"
_LOCK = threading.Lock()


def _graph(*args: str, timeout: int = 300) -> tuple[int, str]:
    proc = subprocess.run([sys.executable, str(ingestion.SCRIPTS / "graph.py"), *args], cwd=vault_root(),
                          capture_output=True, text=True, timeout=timeout)
    return proc.returncode, (proc.stdout if proc.stdout.strip() else proc.stderr).strip()


def _commit_or_restore(tool: str, paths: list[str], subject: str, client: str) -> dict:
    """Commit what a CLI changed; if a changed file is outside the tool's area, put the vault back and refuse."""
    root = vault_root()
    changed = versioning.changed_paths(root, paths)
    # Rules files, logs and generated indexes are not rewritten by a bulk change: put them back and go on.
    import knowledge
    kept_out = [rel for rel in changed if knowledge.RESERVED.match(rel)]
    if kept_out and versioning.is_versionable(root):
        subprocess.run(["git", "-C", str(root), "checkout", "--", *kept_out], capture_output=True, timeout=120)
        changed = versioning.changed_paths(root, paths)
    try:
        for rel in changed:
            policy.check_write(tool, rel)
    except policy.PolicyError:
        if versioning.is_versionable(root):
            subprocess.run(["git", "-C", str(root), "checkout", "--", *paths], capture_output=True, timeout=120)
            subprocess.run(["git", "-C", str(root), "clean", "-fdq", "--", *paths], capture_output=True, timeout=120)
        raise
    if not changed:
        return {"changed_files": 0, "commit": "", "push": "nothing to push"}
    if not versioning.is_versionable(root):
        return {"changed_files": len(changed), "commit": "", "push": "vault has no Git: not committed"}
    short = versioning.commit_from_agent(root, changed, subject, tool=tool, client=client, workspace=policy.workspace_name())
    return {"changed_files": len(changed), "files": changed[:40], "commit": short, "push": versioning.push(root)}


# ---------------------------------------------------------------------------
# Graph
# ---------------------------------------------------------------------------

def graph_status() -> str:
    code, output = _graph("status", "--json", "--sem-historico")
    return output[:MAX_CHARS] if code == 0 else f"failed: {output[-300:]}"


def graph_orphans() -> str:
    code, output = _graph("orfaos", "--json")
    return output[:MAX_CHARS] if code == 0 else f"failed: {output[-300:]}"


def graph_vocabulary(note_type: str = "") -> str:
    if note_type and not re.match(r"^[\w-]{1,40}$", note_type):
        raise policy.PolicyError("invalid type.")
    code, output = _graph("vocabulario", "--compacto", *(["--tipo", note_type] if note_type else []))
    return output[:MAX_CHARS] if code == 0 else f"failed: {output[-300:]}"


def graph_suggest(note: str = "", orphans_only: bool = False, limit: int = 5) -> str:
    if note and (not re.match(r"^[\w .\-/À-ÿ]{1,120}$", note) or ".." in note):
        raise policy.PolicyError("invalid note name.")
    args = ["sugerir", "--json", "--limit", str(max(1, min(int(limit), 10)))]
    args += ["--nota", note] if note else []
    args += ["--orfaos"] if orphans_only else []
    code, output = _graph(*args)
    return output[:MAX_CHARS] if code == 0 else f"failed: {output[-300:]}"


def graph_change(tool: str, apply: bool, client: str) -> dict:
    command = {"graph_derive": ("derivar", "--simular"), "graph_link_paths": ("crase", "--aplicar")}[tool]
    preview_only = not apply
    args = [command[0]] + ([command[1]] if (tool == "graph_derive") == preview_only else [])
    with ingestion._LOCK:
        code, output = _graph(*args, timeout=600)
        result = {"applied": bool(apply), "exit_code": code, "report": output[-4000:]}
        if apply:
            subject = "docs(memory): derive graph nodes from meetings" if tool == "graph_derive" else "docs(memory): turn note paths into links"
            result.update(_commit_or_restore(tool, ["memory"], subject, client))
        else:
            leftover = versioning.changed_paths(vault_root(), ["memory"])
            if leftover:  # a preview must not leave anything behind
                result.update(_commit_or_restore("graph_preview", ["memory"], "", client))
        return result


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

def report_generate(kind: str, client: str = "unknown") -> dict:
    if policy.workspace_name() != "personal":
        raise policy.PolicyError("reports belong to the personal workspace; this server serves the work one.")
    if kind not in REPORTS:
        raise policy.PolicyError(f"unknown report '{kind}'. Use one of: {', '.join(REPORTS)}.")
    script, path = REPORTS[kind]
    policy.check_write("report_generate", path)
    with ingestion._LOCK:
        code, output = effects._legacy(script)
        if code != 0 and kind == "market":  # no snapshot of the spreadsheet: fall back to the built-in product rules
            code, output = effects._legacy(script, "--sem-planilha")
        if code != 0:
            hint = " The finance report reads the ledger: load a snapshot first (ledger_snapshot_load)." if kind == "finance" else ""
            raise RuntimeError(f"the report was not generated: {output[-300:]}{hint}")
        return {"report": kind, "path": path, "summary": output[-800:], **_commit_or_restore("report_generate", [path], f"docs(reports): regenerate the {kind} report", client)}


# ---------------------------------------------------------------------------
# Triage state
# ---------------------------------------------------------------------------

def _state_file() -> str:
    return f"state/{profile()}/ciclo.json"


def _load_state() -> dict:
    path = vault_root() / _state_file()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"schema_version": 1, "profile": profile()}


def _source(source: str) -> str:
    if not SOURCE.match(source or ""):
        raise policy.PolicyError("invalid source: a short lowercase name such as gmail_corporativo, gmail_pessoal, calendar, slack, jira, github.")
    if source.startswith("reunioes_"):
        raise policy.PolicyError("the meeting checkpoints belong to the meeting capture (meeting_capture_begin).")
    return source


def _ids(ids: list[str]) -> list[str]:
    if not isinstance(ids, list) or len(ids) > 2000:
        raise policy.PolicyError("give the item ids as a list (2000 at most).")
    clean = [str(i).strip() for i in ids]
    if not all(ITEM_ID.match(i) for i in clean):
        raise policy.PolicyError("invalid item id: each one is the stable id the source gives the item, with no spaces.")
    return clean


def triage_state(source: str) -> dict:
    source = _source(source)
    state = _load_state()
    return {"source": source, "cursor": (state.get("last_checked") or {}).get(source),
            "handled_items": len((state.get("seen") or {}).get(source) or {}),
            "next": "read the source from the cursor with your connector, then ask triage_filter which items are new."}


def triage_filter(source: str, ids: list[str]) -> dict:
    source, ids = _source(source), _ids(ids)
    seen = (_load_state().get("seen") or {}).get(source) or {}
    new = [i for i in dict.fromkeys(ids) if i not in seen]
    return {"source": source, "given": len(ids), "new": new, "already_handled": len(set(ids)) - len(new)}


def triage_mark(source: str, ids: list[str], cursor: str = "", client: str = "unknown") -> dict:
    source, ids = _source(source), _ids(ids)
    cursor = " ".join((cursor or "").split())
    if len(cursor) > 80:
        raise policy.PolicyError("'cursor' takes at most 80 characters: a timestamp or the source's own position marker.")
    target = policy.check_write("triage_mark", _state_file())
    with _LOCK:
        state = _load_state()
        today = datetime.now(HOME).date()
        seen = state.setdefault("seen", {}).setdefault(source, {})
        for item in ids:
            seen.setdefault(item, today.isoformat())
        oldest = (today - timedelta(days=SEEN_DAYS)).isoformat()
        for item in [i for i, day in seen.items() if str(day) < oldest]:
            del seen[item]
        state.setdefault("last_checked", {})[source] = cursor or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        root = vault_root()
        result = {"source": source, "marked": len(ids), "cursor": state["last_checked"][source], "handled_items": len(seen)}
        if versioning.is_versionable(root):
            short = versioning.commit_from_agent(root, [_state_file()], f"chore(state): mark {source} items as handled",
                                                 tool="triage_mark", client=client, workspace=policy.workspace_name())
            result.update(commit=short, push=versioning.push(root) if short else "nothing to push")
        return result


# ---------------------------------------------------------------------------
# Linking the notification chat
# ---------------------------------------------------------------------------

def _code_file() -> Path:
    return data_dir() / "notify-link.json"


def notify_link_begin() -> dict:
    if not (os.environ.get("TELEGRAM_BOT") or "").strip():
        raise policy.PolicyError("notifications are not configured: this server has no bot token in its environment.")
    code = f"{secrets.randbelow(10 ** 8):08d}"
    expires = datetime.now(timezone.utc) + timedelta(minutes=CODE_MINUTES)
    _code_file().parent.mkdir(parents=True, exist_ok=True)
    _code_file().write_text(json.dumps({"code": code, "expires": expires.isoformat()}), encoding="utf-8")
    return {"code": code, "valid_for_minutes": CODE_MINUTES,
            "next": "ask the owner to send exactly this code, as a private message, to the notification bot from the Telegram "
                    "account that should receive the notices; then call notify_link_confirm. Never send the code anywhere yourself."}


def notify_link_confirm(client: str = "unknown") -> str:
    path = _code_file()
    if not path.is_file():
        return "refused: no pairing in progress. Start with notify_link_begin."
    pairing = json.loads(path.read_text(encoding="utf-8"))
    if datetime.fromisoformat(pairing["expires"]) < datetime.now(timezone.utc):
        path.unlink(missing_ok=True)
        return "refused: the code expired. Start again with notify_link_begin."
    proc = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "telegram_link.py"), pairing["code"]],
                          cwd=vault_root(), capture_output=True, text=True, timeout=60)
    try:
        found = json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        return "failed: the bot could not be queried."
    if "error" in found:
        return f"refused: {found['error']}" if proc.returncode == 1 and "reached" not in found["error"] else f"failed: {found['error']}"
    target = policy.check_write("notify_link_confirm", LINK)
    previous = json.loads(target.read_text(encoding="utf-8")).get("chat_id") if target.is_file() else None
    if previous and str(previous) != found["chat_id"]:
        # The chat that stops receiving is told, so a link the owner did not make does not go unnoticed.
        effects.notify_owner("As notificações do Personal OS foram vinculadas a **outro chat** agora. Se não foi você, revise o vínculo.",
                             "⚠️ Vínculo alterado", silent=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"chat_id": found["chat_id"], "usuario": found["user"] or None,
                                  "vinculado_em": datetime.now(timezone.utc).isoformat(timespec="seconds")}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    path.unlink(missing_ok=True)
    root = vault_root()
    if versioning.is_versionable(root):
        versioning.commit_from_agent(root, [LINK], "chore(state): link the notification chat", tool="notify_link_confirm",
                                     client=client, workspace=policy.workspace_name())
        versioning.push(root)
    effects.notify_owner("Este chat passou a receber os avisos do Personal OS.", "✅ Chat vinculado", silent=False)
    return "linked: notices now go to the chat that sent the code" + (" (the previous chat was told)." if previous and str(previous) != found["chat_id"] else ".")


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

def register(server) -> None:
    def answer(call, **kwargs) -> str:
        try:
            return json.dumps(call(**kwargs), ensure_ascii=False, indent=1)
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
            return f"failed: {error}"

    @policy.tool(server, effect="read", description="The graph of notes in numbers: nodes, links, density, orphans, disconnected islands and links to notes that do not exist yet.")
    def graph_status_tool() -> str:
        return graph_status()

    @policy.tool(server, effect="read", description="Notes with no link to or from any other note: the work queue for connecting the workspace.")
    def graph_orphans_tool() -> str:
        return graph_orphans()

    @policy.tool(server, effect="read", description=(
        "Notes that exist and can be linked, one per line, optionally of one type (the front matter 'type'). Use it before "
        "writing a note, to link with [[name]] only to notes that exist."))
    def graph_vocabulary_tool(note_type: str = "") -> str:
        return graph_vocabulary(note_type)

    @policy.tool(server, effect="read", description=(
        "Links the semantic index thinks are missing: for one note, for the orphans, or overall. Suggestions only; "
        "add the ones that make sense with note_edit."))
    def graph_suggest_tool(note: str = "", orphans_only: bool = False, limit: int = 5) -> str:
        return graph_suggest(note, orphans_only, limit)

    @policy.tool(server, effect="write", description=(
        "Generates the notes for people, teams, meeting series and themes from the stored meetings (work workspace). "
        "Without apply=true it only reports what it would write."))
    def graph_derive_tool(apply: bool = False, ctx: Context | None = None) -> str:
        return answer(graph_change, tool="graph_derive", apply=apply, client=policy.client_name(ctx))

    @policy.tool(server, effect="write", description=(
        "Turns note paths written in backticks into [[links]] when the note exists. Without apply=true it only reports."))
    def graph_link_paths_tool(apply: bool = False, ctx: Context | None = None) -> str:
        return answer(graph_change, tool="graph_link_paths", apply=apply, client=policy.client_name(ctx))

    @policy.tool(server, effect="write", description=(
        "Regenerates an interactive HTML report in the personal workspace: 'finance' (the ledger over time; needs a "
        "ledger snapshot loaded) or 'market' (grocery tickets, item by item). The page is stored under _reports/."))
    def report_generate_tool(kind: str, ctx: Context | None = None) -> str:
        return answer(report_generate, kind=kind, client=policy.client_name(ctx))

    @policy.tool(server, effect="read", description=(
        "Triage state of a source you read with your own connector (for example gmail_corporativo, gmail_pessoal, "
        "calendar, slack, jira, github): the cursor of the last triage and how many items are already handled."))
    def triage_state_tool(source: str) -> str:
        return answer(triage_state, source=source)

    @policy.tool(server, effect="read", description=(
        "Given the ids of the items a source returned, answers which ones were not handled yet. Triage only those."))
    def triage_filter_tool(source: str, ids: list[str]) -> str:
        return answer(triage_filter, source=source, ids=ids)

    @policy.tool(server, effect="write", description=(
        "Marks items of a source as handled and moves its cursor, after you dealt with them (noted, proposed as a task, "
        "drafted a reply with your connector, or judged irrelevant). 'cursor' is where the next triage starts; "
        "without it, now. Do not mark what you could not read."))
    def triage_mark_tool(source: str, ids: list[str], cursor: str = "", ctx: Context | None = None) -> str:
        return answer(triage_mark, source=source, ids=ids, cursor=cursor, client=policy.client_name(ctx))

    @policy.tool(server, effect="write", description=(
        "Starts linking a Telegram chat to receive the owner's notices: answers a one-time code the OWNER must send to "
        "the bot, as a private message, from the account that should receive them. Use only when the owner asks to link or change the chat."))
    def notify_link_begin_tool() -> str:
        return answer(notify_link_begin)

    @policy.tool(server, effect="external", description=(
        "Finishes linking the notification chat: checks that a private chat sent the code to the bot and links it. "
        "If another chat was linked before, it is told about the change."))
    def notify_link_confirm_tool(ctx: Context | None = None) -> str:
        return notify_link_confirm(policy.client_name(ctx))
