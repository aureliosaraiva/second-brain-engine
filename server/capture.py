"""Capture cursor for meetings: what to fetch, and when the checkpoint advances.

The engine has no connector and no scheduler: an agent starts a capture, lists
what the source has since the checkpoint, delivers each missing meeting through
meeting_ingest, and asks the engine to close the capture. The engine owns the
cursor, so the checkpoint cannot advance past a meeting that was listed and not
stored:

    meeting_capture_begin       -> since when to search
    meeting_capture_candidates  -> which of the listed meetings are missing
    meeting_ingest (twice each) -> store them
    meeting_capture_finish      -> indexes, checkpoint, commit

The checkpoint is last_checked.reunioes_<source> in state/trabalho/ciclo.json,
the same value the legacy flow kept and meetings_by_day reports as coverage. An
open capture lives in <data dir>/meetings/, outside the vault.
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mcp.server.mcpserver import Context

import ingestion
import meetings
import policy
import versioning
from sb_paths import data_dir, vault_root

STATE = "state/trabalho/ciclo.json"
INDEXES = {"gemini": "memory/trabalho/reunioes/indice-gemini.md", "notion": "memory/trabalho/reunioes/indice.md"}
SCRIPTS = {"gemini": "gemini_notas.py", "notion": "notion_reunioes.py"}
MARGIN = timedelta(hours=1)       # sources take a while to show a new document
FIRST_WINDOW = timedelta(days=7)  # no checkpoint yet
MAX_CANDIDATES = 500
BATCH = 40  # meetings stored per capture; a larger backlog is drained over several


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(value: str) -> datetime:
    moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _work_only(source: str) -> None:
    if policy.workspace_name() != "work":
        raise policy.PolicyError("meetings belong to the work workspace; this server serves the personal one.")
    if source not in meetings.SOURCES:
        raise policy.PolicyError(f"unknown source '{source}'. Use one of: {', '.join(meetings.SOURCES)}.")


def _capture_file(source: str) -> Path:
    return data_dir() / "meetings" / f"capture-{source}.json"


def _load(source: str) -> dict:
    path = _capture_file(source)
    if not path.is_file():
        raise policy.PolicyError(f"there is no open capture for {source}. Start one with meeting_capture_begin.")
    return json.loads(path.read_text(encoding="utf-8"))


def _save(source: str, capture: dict) -> None:
    path = _capture_file(source)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(capture, ensure_ascii=False, indent=1), encoding="utf-8")


def checkpoint(source: str) -> str | None:
    path = vault_root() / STATE
    if not path.is_file():
        return None
    return (json.loads(path.read_text(encoding="utf-8")).get("last_checked") or {}).get(f"reunioes_{source}")


def _stored_ids(source: str) -> set[str]:
    found = set()
    for doc in ingestion._documents():
        if source == "notion" and doc.get("fonte") == "notion" and doc.get("page_id"):
            found.add(doc["page_id"])
        elif source == "gemini" and (doc.get("extra") or {}).get("drive_id"):
            found.add(doc["extra"]["drive_id"])
    return found


def _awaiting_ids(source: str) -> set[str]:
    return {m["source_id"] for m in meetings.awaiting()["meetings"] if m.get("source") == source}


def begin(source: str) -> dict:
    _work_only(source)
    started = _now()
    current = checkpoint(source)
    try:
        since = (_parse(current) if current else started - FIRST_WINDOW) - (MARGIN if current else timedelta(0))
    except ValueError:
        raise RuntimeError(f"the checkpoint of {source} in {STATE} is not a timestamp: {current!r}")
    capture = {"source": source, "started_at": _iso(started), "checkpoint": current, "search_since": _iso(since), "candidates": None}
    _save(source, capture)
    return {**{k: capture[k] for k in ("source", "started_at", "checkpoint", "search_since")},
            "next": "list every meeting the source created after search_since and give the whole list to meeting_capture_candidates, even when it is empty."}


def _status(capture: dict) -> dict:
    source = capture["source"]
    stored, waiting = _stored_ids(source), _awaiting_ids(source)
    listed = capture["candidates"] or []
    missing = [c for c in listed if c["source_id"] not in stored]
    # The batch is fixed when the list is given: storing it must not pull the next ones in.
    batch = [c for c in missing if c["source_id"] in capture.get("batch", [])]
    deferred = [c for c in missing if c["source_id"] not in capture.get("batch", [])]
    return {
        "source": source, "listed": len(listed), "stored": len(listed) - len(missing),
        "to_ingest": [{**c, "state": "awaiting_confirmation" if c["source_id"] in waiting else "missing"} for c in batch],
        "deferred_to_next_capture": len(deferred),
        "_deferred": deferred,
    }


def candidates(source: str, listed: list[dict]) -> dict:
    _work_only(source)
    capture = _load(source)
    if not isinstance(listed, list) or len(listed) > MAX_CANDIDATES:
        raise policy.PolicyError(f"give the list of meetings the source returned ({MAX_CANDIDATES} at most).")
    clean: dict[str, dict] = {}
    for position, entry in enumerate(listed, 1):
        if not isinstance(entry, dict):
            raise policy.PolicyError(f"item {position}: each meeting is an object with source_id, title and created_at.")
        raw_id, title, created = (str(entry.get(k) or "").strip() for k in ("source_id", "title", "created_at"))
        source_id = meetings._notion_id(raw_id) if source == "notion" else (raw_id if meetings.GEMINI_ID.match(raw_id) else "")
        if not source_id:
            raise policy.PolicyError(f"item {position}: invalid source_id.")
        if not title or len(title) > 300:
            raise policy.PolicyError(f"item {position}: 'title' is required (300 characters at most).")
        if not meetings.ISO_TIME.match(created):
            raise policy.PolicyError(f"item {position}: 'created_at' must be an ISO 8601 timestamp.")
        clean[source_id] = {"source_id": source_id, "title": " ".join(title.split()), "created_at": created}
    capture["candidates"] = sorted(clean.values(), key=lambda c: _parse(c["created_at"]))  # oldest first
    stored = _stored_ids(source)
    capture["batch"] = [c["source_id"] for c in capture["candidates"] if c["source_id"] not in stored][:BATCH]
    _save(source, capture)
    status = _status(capture)
    status.pop("_deferred")
    return {**status, "next": "deliver each meeting in to_ingest through meeting_ingest (twice, until 'stored'), oldest first, then call meeting_capture_finish."}


def finish(source: str, unreadable: list[str] | None = None, client: str = "unknown") -> dict:
    _work_only(source)
    capture = _load(source)
    if capture["candidates"] is None:
        raise policy.PolicyError("this capture has no list yet: give meeting_capture_candidates what the source returned, even when it is empty.")
    given_up = {meetings._notion_id(i) if source == "notion" else i for i in (unreadable or [])}
    with ingestion._LOCK:
        status = _status(capture)
        pending = [c for c in status["to_ingest"] if c["source_id"] not in given_up]
        if pending:
            raise policy.PolicyError(
                f"{len(pending)} listed meeting(s) are not stored yet, so the checkpoint stays where it is: "
                + ", ".join(c["source_id"] for c in pending[:10])
                + ". Deliver them through meeting_ingest, or name in 'unreadable' the ones the source cannot return."
            )
        unknown = given_up - {c["source_id"] for c in status["to_ingest"]}
        if unknown:
            raise policy.PolicyError("'unreadable' names meetings that are not waiting in this capture: " + ", ".join(sorted(unknown)[:10]))
        # With a backlog, the checkpoint stops at the oldest meeting left behind.
        deferred = status["_deferred"]
        new_checkpoint = _iso(min(_parse(c["created_at"]) for c in deferred)) if deferred else capture["started_at"]

        root = vault_root()
        paths = [STATE]
        index_note = "not regenerated: nothing new"
        if status["stored"] or status["listed"]:
            code, output = meetings._run(SCRIPTS[source], "indice")
            if code == 0:
                policy.check_write("meeting_capture_finish", INDEXES[source])
                paths.append(INDEXES[source])
                index_note = "regenerated"
            else:
                index_note = f"not regenerated: {output[-160:]}"
        state_path = policy.check_write("meeting_capture_finish", STATE)
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {"schema_version": 1, "profile": "trabalho"}
        state.setdefault("last_checked", {})[f"reunioes_{source}"] = new_checkpoint
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")  # the file's own format

        result = {"source": source, "checkpoint": new_checkpoint, "previous_checkpoint": capture["checkpoint"],
                  "listed": status["listed"], "stored": status["stored"], "unreadable": sorted(given_up),
                  "deferred_to_next_capture": len(deferred), "index": index_note}
        if versioning.is_versionable(root):
            result["commit"] = versioning.commit_from_agent(
                root, paths, f"chore(state): advance {source} meeting capture to {new_checkpoint}",
                tool="meeting_capture_finish", client=client, workspace=policy.workspace_name())
            result["push"] = versioning.push(root)
        log = data_dir() / "meetings" / "captures.ndjson"
        with log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({**result, "started_at": capture["started_at"], "finished_at": _iso(_now())}, ensure_ascii=False) + "\n")
        _capture_file(source).unlink(missing_ok=True)
        if deferred:
            result["next"] = "there is a backlog: start another capture to drain it."
        return result


def register(server) -> None:
    def answer(call, **kwargs) -> str:
        try:
            return json.dumps(call(**kwargs), ensure_ascii=False, indent=1)
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
            return f"failed: {error}"

    @policy.tool(
        server, effect="write",
        description=(
            "Starts a capture of new meetings from one source (gemini or notion) "
            "and says since when to search it. Read the 'meeting-capture' "
            "procedure first. Starting again replaces an unfinished capture of the "
            "same source. Work workspace only."
        ),
    )
    def meeting_capture_begin(source: str) -> str:
        return answer(begin, source=source)

    @policy.tool(
        server, effect="write",
        description=(
            "Gives the engine the complete list of meetings the source returned "
            "for the open capture: one object per meeting with source_id, title "
            "and created_at, exactly as the source reports them. Answers which "
            "ones are missing and must be delivered through meeting_ingest. Call "
            "it again at any time to see what is still missing."
        ),
    )
    def meeting_capture_candidates(source: str, meetings_listed: list[dict]) -> str:
        """
        Args:
            source: gemini or notion.
            meetings_listed: [{"source_id": ..., "title": ..., "created_at": ...}], empty when the source has nothing new.
        """
        return answer(candidates, source=source, listed=meetings_listed)

    @policy.tool(
        server, effect="write",
        description=(
            "Closes the open capture: regenerates the meeting index, advances the "
            "checkpoint and commits. Refused while a listed meeting is not stored, "
            "so the checkpoint never skips one. 'unreadable' names meetings the "
            "source listed but cannot return (say which and why in your report)."
        ),
    )
    def meeting_capture_finish(source: str, unreadable: list[str] | None = None, ctx: Context | None = None) -> str:
        return answer(finish, source=source, unreadable=unreadable, client=policy.client_name(ctx))
