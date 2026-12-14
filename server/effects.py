"""Effects outside the vault: who does what.

The engine holds no connector credential. For the ledger it owns the bookkeeping
and the agent performs the external write with its own connector:

- the ledger is a spreadsheet. The legacy collectors queue the writes; the agent
  loads a snapshot (an xlsx export sent to /upload), asks for the queue, executes
  it with its spreadsheet connector, and loads a new snapshot so the engine
  checks every touched cell.

One effect is the engine's own: notify_owner, a message to the owner's own
Telegram chat. It is the only tool with effect "external", it has no recipient
parameter, and it is refused unless the bot token is in this server's
environment. Notifying the owner is not sending to a third party.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

from mcp.server.mcpserver import Context

import collectors
import ingestion
import policy
import uploads
import versioning
from sb_paths import data_dir, setting, vault_root

SCRIPTS = ingestion.SCRIPTS
LEDGER_SOURCES = {"mercadona": ("mercadona.py", "ledger"), "nubank": ("nubank.py", "ledger"),
                  "nubank-card": ("nubank.py", "cartao", "ledger"), "wise": ("wise.py", "ledger")}
SUMMARY_SOURCES = ("mercadona", "nubank")
OPERATIONS = {"update_values": "write values to a range", "append_values": "append rows after the last one",
              "batch_clear_values": "clear ranges", "update_spreadsheet": "add sheets"}
MAX_NOTIFICATION = 3500


def _legacy(*command: str, timeout: int = 600) -> tuple[int, str]:
    env = {**os.environ, "SECOND_BRAIN_PLANILHA_DIR": str(data_dir() / "planilha"), "SECOND_BRAIN_LEDGER_BACKEND": "mcp"}
    proc = subprocess.run([sys.executable, str(SCRIPTS / command[0]), *command[1:]], cwd=vault_root(),
                          capture_output=True, text=True, timeout=timeout, env=env)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def _personal() -> None:
    if policy.workspace_name() != "personal":
        raise policy.PolicyError("the ledger belongs to the personal workspace; this server serves the work one.")
    if not setting("LEDGER_ID"):
        raise policy.PolicyError("this workspace has no ledger configured.")


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------

def ledger_snapshot_load(upload_id: str, after_write: bool = False) -> dict:
    _personal()
    path, _meta = uploads.get(upload_id)
    code, output = _legacy("ledger.py", "snapshot", str(path), *(["--apos-escrita"] if after_write else []))
    uploads.remove(upload_id)
    answer = {"exit_code": code, "report": output[-3000:]}
    if after_write:
        answer["verified"] = code == 0
        answer["note"] = ("every queued write was checked cell by cell against the spreadsheet." if code == 0 else
                          "the spreadsheet does not match what was queued: stop writing and report the divergence.")
    return answer


def ledger_queue(source: str) -> dict:
    _personal()
    if source not in LEDGER_SOURCES:
        raise policy.PolicyError(f"unknown source '{source}'. Use one of: {', '.join(LEDGER_SOURCES)}.")
    code, output = _legacy(*LEDGER_SOURCES[source])
    return {"source": source, "exit_code": code, "report": output[-3000:], "next": "call ledger_outbox to get the writes to execute."}


def ledger_outbox() -> dict:
    _personal()
    code, output = _legacy("ledger.py", "--json", "outbox")
    if code != 0:
        raise RuntimeError(f"the write queue could not be read: {output[-300:]}")
    calls = json.loads(output.splitlines()[-1]) if output else []
    writes = [{"order": n, "operation": call["tool"].rsplit("__", 1)[-1], "args": call["args"]} for n, call in enumerate(calls, 1)]
    return {"spreadsheet_id": setting("LEDGER_ID"), "writes": writes, "operations": OPERATIONS,
            "next": ("execute each write IN ORDER with your spreadsheet connector, copying the arguments exactly; then export the "
                     "spreadsheet as xlsx, send it to POST /upload and call ledger_snapshot_load with after_write=true.") if writes else "the queue is empty."}


def ledger_outbox_discard() -> dict:
    _personal()
    code, output = _legacy("ledger.py", "outbox", "--descartar")
    return {"exit_code": code, "report": output[-400:]}


def finance_summary(source: str, client: str = "unknown") -> dict:
    if policy.workspace_name() != "personal":
        raise policy.PolicyError("finance belongs to the personal workspace; this server serves the work one.")
    if source not in SUMMARY_SOURCES:
        raise policy.PolicyError(f"unknown source '{source}'. Use one of: {', '.join(SUMMARY_SOURCES)}.")
    note = f"memory/pessoal/financas/{source}.md"
    policy.check_write("finance_summary", note)
    with ingestion._LOCK:
        code, output = _legacy(f"{source}.py", "resumo", "--saida", note)
        marked = (code, "")
        if code == 0:
            marked = _legacy(f"{source}.py", "destilado", "--nota", note)
        result = collectors._commit_changed("finance_summary", [note, ingestion.MANIFEST], f"docs(memory): update {source} aggregate", client)
    return {"source": source, "note": note, "exit_code": code, "report": output[-1500:], "distilled": marked[1][-300:], **result}


# ---------------------------------------------------------------------------
# Notification
# ---------------------------------------------------------------------------

def _message(text: str, title: str) -> tuple[Path, list[str]]:
    if not (text or "").strip():
        raise policy.PolicyError("empty message.")
    if len(text) > MAX_NOTIFICATION:
        raise policy.PolicyError(f"the message has {len(text)} characters; the limit is {MAX_NOTIFICATION}.")
    policy.refuse_secrets(f"{title}\n{text}", "message")
    folder = data_dir() / "tmp" / "notify"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex}.txt"
    path.write_text(text, encoding="utf-8")
    title = " ".join((title or "").split())[:120]
    return path, ["--arquivo", str(path)] + (["--titulo", title] if title else [])


def notify_preview(text: str, title: str = "") -> str:
    path, args = _message(text, title)
    try:
        _code, output = _legacy("telegram.py", "previa", *args, timeout=30)
    finally:
        path.unlink(missing_ok=True)
    return output


def notify_owner(text: str, title: str = "", silent: bool = True) -> str:
    if not (os.environ.get("TELEGRAM_BOT") or "").strip():
        return "refused: notifications are not configured: this server has no bot token in its environment."
    path, args = _message(text, title)
    try:
        code, output = _legacy("telegram.py", "enviar", *args, *(["--silencioso"] if silent else []), timeout=60)
    finally:
        path.unlink(missing_ok=True)
    if code == 0:
        return "sent to the owner's chat."
    if code == 3:
        return "refused: notifications are not configured: no chat is linked to the bot."
    # The legacy script strips the token from every error line before printing it.
    reason = " ".join((output.splitlines() or [""])[-1].split())[:200]
    return f"failed: the message was not sent ({reason or 'network or API error'})."


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

def register(server) -> None:
    def answer(call, **kwargs) -> str:
        try:
            return json.dumps(call(**kwargs), ensure_ascii=False, indent=1)
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
            return f"failed: {error}"

    @policy.tool(server, effect="write", description=(
        "Ledger (personal only): loads an xlsx export of the ledger spreadsheet, sent to POST /upload. Before queueing "
        "writes it is what the engine reads; with after_write=true it checks, cell by cell, that the queued writes are in "
        "the spreadsheet. Nothing is committed: the snapshot lives outside the vault."))
    def ledger_snapshot_load_tool(upload_id: str, after_write: bool = False) -> str:
        return answer(ledger_snapshot_load, upload_id=upload_id, after_write=after_write)

    @policy.tool(server, effect="write", description=(
        "Ledger (personal only): queues the spreadsheet writes for what a source brought in since the snapshot "
        "(mercadona, nubank, nubank-card, wise). Needs a fresh snapshot. It writes nothing outside: see ledger_outbox."))
    def ledger_queue_tool(source: str) -> str:
        return answer(ledger_queue, source=source)

    @policy.tool(server, effect="read", description=(
        "Ledger (personal only): the queued spreadsheet writes, in order, for YOU to execute with your spreadsheet "
        "connector. The engine never writes to the spreadsheet. After executing, load a new snapshot with after_write=true."))
    def ledger_outbox_tool() -> str:
        return answer(ledger_outbox)

    @policy.tool(server, effect="write", description="Ledger (personal only): discards the queued spreadsheet writes without executing them.")
    def ledger_outbox_discard_tool() -> str:
        return answer(ledger_outbox_discard)

    @policy.tool(server, effect="write", description=(
        "Finance (personal only): regenerates the aggregate note of a source (mercadona or nubank) in the workspace "
        "memory, with totals and categories only, never single transactions, and marks its documents as distilled."))
    def finance_summary_tool(source: str, ctx: Context | None = None) -> str:
        return answer(finance_summary, source=source, client=policy.client_name(ctx))

    @policy.tool(server, effect="read", description="Shows how a notification would look, without sending anything.")
    def notify_preview_tool(text: str, title: str = "") -> str:
        return notify_preview(text, title)

    @policy.tool(server, effect="external", description=(
        "Sends a short notice to the owner's own Telegram chat. There is no recipient: it only ever reaches the owner. "
        "Light Markdown. Aggregates only: never an account value, a card number, a single transaction or someone's "
        "private data. Use it when a recurring job brought something in or failed, not for every run."))
    def notify_owner_tool(text: str, title: str = "", silent: bool = True) -> str:
        return notify_owner(text, title, silent)
