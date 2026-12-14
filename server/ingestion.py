"""Ingestion: original documents entering the workspace through the engine.

The agent that holds the connector (mail, drive, a chat upload) collects the
document and hands the bytes to the engine; the engine never downloads anything
and never inherits the agent's credential. What the engine guarantees:

- integrity: the content is hashed on arrival and, when the agent declares the
  hash it read at the source, the two must match. Content that was cut or
  retyped on the way is refused instead of stored;
- deduplication by content hash: delivering the same document twice returns the
  first receipt and writes nothing;
- derived destination: the path comes from kind, source and period, never from
  the caller;
- an append-only manifest and one commit per document, made by the engine.

The deterministic work is done by the legacy CLI compat/.claude/scripts/ingest.py,
which has its own test suite. This module validates the envelope before it gets
there and translates the result.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import shutil
import subprocess
import sys
import threading
import unicodedata
import uuid
from pathlib import Path

from mcp.server.mcpserver import Context

import policy
import uploads
import versioning
from sb_paths import data_dir, profile, vault_root

SCRIPTS = Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"
MANIFEST = "_raw/manifest.ndjson"
MAX_BYTES = 10 * 1024 * 1024
PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
DATE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
FILENAME = re.compile(r"^[\w][\w .()\-À-ÿ]{0,118}\.[A-Za-z0-9]{1,8}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")

# kind -> (legacy type, workspaces that may hold it, what it requires).
# Finance belongs to the personal workspace and meetings to the work one: that
# is how the data was split, and a document of the other side is refused here
# instead of being discovered later in the wrong vault.
KINDS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "card-statement": ("fatura-cartao", ("personal",), "period"),
    "account-statement": ("extrato-conta", ("personal",), "period"),
    "receipt": ("comprovante", ("personal",), "period"),
    "purchase-ticket": ("ticket-compra", ("personal",), "date"),
    "meeting-transcript": ("transcricao-reuniao", ("work",), "date"),
    "meeting-minutes": ("ata-reuniao", ("work",), "date"),
    "document": ("documento", ("personal", "work"), ""),
    "other": ("outro", ("personal", "work"), ""),
}
LEGACY_KINDS = {legacy: kind for kind, (legacy, _, _) in KINDS.items()}

# One ingestion at a time: the duplicate check and the manifest append must not interleave.
_LOCK = threading.Lock()


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", plain.lower())).strip("-")


def _cli(*args: str, timeout: int = 120) -> tuple[int, str, str]:
    """Run the ingestion CLI against this server's vault. Output is not truncated."""
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "ingest.py"), *args],
        cwd=vault_root(), capture_output=True, text=True, timeout=timeout,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _documents() -> list[dict]:
    code, out, err = _cli("--json", "status")
    if code != 0:
        raise RuntimeError(f"the ingestion manifest could not be read: {(err or out).strip()[-300:]}")
    return json.loads(out)["documentos"]


def _receipt(doc: dict, **extra) -> dict:
    return {
        "id": doc.get("id"),
        "kind": LEGACY_KINDS.get(doc.get("tipo"), doc.get("tipo")),
        "source": doc.get("fonte"),
        "path": doc.get("arquivo"),
        "sha256": doc.get("sha256"),
        "bytes": doc.get("bytes"),
        "ingested_at": doc.get("em"),
        **extra,
    }


def _decode(content_base64: str, text: str) -> bytes:
    if bool((content_base64 or "").strip()) == bool(text):
        raise policy.PolicyError("give the document in exactly one of 'content_base64' (any file) or 'text' (plain text).")
    if text:
        data = text.encode("utf-8")
    else:
        try:
            data = base64.b64decode("".join(content_base64.split()), validate=True)
        except (binascii.Error, ValueError):
            raise policy.PolicyError("'content_base64' is not valid base64; the content may have been cut on the way.")
    if not data:
        raise policy.PolicyError("the document is empty.")
    if len(data) > MAX_BYTES:
        raise policy.PolicyError(f"the document has {len(data)} bytes; the limit is {MAX_BYTES}.")
    return data


