#!/usr/bin/env python3
"""Smoke test for the MCP server: authentication, tools and access limits.

    python server/smoke_test.py http://127.0.0.1:8811 ../runtime/personal.env
    python server/smoke_test.py http://127.0.0.1:8811 --no-auth     # server with PERSONAL_OS_AUTH=off

Reads the token from the file and never prints it. It writes nothing to the
vault: the writing tools are called only with input the policy must refuse.
Exits 1 if any check fails.
"""
from __future__ import annotations

import asyncio
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

BASE = sys.argv[1].rstrip("/")
NO_AUTH = sys.argv[2] == "--no-auth"
TOKEN = "" if NO_AUTH else next(l.split("=", 1)[1].strip() for l in open(sys.argv[2]) if l.startswith("PERSONAL_OS_TOKEN="))
PASSED = FAILED = 0
EXPECTED_TOOLS = (
    "workspace_info", "instructions_list", "instruction_read",
    "index_status", "knowledge_search", "note_read", "memory_context", "capture_create",
    "meetings_by_day", "runs_missing", "memory_sections", "memory_section",
    "decisions_list", "tasks_board", "note_links", "ingestion_status",
    "document_ingest", "ingestion_pending", "meeting_ingest", "meetings_awaiting_confirmation",
    "meeting_capture_begin", "meeting_capture_candidates", "meeting_capture_finish",
    "daily_log_append", "note_create", "note_edit", "inbox_list", "inbox_mark_triaged", "run_record", "index_refresh",
    "release_capture_plan", "release_channels_register", "release_messages_ingest", "finance_pending", "finance_collect",
    "tasks_review", "task_propose", "task_add", "task_decide", "task_update", "ledger_snapshot_load", "ledger_queue", "ledger_outbox",
    "ledger_outbox_discard", "finance_summary", "notify_preview", "notify_owner",
    "graph_status", "graph_orphans", "graph_vocabulary", "graph_suggest", "graph_derive", "graph_link_paths",
    "report_generate", "triage_state", "triage_filter", "triage_mark", "notify_link_begin", "notify_link_confirm",
)


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASSED, FAILED
    PASSED += ok
    FAILED += not ok
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not ok else ""))


def status(path: str, token: str | None = None, method: str = "POST") -> int:
    request = urllib.request.Request(BASE + path, method=method, data=b"{}" if method == "POST" else None)
    if token is not None:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        return urllib.request.urlopen(request, timeout=10).status
    except urllib.error.HTTPError as error:
        return error.code


def upload(name: str, data: bytes) -> tuple[int, dict]:
    request = urllib.request.Request(BASE + "/upload?name=" + urllib.parse.quote(name), method="POST", data=data)
    if not NO_AUTH:
        request.add_header("Authorization", f"Bearer {TOKEN}")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def text(result) -> str:
    return "".join(getattr(c, "text", "") for c in result.content)


