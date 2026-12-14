"""Tasks: a short list of what matters, kept in the vault.

The previous system mirrored every GitHub issue, and a list that long stops
being read. This one is built to stay small:

- **Admission.** Something is a task only when it is an obligation: a
  *commitment* (someone is waiting for it), a *deadline* (an external date) or a
  *decision* (only the owner can make it). It must say what done means and why
  it matters. Ideas, readings and nice-to-haves are not tasks: they go to the
  inbox (capture_create) or to a note.
- **Agents propose, the owner decides.** What an agent finds on its own (in a
  meeting, in mail) enters as a proposal. A proposal nobody accepts in seven
  days is dropped by itself.
- **Hard limits.** Three in focus, twelve active, ten waiting on someone, eight
  proposals. Over the limit the engine refuses and names what could leave:
  adding one thing means deciding about another.
- **Decay.** An active task with no date and no change in fourteen days is
  flagged stale, and the board asks: keep or drop.

Storage: an append-only event log, state/<profile>/tasks.ndjson, replayed into
the current state; memory/tarefas.md is the board generated from it. Each
workspace has its own list. Nothing here reaches outside the vault.
"""
from __future__ import annotations

import json
import re
import threading
import unicodedata
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import Context

import policy
import versioning
from sb_paths import profile, vault_root

HOME = ZoneInfo("Europe/Madrid")
BOARD = "memory/tarefas.md"
KINDS = {"commitment": "compromisso", "deadline": "prazo", "decision": "decisão"}
OPEN = ("focus", "active", "waiting")
LIMITS = {"focus": 3, "active": 12, "waiting": 10, "proposed": 8}
PROPOSAL_DAYS = 7
STALE_DAYS = 14
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ID = re.compile(r"^t\d{1,6}$")
_LOCK = threading.Lock()


def _log() -> str:
    return f"state/{profile()}/tasks.ndjson"


def _today() -> date:
    return datetime.now(HOME).date()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _line(value: str, what: str, minimum: int, limit: int) -> str:
    text = " ".join((value or "").split())
    if len(text) < minimum or len(text) > limit:
        raise policy.PolicyError(f"'{what}' is required: one line, {minimum} to {limit} characters.")
    policy.refuse_secrets(text, what)
    return text


def _date(value: str, what: str = "due") -> str:
    if not value:
        return ""
    try:
        if not DATE.match(value):
            raise ValueError
        date.fromisoformat(value)
    except ValueError:
        raise policy.PolicyError(f"invalid '{what}': use YYYY-MM-DD.")
    return value


def _key(title: str) -> str:
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", plain).strip()


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def _events() -> list[dict]:
    path = vault_root() / _log()
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _replay(events: list[dict]) -> dict[str, dict]:
    tasks: dict[str, dict] = {}
    for event in events:
        task = tasks.setdefault(event["id"], {"id": event["id"], "notes": []})
        if event.get("note"):
            task["notes"].append({"at": event["at"], "note": event["note"]})
        task.update({k: v for k, v in event.items() if k not in ("at", "note", "id")})
        task["updated_at"] = event["at"]
        task.setdefault("created_at", event["at"])
    return tasks


def _age_days(stamp: str) -> int:
    return (_today() - datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(HOME).date()).days


def _expired(task: dict) -> bool:
    return task["status"] == "proposed" and _age_days(task["created_at"]) >= PROPOSAL_DAYS


def _state() -> dict[str, dict]:
    """Current tasks, with proposals past their time already counted as dropped."""
    tasks = _replay(_events())
    for task in tasks.values():
        if _expired(task):
            task.update(status="dropped", reason="expired: not accepted in seven days", unrecorded_expiry=True)
    return tasks