def ingest_document(*, filename: str = "", kind: str, source: str, content_base64: str = "", text: str = "",
                    period: str = "", date: str = "", slug: str = "", sha256: str = "", upload_id: str = "",
                    client: str = "unknown") -> dict:
    """Validate, store, register and commit one document. Returns the receipt.

    Raises policy.PolicyError when the envelope is refused and RuntimeError when
    the vault or Git fails.
    """
    workspace = policy.workspace_name()
    if kind not in KINDS:
        raise policy.PolicyError(f"unknown kind '{kind}'. Use one of: {', '.join(KINDS)}.")
    legacy_kind, workspaces, requires = KINDS[kind]
    if workspace not in workspaces:
        raise policy.PolicyError(f"'{kind}' documents belong to the {workspaces[0]} workspace; this server serves the {workspace} one.")
    uploaded = None
    if upload_id:
        if content_base64 or text:
            raise policy.PolicyError("give 'upload_id' alone, without 'content_base64' or 'text'.")
        uploaded, meta = uploads.get(upload_id)
        filename = filename or meta["name"]
    name = Path(filename or "").name
    if name != (filename or "") or not FILENAME.match(name):
        raise policy.PolicyError("invalid filename: give a plain file name with an extension, no folders.")
    if not _slug(source):
        raise policy.PolicyError("'source' is required: the account, person or system the document came from.")
    if len(source) > 60 or len(slug) > 60:
        raise policy.PolicyError("'source' and 'slug' take at most 60 characters.")
    if period and not PERIOD.match(period):
        raise policy.PolicyError("invalid period: use YYYY-MM.")
    if date and not DATE.match(date):
        raise policy.PolicyError("invalid date: use YYYY-MM-DD.")
    if requires == "period" and not period:
        raise policy.PolicyError(f"'{kind}' needs 'period' (YYYY-MM), the month the document covers.")
    if requires == "date" and not date:
        raise policy.PolicyError(f"'{kind}' needs 'date' (YYYY-MM-DD).")
    declared = (sha256 or "").strip().lower()
    if declared and not SHA256.match(declared):
        raise policy.PolicyError("invalid sha256: 64 hexadecimal characters.")

    data = uploaded.read_bytes() if uploaded else _decode(content_base64, text)
    if len(data) > MAX_BYTES and not uploaded:
        raise policy.PolicyError(f"the document has {len(data)} bytes; the limit is {MAX_BYTES}.")
    digest = hashlib.sha256(data).hexdigest()
    if declared and declared != digest:
        raise policy.PolicyError(
            "the content does not match the declared sha256: it was cut or altered between the source "
            "and the engine. Nothing was stored."
        )
    try:
        policy.refuse_secrets(data.decode("utf-8"), "document")
    except UnicodeDecodeError:
        pass  # binary content (PDF, image): there is no text to scan

    root = vault_root()
    with _LOCK:
        for doc in _documents():
            if doc.get("sha256") == digest:
                uploads.remove(upload_id)
                return _receipt(doc, duplicate=True, commit="", push="nothing to push")

        staging = data_dir() / "staging" / uuid.uuid4().hex
        staging.mkdir(parents=True)
        try:
            staged = staging / name
            staged.write_bytes(data)
            args = ["--json", "add", str(staged), "--tipo", legacy_kind, "--fonte", source]
            for flag, value in (("--periodo", period), ("--data", date), ("--slug", slug)):
                if value:
                    args += [flag, value]
            code, out, err = _cli(*args)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        if code != 0:
            raise RuntimeError(f"the ingestion was refused by the vault module: {(err or out).strip()[-300:]}")
        doc = json.loads(out)
        # The destination is derived by the CLI from slugs; this confirms it landed in the tool's area.
        policy.check_write("document_ingest", doc["arquivo"])
        receipt = _receipt(doc, duplicate=False)
        uploads.remove(upload_id)
        if not versioning.is_versionable(root):
            return {**receipt, "commit": "", "push": "vault has no Git: not committed"}
        short = versioning.commit_from_agent(
            root, [doc["arquivo"], MANIFEST], f"feat(raw): ingest {kind} from {doc['fonte']}",
            tool="document_ingest", client=client, workspace=workspace,
        )
        return {**receipt, "commit": short, "push": versioning.push(root)}


def pending(limit: int = 50) -> dict:
    waiting = sorted((d for d in _documents() if not d.get("destilado")), key=lambda d: d.get("em") or "")
    cap = max(1, min(int(limit), 200))
    return {"pending": len(waiting), "showing": min(cap, len(waiting)), "documents": [_receipt(d) for d in waiting[:cap]]}


def register(server) -> None:
    @policy.tool(
        server, effect="write",
        description=(
            "Stores an original document in the workspace: a statement, a receipt, "
            "a meeting transcript, a file the owner sent. You collect it with your "
            "own connector and hand the content here, unchanged; the engine hashes "
            "it, refuses duplicates, files it by kind, source and period, and "
            "commits it. Returns a receipt with the document id. Binary files go in "
            "content_base64; plain text may go in text. When you can read a hash "
            "or compute one at the source, pass sha256 so a cut or altered copy is "
            "refused. Never summarize or retype the content: this is the original."
        ),
    )
    def document_ingest(kind: str, source: str, filename: str = "", content_base64: str = "", text: str = "",
                        period: str = "", date: str = "", slug: str = "", sha256: str = "", upload_id: str = "",
                        ctx: Context | None = None) -> str:
        """
        Args:
            filename: original file name with extension, no folders.
            kind: card-statement, account-statement, receipt, purchase-ticket
                (personal workspace); meeting-transcript, meeting-minutes (work
                workspace); document, other (both).
            source: account, person or system it came from (for example the bank).
            content_base64: the file bytes in base64. Use this or text.
            text: the content when it is plain text. Use this or content_base64.
            period: YYYY-MM, required for statements and receipts.
            date: YYYY-MM-DD, required for purchase tickets and meeting documents.
            slug: short name for the folder or file; defaults to the source.
            sha256: hash of the original, when known, to verify integrity.
            upload_id: id answered by POST /upload, in place of content_base64 or
                text. The best way for binary files when you can make an HTTP
                request: the bytes never pass through you.
        """
        try:
            receipt = ingest_document(
                filename=filename, kind=kind, source=source, content_base64=content_base64, text=text,
                period=period, date=date, slug=slug, sha256=sha256, upload_id=upload_id, client=policy.client_name(ctx),
            )
        except (RuntimeError, OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
            return f"failed: {error}"
        return json.dumps(receipt, ensure_ascii=False, indent=1)

    @policy.tool(
        server, effect="read",
        description=(
            "Original documents stored in this workspace that have not been "
            "distilled into a note yet, oldest first: id, kind, source, path and "
            "when each arrived. Does not return document content."
        ),
    )
    def ingestion_pending(limit: int = 50) -> str:
        """
        Args:
            limit: how many documents to list (1 to 200).
        """
        try:
            return json.dumps(pending(limit), ensure_ascii=False, indent=1)
        except (RuntimeError, subprocess.SubprocessError, json.JSONDecodeError) as error:
            return f"could not read the inventory: {error}"