async def session() -> None:
    headers = None if NO_AUTH else {"Authorization": f"Bearer {TOKEN}"}
    async with create_mcp_http_client(headers=headers) as http:
        async with streamable_http_client(BASE + "/mcp", http_client=http) as streams:
            async with ClientSession(streams[0], streams[1]) as s:
                await s.initialize()
                names = sorted(t.name for t in (await s.list_tools()).tools)
                print("  tools:", ", ".join(names))
                check("exactly the expected tools are published", names == sorted(EXPECTED_TOOLS), str(set(names) ^ set(EXPECTED_TOOLS)))

                async def call(tool: str, **args) -> str:
                    return text(await s.call_tool(tool, args))

                info = json.loads(await call("workspace_info"))
                print("  workspace:", info)
                work = info.get("workspace") == "work"
                check("workspace_info returns personal or work", info.get("workspace") in ("personal", "work"))
                check("index exists", info.get("index_exists") is True)

                listed = json.loads(await call("instructions_list"))
                short = [i["name"] for i in listed if len(i["when_to_use"]) < 20]
                check("every instruction says when to use it", not short, str(short))
                seen = {i["name"] for i in listed}
                print("  instructions:", ", ".join(sorted(seen)))
                own, other = ("meeting-notes", "content-creation") if work else ("content-creation", "meeting-notes")
                check("shared instructions visible (humanizer, task-management, daily-briefing)", {"humanizer", "task-management", "daily-briefing"} <= seen)
                check("retired instructions are not served", not ({"create-second-brain-prd", "vault-structure"} & seen))
                check("descriptions are not cut at 300 characters", any(len(i["when_to_use"]) > 300 for i in listed))
                check(f"own instruction visible ({own})", own in seen)
                check(f"other workspace's instruction hidden ({other})", other not in seen)
                check("instruction_read returns the procedure", len(await call("instruction_read", name=own)) > 500)
                check("instruction_read refuses the other workspace's", "does not exist in this workspace" in await call("instruction_read", name=other))
                check("instruction_read refuses leaving the folder", "outside the procedure" in await call("instruction_read", name=own, file=f"../{other}/SKILL.md"))

                check("index_status answers", len(await call("index_status")) > 20)
                found = await call("knowledge_search", query="memória", limit=3)
                check("knowledge_search returns results", "memory/" in found, found[:160])
                outside = await s.call_tool("note_read", {"path": "memory/../_raw/manifest.ndjson"})
                check("note_read refuses traversal into _raw", outside.is_error or "ingestao" not in text(outside), text(outside)[:120])
                raw = await s.call_tool("note_read", {"path": "_raw/manifest.ndjson"})
                check("note_read refuses _raw directly", raw.is_error or "ingestao" not in text(raw), text(raw)[:120])
                inside = await s.call_tool("note_read", {"path": "memory/SOUL.md"})
                check("note_read opens an allowed note", not inside.is_error and len(text(inside)) > 200)

                sections = json.loads(await call("memory_sections"))
                check("memory_sections lists sections", len(sections) >= 3)
                check("memory_section returns a section", (await call("memory_section", title=sections[0]["section"][:12])).startswith("## "))
                board = json.loads(await call("tasks_board"))
                check("tasks_board shows how full each list is", board["counts"]["focus"].endswith("/3") and board["counts"]["active"].endswith("/12"), str(board["counts"]))
                check("tasks_board refuses an invalid section", "invalid section" in await call("tasks_board", section="../x"))
                check("tasks_review answers", '"stale"' in await call("tasks_review"))
                idea = dict(title="Smoke test task", outcome="must not be stored at all", why="must not be stored at all")
                check("task_propose refuses what is not an obligation", "is not a kind of task" in await call("task_propose", kind="idea", **idea))
                check("task_add refuses a deadline without a date", "a deadline needs 'due'" in await call("task_add", kind="deadline", **idea))
                check("task_add refuses a task without an outcome", "'outcome' is required" in await call("task_add", kind="decision", **{**idea, "outcome": "x"}))
                check("task_update refuses an unknown task", "unknown task" in await call("task_update", task_id="t999999", status="done"))
                missing = json.loads(await call("runs_missing", days=2))
                check("runs_missing returns translated JSON", "missing" in missing and missing.get("profile") in ("personal", "work"), str(missing)[:120])
                inventory = await call("ingestion_status")
                check("ingestion_status answers", len(inventory) > 20 and "could not" not in inventory, inventory[:120])
                check("note_links refuses an invalid name", "invalid" in await call("note_links", note="../../etc/passwd"))
                pending = json.loads(await call("ingestion_pending", limit=2))
                check("ingestion_pending lists without content", pending["showing"] <= 2 and pending["pending"] >= pending["showing"], str(pending)[:120])

                # Policy: every call below must be refused before anything is written.
                key = "-----BEGIN OPENSSH " + "PRIVATE KEY-----"
                secret_note = await call("capture_create", title="Smoke test", content=f"must not be stored\n{key}\n")
                check("capture_create refuses a note carrying a credential", secret_note.startswith("refused") and "private key block" in secret_note, secret_note[:120])
                check("capture_create refuses an oversized note", (await call("capture_create", title="Smoke test", content="x" * (257 * 1024))).startswith("refused"))
                doc = dict(filename="smoke.txt", source="smoke test", text="must not be stored\n")
                check("document_ingest refuses an unknown kind", "unknown kind" in await call("document_ingest", kind="invoice", **doc))
                check("document_ingest refuses content that does not match its hash", "does not match the declared sha256" in await call("document_ingest", kind="document", sha256="0" * 64, **doc))
                check("document_ingest refuses a path as filename", "invalid filename" in await call("document_ingest", kind="document", **{**doc, "filename": "../memory/SOUL.md"}))
                check("document_ingest refuses a document carrying a credential", "credential" in await call("document_ingest", kind="document", **{**doc, "text": key}))
                other_side = dict(kind="account-statement", period="2026-11") if work else dict(kind="meeting-transcript", date="2026-12-11")
                wrong = await call("document_ingest", **other_side, **doc)
                check("document_ingest refuses a kind of the other workspace", wrong.startswith("refused") and "workspace" in wrong, wrong[:120])

                inbox = json.loads(await call("inbox_list", limit=3))
                check("inbox_list lists captures without content", "waiting" in inbox and all("content" not in c for c in inbox["captures"]), str(inbox)[:120])
                check("note_create refuses the identity document", (await call("note_create", path="memory/SOUL.md", content="x")).startswith("refused"))
                other_memory = "memory/pessoal/x.md" if work else "memory/trabalho/x.md"
                check("note_create refuses the other workspace's memory", (await call("note_create", path=other_memory, content="x")).startswith("refused"))
                check("note_edit refuses the identity document", (await call("note_edit", path="memory/SOUL.md", new_text="x")).startswith("refused"))
                check("note_edit reaches the root memory but needs an exact passage", "was not found" in await call("note_edit", path="memory/MEMORY.md", new_text="x", old_text="smoke-test-passage-that-does-not-exist"))
                graph = json.loads(await call("graph_status"))
                check("graph_status measures the graph", graph.get("nos", 0) > 10 and "orfaos" in graph, str(graph)[:120])
                check("graph_suggest refuses an invalid name", "invalid note name" in await call("graph_suggest", note="../../etc/passwd"))
                triage = json.loads(await call("triage_filter", source="smoke_test", ids=["a", "b", "a"]))
                check("triage_filter answers what is new", triage["new"] == ["a", "b"], str(triage)[:120])
                check("triage_mark refuses the meeting checkpoints", "meeting capture" in await call("triage_mark", source="reunioes_gemini", ids=["x"]))
                check("report_generate refuses an unknown report or the wrong workspace", (await call("report_generate", kind="taxes")).startswith("refused"))
                check("notify_link_confirm refuses with no pairing in progress", "no pairing in progress" in await call("notify_link_confirm"))
                check("note_edit refuses a passage that is not in the note", "was not found" in await call("note_edit", path=sections[0]["file"] if "/" in sections[0]["file"][7:] else sections[-1]["file"], new_text="x", old_text="smoke-test-passage-that-does-not-exist"))
                check("daily_log_append refuses an old date", "last seven days" in await call("daily_log_append", heading="Smoke test", content="x", date="2020-01-01"))
                check("run_record refuses an invalid result", "invalid result" in await call("run_record", task="smoke", result="done"))
                check("inbox_mark_triaged refuses a path outside the inbox", (await call("inbox_mark_triaged", path="memory/SOUL.md", destination="x")).startswith("refused"))

                code, meta = upload("smoke test.txt", b"must not be stored\n")
                check("POST /upload stores a file outside the vault and answers its id", code == 200 and len(meta.get("upload_id", "")) == 32 and meta.get("bytes") == 19, str(meta)[:120])
                check("POST /upload refuses a path as name", upload("../x.txt", b"x")[0] == 400)
                check("document_ingest refuses an upload with a bad envelope", "unknown kind" in await call("document_ingest", kind="invoice", source="smoke", upload_id=meta.get("upload_id", "")))
                check("document_ingest refuses an unknown upload id", "unknown upload id" in await call("document_ingest", kind="document", source="smoke", upload_id="f" * 32))
                if work:
                    check("release_capture_plan lists channels", '"channels"' in await call("release_capture_plan"))
                    check("release_messages_ingest refuses an unknown channel", "not in the release catalogue" in await call("release_messages_ingest", channel_id="C0SMOKETEST", content="must not be stored"))
                    check("release_channels_register refuses text that is not a channel search", "no channel line" in await call("release_channels_register", content="must not be stored"))
                    check("finance_collect does not exist in work", "personal workspace" in await call("finance_collect", source="nubank", attachments=[{}]))
                else:
                    check("finance_collect refuses an unknown upload", "unknown upload id" in await call("finance_collect", source="nubank", attachments=[{"upload_id": "f" * 32, "message_id": "abc123"}]))
                    check("finance_pending refuses an unknown source", "unknown source" in await call("finance_pending", source="itau", messages=[{"id": "abc123"}]))
                    check("release_capture_plan does not exist in personal", "work workspace" in await call("release_capture_plan"))

                check("notify_preview formats without sending", "<b>" in await call("notify_preview", text="## Smoke\n- test"))
                check("notify_owner refuses an empty message or is not configured", (await call("notify_owner", text=" ")).startswith("refused"))
                if work:
                    check("ledger_outbox does not exist in work", "personal workspace" in await call("ledger_outbox"))
                else:
                    check("ledger_outbox answers the queue", '"writes"' in await call("ledger_outbox"))
                    check("ledger_queue refuses an unknown source", "unknown source" in await call("ledger_queue", source="itau"))

                meeting = dict(source="notion", source_id="a" * 32, title="Smoke test", created_at="2026-12-11T10:00:00Z",
                               content="must not be stored " * 20)
                waiting = await call("meetings_awaiting_confirmation")
                if work:
                    check("meeting_ingest refuses content that is not the fetch of the page", "names another page" in await call("meeting_ingest", **meeting))
                    cut = f'<page url="https://www.notion.so/{"a" * 32}">' + "must not be stored " * 20
                    check("meeting_ingest refuses a fetch that was cut", "the fetch was cut" in await call("meeting_ingest", **{**meeting, "content": cut}))
                    check("meeting_ingest refuses an unknown source", "unknown source" in await call("meeting_ingest", **{**meeting, "source": "zoom"}))
                    check("meeting-capture procedure is served", "meeting_capture_begin" in await call("instruction_read", name="meeting-capture"))
                    check("meeting_capture_begin refuses an unknown source", "unknown source" in await call("meeting_capture_begin", source="zoom"))
                    check("meeting_capture_finish refuses an unknown source", "unknown source" in await call("meeting_capture_finish", source="zoom"))
                    check("meetings_awaiting_confirmation lists without content", '"awaiting_confirmation"' in waiting and "content" not in json.loads(waiting), waiting[:120])
                else:
                    check("meeting_ingest does not exist in personal", "belong to the work workspace" in await call("meeting_ingest", **meeting))
                    check("meeting_capture_begin does not exist in personal", "belong to the work workspace" in await call("meeting_capture_begin", source="gemini"))
                    check("meeting-capture procedure is hidden in personal", "meeting-capture" not in seen)
                    check("meetings_awaiting_confirmation does not exist in personal", "only in the work workspace" in waiting, waiting[:120])

                meetings = await call("meetings_by_day", date="2026-12-11")
                decisions = await call("decisions_list", limit=3)
                if work:
                    check("meetings_by_day returns translated meetings", '"meetings"' in meetings and '"presence"' in meetings, meetings[:120])
                    check("decisions_list returns decisions", "decision(s)" in decisions, decisions[:120])
                    check("meetings_by_day refuses an invalid date", "invalid date" in await call("meetings_by_day", date="11/12/2026; ls"))
                else:
                    check("meetings_by_day does not exist in personal", "only in the work workspace" in meetings, meetings[:120])
                    check("decisions_list answers without inventing", "decision" in decisions.lower(), decisions[:120])


def main() -> int:
    print(f"server: {BASE}")
    check("healthz answers 200 without a token", status("/healthz", method="GET") == 200)
    if NO_AUTH:
        print("  (server without authentication: the 401 checks do not apply)")
    else:
        check("/mcp without a token is 401", status("/mcp") == 401)
        check("/mcp with a wrong token is 401", status("/mcp", "wrong" * 8) == 401)
    asyncio.run(session())
    print(f"passed: {PASSED}  failed: {FAILED}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
