"""Writing knowledge: the daily log, curated notes, the inbox and the run record.

In the legacy system an agent edited files in the repository. Here it asks the
engine, which decides where the text lands, refuses what does not belong, and
commits. Nothing in this module reaches outside the vault.

- daily_log_append: one dated entry at the end of today's log. Append only.
- note_create / note_edit: curated notes under the workspace memory. A note is
  never overwritten blind: creating refuses an existing path, editing replaces
  one exact passage (or appends).
- inbox_list / inbox_mark_triaged: the queue capture_create fills.
- run_record: the line that says a recurring job ran, which runs_missing reads.
- index_refresh: brings the search index up to date after writing.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import Context

import ingestion
import policy
import versioning
from sb_paths import profile, vault_root

HOME, WORK = ZoneInfo("Europe/Madrid"), ZoneInfo("America/Sao_Paulo")
MAX_BYTES = 256 * 1024
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SEGMENT = re.compile(r"^[\w][\w .()\-À-ÿ]{0,100}$")
TASK = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
RESULTS = {"ok": "ok", "empty": "vazio", "failed": "falha"}
INBOX = "00-Inbox/cowork/"
# Files under the workspace memory that notes tools never touch: generated
# mirrors and indexes, the log (it has its own tool) and the heartbeat rules.
RESERVED = re.compile(r"^memory/[^/]+/(daily/|HEARTBEAT\.md$|reunioes/indice[^/]*\.md$|releases/indice[^/]*\.md$)")
_LOCK = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _both_zones(moment: datetime) -> str:
    return f"{moment.astimezone(HOME):%H:%M} Madrid / {moment.astimezone(WORK):%H:%M} BRT"


def _text(value: str, what: str, limit: int = MAX_BYTES) -> str:
    if not (value or "").strip():
        raise policy.PolicyError(f"empty {what}.")
    if len(value.encode("utf-8")) > limit:
        raise policy.PolicyError(f"the {what} is larger than {limit} bytes.")
    policy.refuse_secrets(value, what)
    return value


def _one_line(value: str, what: str, limit: int = 160) -> str:
    line = " ".join((value or "").split())
    if not line or len(line) > limit:
        raise policy.PolicyError(f"'{what}' is required, one line of at most {limit} characters.")
    return line


def _commit(paths: list[str], subject: str, tool: str, client: str) -> str:
    root = vault_root()
    if not versioning.is_versionable(root):
        return "vault has no Git: not committed"
    short = versioning.commit_from_agent(root, paths, subject, tool=tool, client=client, workspace=policy.workspace_name())
    return f"commit {short}; {versioning.push(root)}"


def _note_path(tool: str, path: str) -> tuple[str, Path]:
    rel = Path((path or "").strip()).as_posix()
    parts = rel.split("/")
    if not rel.endswith(".md") or len(parts) < (2 if tool == "note_edit" else 3) or len(parts) > 7 or not all(SEGMENT.match(p) for p in parts):
        raise policy.PolicyError("invalid path: give a note path relative to the workspace, ending in .md, such as memory/<workspace folder>/projetos/nome.md.")
    target = policy.check_write(tool, rel)
    if RESERVED.match(rel):
        raise policy.PolicyError(f"'{rel}' is not written by this tool (generated file, log or rules).")
    return rel, target


# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------

def daily_log_append(heading: str, content: str, date: str = "", client: str = "unknown") -> dict:
    heading, content = _one_line(heading, "heading"), _text(content, "entry")
    now = _now()
    today = now.astimezone(HOME).date()
    day = today.isoformat() if not date else date
    if not DATE.match(day):
        raise policy.PolicyError("invalid date: use YYYY-MM-DD.")
    try:
        distance = (datetime.strptime(day, "%Y-%m-%d").date() - today).days
    except ValueError:
        raise policy.PolicyError("invalid date: use YYYY-MM-DD.")
    if not -7 <= distance <= 0:
        raise policy.PolicyError("the daily log takes entries for today or the last seven days.")
    rel = f"memory/{profile()}/daily/{day}.md"
    target = policy.check_write("daily_log_append", rel)
    with _LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        existing = target.read_text(encoding="utf-8") if target.is_file() else f"# {day}\n"
        entry = f"## {_both_zones(now)} — {heading}\n\n{content.strip()}\n"
        target.write_text(existing.rstrip("\n") + "\n\n" + entry, encoding="utf-8")
        return {"path": rel, "heading": f"{_both_zones(now)} — {heading}", "result": _commit([rel], f"docs(daily): log entry for {day}", "daily_log_append", client)}


def note_create(path: str, content: str, distills: list[str] | None = None, client: str = "unknown") -> dict:
    rel, target = _note_path("note_create", path)
    content = _text(content, "note")
    ids = [str(i).strip() for i in (distills or [])]
    with ingestion._LOCK:
        if target.exists():
            raise policy.PolicyError(f"'{rel}' already exists. Read it with note_read and change it with note_edit.")
        if ids:
            known = {d["id"] for d in ingestion._documents()}
            unknown = [i for i in ids if i not in known]
            if unknown:
                raise policy.PolicyError("unknown document id(s) in 'distills': " + ", ".join(unknown[:10]) + ". See ingestion_pending.")
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "x", encoding="utf-8") as handle:
            handle.write(content if content.endswith("\n") else content + "\n")
        paths = [rel]
        for doc_id in ids:
            code, out, err = ingestion._cli("destilado", doc_id, "--nota", rel)
            if code != 0:
                raise RuntimeError(f"the note was written but '{doc_id}' could not be marked as distilled: {(err or out).strip()[-200:]}")
        if ids:
            paths.append(ingestion.MANIFEST)
        return {"path": rel, "distilled": ids, "result": _commit(paths, f"docs(memory): add {Path(rel).stem}", "note_create", client)}


def note_edit(path: str, new_text: str, old_text: str = "", client: str = "unknown") -> dict:
    rel, target = _note_path("note_edit", path)
    new_text = _text(new_text, "new text")
    with _LOCK:
        if not target.is_file():
            raise policy.PolicyError(f"'{rel}' does not exist. Create it with note_create.")
        current = target.read_text(encoding="utf-8")
        if old_text:
            found = current.count(old_text)
            if found != 1:
                raise policy.PolicyError(
                    ("'old_text' was not found in the note" if found == 0 else f"'old_text' appears {found} times in the note")
                    + ": give one exact passage, copied from note_read, long enough to be unique.")
            updated, how = current.replace(old_text, new_text, 1), "replaced one passage"
        else:
            updated, how = current.rstrip("\n") + "\n\n" + new_text.strip("\n") + "\n", "appended at the end"
        if len(updated.encode("utf-8")) > 4 * MAX_BYTES:
            raise policy.PolicyError("the note would become too large.")
        target.write_text(updated, encoding="utf-8")
        return {"path": rel, "change": how, "result": _commit([rel], f"docs(memory): update {Path(rel).stem}", "note_edit", client)}


def _front_matter(text: str) -> dict:
    if not text.startswith("---\n"):
        return {}
    block = text.split("---\n", 2)[1]
    return {k.strip(): v.strip().strip('"') for k, _, v in (line.partition(":") for line in block.splitlines()) if _}


def inbox_list(include_triaged: bool = False, limit: int = 50) -> dict:
    folder = vault_root() / INBOX
    items = []
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        meta = _front_matter(path.read_text(encoding="utf-8", errors="replace"))
        if "triado" not in meta or (meta["triado"] == "true" and not include_triaged):
            continue
        items.append({"path": INBOX + path.name, "title": meta.get("titulo"), "source": meta.get("origem"),
                      "captured_at": meta.get("capturado_em"), "triaged": meta["triado"] == "true", "destination": meta.get("destino")})
    cap = max(1, min(int(limit), 200))
    return {"waiting": sum(1 for i in items if not i["triaged"]), "showing": min(cap, len(items)), "captures": items[:cap]}


def inbox_mark_triaged(path: str, destination: str, client: str = "unknown") -> dict:
    rel = Path((path or "").strip()).as_posix()
    target = policy.check_write("inbox_mark_triaged", rel)
    destination = _one_line(destination, "destination", 200)
    with _LOCK:
        if not target.is_file() or not rel.endswith(".md"):
            raise policy.PolicyError(f"'{rel}' is not a capture in the inbox. See inbox_list.")
        text = target.read_text(encoding="utf-8")
        parts = text.split("---\n", 2) if text.startswith("---\n") else []
        if len(parts) < 3 or "triado: false\n" not in parts[1]:
            raise policy.PolicyError(f"'{rel}' is not waiting for triage.")
        parts[1] = parts[1].replace("triado: false\n", f"triado: true\ndestino: {json.dumps(destination, ensure_ascii=False)}\n", 1)
        updated = "---\n".join(parts)
        target.write_text(updated, encoding="utf-8")
        return {"path": rel, "destination": destination, "result": _commit([rel], "chore(inbox): mark capture as triaged", "inbox_mark_triaged", client)}


def run_record(task: str, result: str, started_at: str = "", client: str = "unknown") -> dict:
    if not TASK.match(task or ""):
        raise policy.PolicyError("invalid task: a short lowercase name such as heartbeat, fechamento, reunioes, financas.")
    if result not in RESULTS:
        raise policy.PolicyError(f"invalid result: use one of {', '.join(RESULTS)}.")
    now = _now()
    try:
        started = datetime.fromisoformat(started_at.replace("Z", "+00:00")) if started_at else now
    except ValueError:
        raise policy.PolicyError("'started_at' must be an ISO 8601 timestamp.")
    started = started if started.tzinfo else started.replace(tzinfo=timezone.utc)
    if not now - timedelta(days=1) <= started <= now + timedelta(minutes=5):
        raise policy.PolicyError("'started_at' must be within the last 24 hours.")
    stamp = lambda m: m.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    session = "engine-" + (re.sub(r"[^a-z0-9]+", "-", client.lower()).strip("-")[:40] or "unknown")
    rel = f"state/{profile()}/runs.ndjson"
    target = policy.check_write("run_record", rel)
    # Same keys and order as the legacy writer, which runs_missing reads.
    line = json.dumps({"tarefa": task, "perfil": profile(), "inicio": stamp(started), "fim": stamp(now),
                       "resultado": RESULTS[result], "sessao": session}, ensure_ascii=False, separators=(",", ":"))
    with _LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        return {"task": task, "result": result, "started_at": stamp(started), "finished_at": stamp(now),
                "record": _commit([rel], f"chore(state): record {task} run ({result})", "run_record", client)}


def index_refresh() -> str:
    proc = subprocess.run([sys.executable, str(ingestion.SCRIPTS / "memory_index.py"), "--incremental", "--quiet"],
                          cwd=vault_root(), capture_output=True, text=True, timeout=900)
    tail = (proc.stdout.strip() or proc.stderr.strip())[-600:]
    return tail if proc.returncode == 0 else f"failed: the index could not be refreshed: {tail}"


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

def register(server) -> None:
    def answer(call, **kwargs) -> str:
        try:
            return json.dumps(call(**kwargs), ensure_ascii=False, indent=1)
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            return f"failed: {error}"

    @policy.tool(server, effect="write", description=(
        "Adds one entry to the workspace daily log: what happened, what was decided, what is pending. "
        "The engine dates it in both timezones and appends it; earlier entries are never changed. "
        "'date' is only for an entry about one of the last seven days."))
    def daily_log_append_tool(heading: str, content: str, date: str = "", ctx: Context | None = None) -> str:
        return answer(daily_log_append, heading=heading, content=content, date=date, client=policy.client_name(ctx))

    @policy.tool(server, effect="write", description=(
        "Creates a curated note in the workspace memory (a person, a project, a topic, a meeting note). "
        "Refused when the path exists: use note_edit. 'distills' lists ids of original documents "
        "(from ingestion_pending) this note was distilled from; they are marked as distilled, pointing to the note. "
        "Read the matching procedure with instruction_read before writing a kind of note that has one."))
    def note_create_tool(path: str, content: str, distills: list[str] | None = None, ctx: Context | None = None) -> str:
        """
        Args:
            path: relative to the workspace, under its memory folder, ending in .md.
            content: the whole note, in Markdown, front matter included when the kind of note has one.
            distills: ids of original documents this note distills.
        """
        return answer(note_create, path=path, content=content, distills=distills, client=policy.client_name(ctx))

    @policy.tool(server, effect="write", description=(
        "Changes an existing curated note, including the workspace consolidated memory. With 'old_text', "
        "replaces that exact passage (copy it from note_read; it must appear once) by 'new_text'. "
        "Without 'old_text', appends 'new_text' at the end. It also reaches this workspace's copy of "
        "memory/MEMORY.md, memory/USER.md and memory/HABITS.md. The identity document, logs and "
        "generated indexes cannot be changed."))
    def note_edit_tool(path: str, new_text: str, old_text: str = "", ctx: Context | None = None) -> str:
        return answer(note_edit, path=path, new_text=new_text, old_text=old_text, client=policy.client_name(ctx))

    @policy.tool(server, effect="read", description=(
        "Captures waiting in the inbox to be triaged (what capture_create stored): path, title, source and when. "
        "Open one with note_read. After moving what matters to a note, the log or a task, mark it with inbox_mark_triaged."))
    def inbox_list_tool(include_triaged: bool = False, limit: int = 50) -> str:
        return answer(inbox_list, include_triaged=include_triaged, limit=limit)

    @policy.tool(server, effect="write", description=(
        "Marks an inbox capture as triaged and records where its content went (a note path, 'daily log', "
        "a task reference, or 'discarded: <reason>'). The capture itself is kept."))
    def inbox_mark_triaged_tool(path: str, destination: str, ctx: Context | None = None) -> str:
        return answer(inbox_mark_triaged, path=path, destination=destination, client=policy.client_name(ctx))

    @policy.tool(server, effect="write", description=(
        "Records that a recurring job ran to the end, even when it found nothing: task name, result "
        "(ok, empty, failed) and when it started. This is what runs_missing reads; a job that does not "
        "record its run shows up as missed."))
    def run_record_tool(task: str, result: str, started_at: str = "", ctx: Context | None = None) -> str:
        return answer(run_record, task=task, result=result, started_at=started_at, client=policy.client_name(ctx))

    @policy.tool(server, effect="write", description=(
        "Brings the search index up to date with what was written since it was last built. Call it "
        "after a session that created or changed notes; it can take a minute. The index lives outside "
        "the vault: nothing is committed."))
    def index_refresh_tool() -> str:
        return index_refresh()