def _flags(task: dict) -> list[str]:
    flags = []
    if task["status"] in OPEN and task.get("due"):
        days = (date.fromisoformat(task["due"]) - _today()).days
        flags += ["overdue"] if days < 0 else ["due today"] if days == 0 else ["due within 48h"] if days <= 2 else []
    if task["status"] in ("focus", "active") and not task.get("due") and _age_days(task["updated_at"]) >= STALE_DAYS:
        flags.append("stale: keep or drop?")
    if task["status"] == "proposed":
        flags.append(f"expires in {max(0, PROPOSAL_DAYS - _age_days(task['created_at']))} day(s)")
    return flags


def _view(task: dict) -> dict:
    keys = ("id", "title", "kind", "status", "outcome", "why", "due", "waiting", "source", "proposed_by", "reason")
    return {**{k: task[k] for k in keys if task.get(k)}, "flags": _flags(task), "updated_at": task["updated_at"]}


def _order(task: dict):
    return (task.get("due") or "9999", task["created_at"])


def _attention(tasks: list[dict]) -> list[dict]:
    return [t for t in tasks if t["status"] in OPEN and (
        any(f.startswith(("overdue", "due")) for f in _flags(t)) or (t["kind"] == "decision" and t["status"] != "waiting"))]


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def _board_text(tasks: dict[str, dict]) -> str:
    open_tasks = sorted((t for t in tasks.values() if t["status"] in OPEN), key=_order)
    proposed = sorted((t for t in tasks.values() if t["status"] == "proposed"), key=_order)

    def row(t: dict) -> str:
        extra = [KINDS[t["kind"]]] + ([f"prazo {t['due']}"] if t.get("due") else []) + ([f"espera: {t['waiting']}"] if t.get("waiting") else [])
        marks = "".join({"overdue": " 🔴", "due today": " 🟠", "due within 48h": " 🟡"}.get(f, "") for f in _flags(t))
        stale = " · **parada há mais de 14 dias: manter ou largar?**" if any(f.startswith("stale") for f in _flags(t)) else ""
        return f"- `{t['id']}`{marks} **{t['title']}** — {' · '.join(extra)}{stale}\n  - Pronto quando: {t['outcome']}\n  - Por que importa: {t['why']}"

    def section(title: str, items: list[dict], empty: str) -> list[str]:
        return [f"## {title}", "", *([row(t) for t in items] or [f"_{empty}_"]), ""]

    counts = {s: sum(1 for t in open_tasks if t["status"] == s) for s in OPEN}
    lines = ["---", "title: Tarefas", f"atualizado: {datetime.now(HOME).strftime('%Y-%m-%dT%H:%M')}", "gerado_por: engine (tasks.py)", "---", "",
             "# Tarefas", "",
             f"_{counts['focus']}/{LIMITS['focus']} em foco · {counts['active']}/{LIMITS['active']} ativas · "
             f"{counts['waiting']}/{LIMITS['waiting']} aguardando · {len(proposed)}/{LIMITS['proposed']} propostas_", "",
             "Só entra aqui o que é obrigação: compromisso, prazo ou decisão. Gerado pelo engine; não edite à mão.", ""]
    lines += section("Atenção", sorted(_attention(open_tasks), key=_order), "nada vencendo e nenhuma decisão pendente")
    lines += section("Foco", [t for t in open_tasks if t["status"] == "focus"], "nada em foco")
    lines += section("Ativas", [t for t in open_tasks if t["status"] == "active"], "nenhuma")
    lines += section("Aguardando terceiros", [t for t in open_tasks if t["status"] == "waiting"], "nada")
    lines += section("Propostas (aguardam sua decisão; somem em 7 dias)", proposed, "nenhuma")
    return "\n".join(lines)


