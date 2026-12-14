"""Meeting ingestion: notes and transcripts from the recording sources.

Two sources, both reachable only through the agent's connectors: "gemini"
(the Google Drive document "Notes by Gemini") and "notion" (the AI meeting
notes page, fetched with its transcript). The agent reads the source and hands
the raw return to the engine, which stores it, registers it in the manifest,
parses it into _normalized/ and commits.

Fidelity. The content arrives as a tool argument, which means the model emitted
it; it can be cut or silently reworded on the way, and neither source offers a
hash to check against. So a meeting is stored only after two deliveries with
identical content:

1. the first delivery is validated and kept outside the vault, awaiting
   confirmation;
2. the agent reads the source again, in a separate call, and delivers again.
   Identical content is stored. Different content replaces the waiting copy and
   the answer says where the two diverge; the agent reads once more.

Two independent emissions that match byte for byte are strong evidence that
nothing was retyped. It is not proof: the same error made twice would pass.

The deterministic work (paths, manifest, parsing) is done by the legacy CLIs
gemini_notas.py and notion_reunioes.py, which have their own test suite.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from mcp.server.mcpserver import Context

import ingestion
import policy
import versioning
from sb_paths import data_dir, vault_root

SCRIPTS = ingestion.SCRIPTS
MAX_BYTES = 2 * 1024 * 1024
SOURCES = ("gemini", "notion")
GEMINI_ID = re.compile(r"^[A-Za-z0-9_-]{20,80}$")
NOTION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])")
NOTION_PAGE_URL = re.compile(r'<page url="([^"]+)"')
# The return is whole when it ends in </page>, optionally followed by the closed
# database schema block. Same rule as the legacy parser.
NOTION_END = re.compile(
    r"</page>\s*(?:<parent-data-source-schema\b[^>]*>.*?</parent-data-source-schema>\s*)?\Z", re.DOTALL)
ISO_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$")
GEMINI_MIME = "application/vnd.google-apps.document"


def _notion_id(value: str) -> str:
    found = NOTION_ID.search((value or "").lower())
    return found.group(0).replace("-", "") if found else ""


def _run(script: str, *args: str, timeout: int = 300) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / script), *args],
        cwd=vault_root(), capture_output=True, text=True, timeout=timeout,
    )
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def _waiting_dir() -> Path:
    return data_dir() / "meetings" / "awaiting"


def _waiting_file(source: str, source_id: str) -> Path:
    return _waiting_dir() / f"{source}-{hashlib.sha256(source_id.encode()).hexdigest()[:24]}.json"


def _stored(source: str, source_id: str) -> dict | None:
    for doc in ingestion._documents():
        if source == "notion" and doc.get("fonte") == "notion" and doc.get("page_id") == source_id:
            return doc
        if source == "gemini" and (doc.get("extra") or {}).get("drive_id") == source_id:
            return doc
    return None


def _receipt(doc: dict, source: str, source_id: str, **extra) -> dict:
    return {
        "state": "stored", "id": doc.get("id"), "source": source, "source_id": source_id,
        "date": doc.get("data"), "path": doc.get("arquivo"), "sha256": doc.get("sha256"),
        "bytes": doc.get("bytes"), **extra,
    }


def _divergence(old: str, new: str) -> dict:
    offset = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
    return {"first_difference_at_character": offset, "line": new.count("\n", 0, offset) + 1,
            "previous_length": len(old), "this_length": len(new)}


def _validate(source: str, source_id: str, title: str, content: str, created_at: str, edited_at: str) -> str:
    """Refuse a bad envelope. Returns the normalized source id."""
    if policy.workspace_name() != "work":
        raise policy.PolicyError("meetings belong to the work workspace; this server serves the personal one.")
    if source not in SOURCES:
        raise policy.PolicyError(f"unknown source '{source}'. Use one of: {', '.join(SOURCES)}.")
    title = " ".join((title or "").split())
    if not title or len(title) > 300:
        raise policy.PolicyError("'title' is required: the document or page title exactly as the source shows it (300 characters at most).")
    for name, value, required in (("created_at", created_at, True), ("edited_at", edited_at, False)):
        if (required or value) and not ISO_TIME.match(value or ""):
            raise policy.PolicyError(f"'{name}' must be an ISO 8601 date or timestamp, as the source reports it.")
    if not (content or "").strip():
        raise policy.PolicyError("empty content.")
    if len(content.encode("utf-8")) > MAX_BYTES:
        raise policy.PolicyError(f"the content is larger than {MAX_BYTES} bytes.")
    if source == "gemini":
        if not GEMINI_ID.match(source_id or ""):
            raise policy.PolicyError("invalid source_id: give the Google Drive file id of the notes document.")
        return source_id
    page_id = _notion_id(source_id)
    if not page_id:
        raise policy.PolicyError("invalid source_id: give the Notion page id or its URL.")
    inside = NOTION_PAGE_URL.search(content)
    if not inside or _notion_id(inside.group(1)) != page_id:
        raise policy.PolicyError(
            "the content is not the fetch of that page: its <page url=...> is missing or names another page. "
            "Deliver the raw return of the fetch, unchanged.")
    if len(content.strip()) < 200:
        raise policy.PolicyError("the content is too short to be a meeting note.")
    if not NOTION_END.search(content):
        raise policy.PolicyError("the content does not end in </page>: the fetch was cut. Fetch the page again.")
    return page_id


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", plain)).strip("-")


def _store_gemini(item: dict) -> None:
    staging = data_dir() / "tmp" / "gemini"
    staging.mkdir(parents=True, exist_ok=True)
    package = staging / f"{item['source_id']}.json"
    catalog = staging / "catalogo-2026.ndjson"
    try:
        package.write_text(json.dumps({"drive_id": item["source_id"], "fileContent": item["content"]}, ensure_ascii=False), encoding="utf-8")
        with catalog.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"id": item["source_id"], "title": item["title"], "createdTime": item["created_at"],
                                     "mimeType": GEMINI_MIME, "owner": item.get("owner") or None}, ensure_ascii=False) + "\n")
        code, output = _run("gemini_notas.py", "ingerir")
    finally:
        package.unlink(missing_ok=True)
        catalog.unlink(missing_ok=True)
    if code != 0:
        raise RuntimeError(f"the meeting module refused the document: {output[-300:]}")


def _store_notion(item: dict) -> None:
    staging = data_dir() / "tmp" / "notion-reunioes"
    staging.mkdir(parents=True, exist_ok=True)
    catalog = staging / "catalogo-notas.json"
    page = staging / f"{item['created_at'][:10]}_{_slug(item['title'])[:60]}_{item['source_id'][-8:]}.md"
    try:
        catalog.write_text(json.dumps([{
            "page_id": item["source_id"], "url": item.get("url") or f"https://www.notion.so/{item['source_id']}",
            "titulo": item["title"], "criado_em": item["created_at"], "editado_em": item.get("edited_at") or None,
        }], ensure_ascii=False), encoding="utf-8")
        code, output = _run("notion_reunioes.py", "catalogo")
        if code != 0:
            raise RuntimeError(f"the meeting catalogue could not be updated: {output[-300:]}")
        page.write_text(item["content"], encoding="utf-8")
        code, output = _run("notion_reunioes.py", "ingerir")
    finally:
        page.unlink(missing_ok=True)
        catalog.unlink(missing_ok=True)
        (staging / "catalogo-db.json").unlink(missing_ok=True)
    if code != 0:
        raise RuntimeError(f"the meeting module refused the document: {output[-300:]}")


def _store(item: dict, client: str) -> dict:
    """Second identical delivery: write to the vault, register, parse, commit."""
    source, source_id = item["source"], item["source_id"]
    (_store_gemini if source == "gemini" else _store_notion)(item)
    doc = _stored(source, source_id)
    if doc is None:
        raise RuntimeError("the meeting module ran but the document is not in the manifest.")
    policy.check_write("meeting_ingest", doc["arquivo"])
    if doc.get("sha256") != item["sha256"]:
        raise RuntimeError("the stored file does not have the hash of the confirmed content; it was left uncommitted for inspection.")
    root = vault_root()
    receipt = _receipt(doc, source, source_id, duplicate=False, confirmed_by="two identical deliveries")
    if not versioning.is_versionable(root):
        return {**receipt, "commit": "", "push": "vault has no Git: not committed"}
    paths = [doc["arquivo"], ingestion.MANIFEST, f"_normalized/reunioes/{source}"]
    short = versioning.commit_from_agent(
        root, paths, f"feat(raw): ingest meeting from {source} ({doc.get('data')})",
        tool="meeting_ingest", client=client, workspace=policy.workspace_name(),
    )
    return {**receipt, "commit": short, "push": versioning.push(root)}


def ingest_meeting(*, source: str, source_id: str, title: str, content: str, created_at: str,
                   edited_at: str = "", url: str = "", owner: str = "", client: str = "unknown") -> dict:
    source_id = _validate(source, source_id, title, content, created_at, edited_at)
    policy.refuse_secrets(content, "meeting content")
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    with ingestion._LOCK:
        already = _stored(source, source_id)
        if already is not None:
            _waiting_file(source, source_id).unlink(missing_ok=True)
            return _receipt(already, source, source_id, duplicate=True, commit="", push="nothing to push",
                            same_content=already.get("sha256") == digest)
        waiting = _waiting_file(source, source_id)
        previous = json.loads(waiting.read_text(encoding="utf-8")) if waiting.is_file() else None
        item = {"source": source, "source_id": source_id, "title": " ".join(title.split()), "content": content,
                "created_at": created_at, "edited_at": edited_at, "url": url[:500], "owner": owner[:120],
                "sha256": digest, "received_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        if previous is not None and previous.get("sha256") == digest:
            receipt = _store(item, client)
            waiting.unlink(missing_ok=True)
            return receipt
        waiting.parent.mkdir(parents=True, exist_ok=True)
        waiting.write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
        answer = {"source": source, "source_id": source_id, "sha256": digest, "bytes": len(content.encode("utf-8")),
                  "next": "read the source again in a new call and deliver the same content again; it is stored when two deliveries match."}
        if previous is None:
            return {"state": "awaiting_confirmation", **answer}
        return {"state": "diverged", **answer, "difference": _divergence(previous.get("content", ""), content),
                "note": "this delivery differs from the previous one, so one of them was altered on the way. This one replaced it."}


def awaiting() -> dict:
    items = []
    for path in sorted(_waiting_dir().glob("*.json")) if _waiting_dir().is_dir() else []:
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        items.append({k: item.get(k) for k in ("source", "source_id", "title", "created_at", "sha256", "received_at")})
    return {"awaiting_confirmation": len(items), "meetings": items}


def register(server) -> None:
    @policy.tool(
        server, effect="write",
        description=(
            "Stores one meeting from a recording source: 'gemini' (the Google Drive "
            "document 'Notes by Gemini', read in full) or 'notion' (the AI meeting "
            "notes page, fetched with its transcript). Deliver the raw return of "
            "your connector as 'content', unchanged: no summary, no cleanup, no "
            "translation. A meeting is stored only after TWO deliveries with "
            "identical content: the first answers 'awaiting_confirmation'; then "
            "read the source again in a new call and deliver again. 'diverged' "
            "means the two differed and you must read once more. 'stored' with "
            "duplicate=true means the engine already had it. Work workspace only."
        ),
    )
    def meeting_ingest(source: str, source_id: str, title: str, content: str, created_at: str,
                       edited_at: str = "", url: str = "", owner: str = "", ctx: Context | None = None) -> str:
        """
        Args:
            source: gemini or notion.
            source_id: the Drive file id (gemini) or the page id or URL (notion).
            title: the title exactly as the source shows it. For gemini it ends
                with the meeting date and time, which is where the date comes from.
            content: the raw return of the read or fetch, unchanged.
            created_at: creation time reported by the source, ISO 8601.
            edited_at: last edit time reported by the source, when available.
            url: link to the document or page, when available.
            owner: owner of the Drive document, when available (gemini).
        """
        try:
            answer = ingest_meeting(source=source, source_id=source_id, title=title, content=content,
                                    created_at=created_at, edited_at=edited_at, url=url, owner=owner,
                                    client=policy.client_name(ctx))
        except (RuntimeError, OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
            return f"failed: {error}"
        return json.dumps(answer, ensure_ascii=False, indent=1)

    @policy.tool(
        server, effect="read",
        description=(
            "Meetings delivered once and still waiting for the second, identical "
            "delivery before being stored: source, id, title and when each "
            "arrived. Does not return content. Work workspace only."
        ),
    )
    def meetings_awaiting_confirmation() -> str:
        if policy.workspace_name() != "work":
            return "this tool exists only in the work workspace; this server serves the personal one."
        return json.dumps(awaiting(), ensure_ascii=False, indent=1)