def _write(events: list[dict], subject: str, tool: str, client: str) -> str:
    """Append events (plus any expiry not recorded yet), regenerate the board, commit both."""
    root = vault_root()
    log = policy.check_write(tool, _log())
    board = policy.check_write(tool, BOARD)
    pending = [{"at": _now(), "id": t["id"], "status": "dropped", "reason": t["reason"]}
               for t in _state().values() if t.get("unrecorded_expiry")]
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as handle:
        for event in pending + events:
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
    board.parent.mkdir(parents=True, exist_ok=True)
    board.write_text(_board_text(_state()), encoding="utf-8")
    if not versioning.is_versionable(root):
        return "vault has no Git: not committed"
    short = versioning.commit_from_agent(root, [_log(), BOARD], subject, tool=tool, client=client, workspace=policy.workspace_name())
    return f"commit {short}; {versioning.push(root)}"


def _room(tasks: dict[str, dict], status: str, leaving: str = "") -> None:
    """Refuse when a list is full, naming what could leave."""
    inside = sorted((t for t in tasks.values() if t["status"] == status and t["id"] != leaving), key=lambda t: t["updated_at"])
    if len(inside) < LIMITS[status]:
        return
    oldest = "; ".join(f"{t['id']} {t['title']}" for t in inside[:4])
    raise policy.PolicyError(
        f"the '{status}' list is full ({LIMITS[status]}). Something has to leave first: finish, drop or move one. "
        f"Longest without change: {oldest}. Ask the owner which; do not decide for them.")


def _create(status: str, tool: str, *, title: str, outcome: str, why: str, kind: str, due: str, waiting: str, source: str, client: str) -> dict:
    title, outcome, why = _line(title, "title", 5, 120), _line(outcome, "outcome", 10, 300), _line(why, "why", 10, 300)
    if kind not in KINDS:
        raise policy.PolicyError(
            f"'{kind}' is not a kind of task. A task is a commitment (someone is waiting), a deadline (an external date) or a "
            "decision (only the owner can make it). An idea, a reading or a nice-to-have is not a task: use capture_create.")
    due = _date(due)
    waiting, source = " ".join((waiting or "").split())[:120], " ".join((source or "").split())[:200]
    if kind == "deadline" and not due:
        raise policy.PolicyError("a deadline needs 'due' (YYYY-MM-DD).")
    if kind == "commitment" and not waiting:
        raise policy.PolicyError("a commitment needs 'waiting': who is waiting for it.")
    with _LOCK:
        tasks = _state()
        for other in tasks.values():
            if other["status"] in OPEN + ("proposed",) and _key(other["title"]) == _key(title):
                raise policy.PolicyError(f"there is already an open task with this title: {other['id']} ({other['status']}).")
        _room(tasks, status)
        task_id = f"t{max([int(t[1:]) for t in tasks] or [0]) + 1}"
        event = {"at": _now(), "id": task_id, "title": title, "outcome": outcome, "why": why, "kind": kind, "status": status,
                 **({"due": due} if due else {}), **({"waiting": waiting} if waiting else {}), **({"source": source} if source else {}),
                 **({"proposed_by": client} if status == "proposed" else {})}
        result = _write([event], f"chore(tasks): {'propose' if status == 'proposed' else 'add'} {task_id}", tool, client)
        return {"task": _view(_state()[task_id]), "result": result}


def propose(client: str = "unknown", **fields) -> dict:
    return _create("proposed", "task_propose", client=client, **fields)


def add(client: str = "unknown", **fields) -> dict:
    return _create("active", "task_add", client=client, **fields)


def _get(tasks: dict[str, dict], task_id: str) -> dict:
    if not ID.match(task_id or "") or task_id not in tasks:
        raise policy.PolicyError(f"unknown task '{task_id}'. See tasks_board.")
    return tasks[task_id]


def decide(task_id: str, decision: str, reason: str = "", client: str = "unknown") -> dict:
    if decision not in ("accept", "drop"):
        raise policy.PolicyError("'decision' is accept or drop.")
    with _LOCK:
        tasks = _state()
        task = _get(tasks, task_id)
        if task["status"] != "proposed":
            raise policy.PolicyError(f"{task_id} is not a proposal (it is '{task['status']}'" + (f": {task['reason']}" if task.get("reason") else "") + ").")
        if decision == "accept":
            _room(tasks, "active")
            event = {"at": _now(), "id": task_id, "status": "active"}
        else:
            event = {"at": _now(), "id": task_id, "status": "dropped", "reason": " ".join((reason or "not accepted").split())[:200]}
        result = _write([event], f"chore(tasks): {decision} {task_id}", "task_decide", client)
        return {"task": _view(_state()[task_id]), "result": result}


def update(task_id: str, status: str = "", due: str = "", waiting: str = "", note: str = "", reason: str = "", client: str = "unknown") -> dict:
    if status and status not in ("focus", "active", "waiting", "done", "dropped"):
        raise policy.PolicyError("'status' is one of: focus, active, waiting, done, dropped.")
    with _LOCK:
        tasks = _state()
        task = _get(tasks, task_id)
        if task["status"] not in OPEN:
            raise policy.PolicyError(f"{task_id} is '{task['status']}': " + ("decide it with task_decide." if task["status"] == "proposed" else "it is closed."))
        event: dict = {"at": _now(), "id": task_id}
        if status and status != task["status"]:
            if status in LIMITS:
                _room(tasks, status, leaving=task_id)
            if status == "waiting" and not (waiting or task.get("waiting")):
                raise policy.PolicyError("'waiting' is required: who or what this is waiting on.")
            if status == "dropped" and not (reason or "").strip():
                raise policy.PolicyError("'reason' is required to drop a task: one line on why it no longer matters.")
            event["status"] = status
        if due:
            event["due"] = "" if due == "none" else _date(due)
            if task["kind"] == "deadline" and not event["due"]:
                raise policy.PolicyError("a deadline cannot lose its date: drop it or change the date.")
        if waiting:
            event["waiting"] = " ".join(waiting.split())[:120]
        if reason:
            event["reason"] = " ".join(reason.split())[:200]
        if note:
            event["note"] = _line(note, "note", 3, 400)
        if len(event) == 2:
            raise policy.PolicyError("nothing to change: give status, due, waiting or note.")
        result = _write([event], f"chore(tasks): update {task_id}" + (f" ({event['status']})" if event.get("status") else ""), "task_update", client)
        return {"task": _view(_state()[task_id]), "result": result}


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def board(section: str = "") -> dict:
    tasks = list(_state().values())
    groups = {
        "attention": sorted(_attention(tasks), key=_order),
        "focus": sorted((t for t in tasks if t["status"] == "focus"), key=_order),
        "active": sorted((t for t in tasks if t["status"] == "active"), key=_order),
        "waiting": sorted((t for t in tasks if t["status"] == "waiting"), key=_order),
        "proposed": sorted((t for t in tasks if t["status"] == "proposed"), key=_order),
    }
    if section and section not in groups:
        raise policy.PolicyError("invalid section. Use: " + ", ".join(groups) + ", or none for the whole board.")
    counts = {name: f"{len(items)}/{LIMITS[name]}" if name in LIMITS else len(items) for name, items in groups.items()}
    chosen = {section: groups[section]} if section else groups
    return {"counts": counts, **{name: [_view(t) for t in items] for name, items in chosen.items()}}


def review() -> dict:
    tasks = list(_state().values())
    week_ago = (_today() - timedelta(days=7)).isoformat()
    closed = [t for t in tasks if t["status"] in ("done", "dropped") and t["updated_at"][:10] >= week_ago]
    return {
        "stale": [_view(t) for t in tasks if any(f.startswith("stale") for f in _flags(t))],
        "overdue": [_view(t) for t in tasks if "overdue" in _flags(t)],
        "proposals_to_decide": [_view(t) for t in sorted((t for t in tasks if t["status"] == "proposed"), key=_order)],
        "waiting_more_than_14_days": [_view(t) for t in tasks if t["status"] == "waiting" and _age_days(t["updated_at"]) >= STALE_DAYS],
        "closed_last_7_days": {"done": sum(1 for t in closed if t["status"] == "done"),
                               "dropped": sum(1 for t in closed if t["status"] == "dropped"),
                               "expired_proposals": sum(1 for t in closed if (t.get("reason") or "").startswith("expired"))},
        "how": "go through each list with the owner: stale and overdue get 'keep with a new date, or drop'; proposals get 'accept or drop'. The goal is a shorter list.",
    }


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

def register(server) -> None:
    def answer(call, **kwargs) -> str:
        return json.dumps(call(**kwargs), ensure_ascii=False, indent=1)

    create_args = """
        Args:
            title: one line, what it is.
            outcome: what done means, concretely.
            why: why it matters: what happens, or who is let down, if it is not done.
            kind: commitment (someone is waiting), deadline (an external date) or decision (only the owner can make it).
            due: YYYY-MM-DD. Required for a deadline.
            waiting: who is waiting for it. Required for a commitment.
            source: where it came from (a meeting, a message, a link).
        """

    @policy.tool(server, effect="read", description=(
        "The task board of this workspace: a deliberately short list. 'attention' is what is overdue, due within 48 "
        "hours or needs the owner's decision; then focus, active, waiting and proposed, with how full each list is. "
        "Start with attention. Give 'section' for one list only."))
    def tasks_board(section: str = "") -> str:
        return answer(board, section=section)

    @policy.tool(server, effect="read", description=(
        "Material for a task review with the owner: stale tasks, overdue ones, proposals to decide and what waits on "
        "others for too long. The purpose of a review is to shorten the list."))
    def tasks_review() -> str:
        return answer(review)

    @policy.tool(server, effect="write", description=(
        "Proposes a task you found on your own (in a meeting, a message, a document). It does NOT enter the owner's "
        "list: it waits for their decision and disappears in seven days if nobody accepts it. Propose only real "
        "obligations; an idea, a reading or a nice-to-have goes to capture_create. Few and good: there is room for eight."))
    def task_propose_tool(title: str, outcome: str, why: str, kind: str, due: str = "", waiting: str = "", source: str = "", ctx: Context | None = None) -> str:
        return answer(propose, title=title, outcome=outcome, why=why, kind=kind, due=due, waiting=waiting, source=source, client=policy.client_name(ctx))

    @policy.tool(server, effect="write", description=(
        "Adds a task straight to the owner's list. Use it ONLY when the owner asked for this task in this conversation; "
        "anything you inferred yourself goes through task_propose. When the list is full the engine refuses and names "
        "what could leave: ask the owner which, do not choose for them."))
    def task_add_tool(title: str, outcome: str, why: str, kind: str, due: str = "", waiting: str = "", source: str = "", ctx: Context | None = None) -> str:
        return answer(add, title=title, outcome=outcome, why=why, kind=kind, due=due, waiting=waiting, source=source, client=policy.client_name(ctx))

    task_propose_tool.__doc__ = task_add_tool.__doc__ = create_args

    @policy.tool(server, effect="write", description=(
        "Records the owner's decision about a proposal: accept (it becomes an active task) or drop. Call it only with "
        "a decision the owner made."))
    def task_decide_tool(task_id: str, decision: str, reason: str = "", ctx: Context | None = None) -> str:
        return answer(decide, task_id=task_id, decision=decision, reason=reason, client=policy.client_name(ctx))

    @policy.tool(server, effect="write", description=(
        "Changes a task: status (focus, active, waiting, done, dropped), due (YYYY-MM-DD, or 'none' to clear), who it "
        "waits on, or a note about progress. Dropping needs a reason; waiting needs who. Focus holds three."))
    def task_update_tool(task_id: str, status: str = "", due: str = "", waiting: str = "", note: str = "", reason: str = "", ctx: Context | None = None) -> str:
        return answer(update, task_id=task_id, status=status, due=due, waiting=waiting, note=note, reason=reason, client=policy.client_name(ctx))
