"""Uploads: files handed to the engine over HTTP, outside the model.

A binary file (a PDF statement, a CSV export) cannot go through a tool argument
without being emitted by the model, byte by byte. A client that can make an HTTP
request sends the file to POST /upload?name=<file name> with the same bearer
token and gets an upload id; the tools then take the id instead of the content.
Uploads live in <data dir>/uploads, outside the vault, until a tool consumes them.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
import uuid
from pathlib import Path

import policy
from sb_paths import data_dir

MAX_BYTES = 25 * 1024 * 1024
KEEP_SECONDS = 24 * 3600  # an upload no tool consumed is dropped after a day
MAX_STORED = 200 * 1024 * 1024  # total waiting to be consumed
NAME = re.compile(r"^[\w][\w .,()€\-À-ÿ]{0,150}\.[A-Za-z0-9]{1,8}$")
ID = re.compile(r"^[0-9a-f]{32}$")


def _folder() -> Path:
    return data_dir() / "uploads"


def save(name: str, data: bytes) -> dict:
    if not NAME.match(name or "") or Path(name).name != name:
        raise policy.PolicyError("invalid name: give the original file name with its extension, no folders.")
    if not data:
        raise policy.PolicyError("empty upload.")
    if len(data) > MAX_BYTES:
        raise policy.PolicyError(f"the upload has {len(data)} bytes; the limit is {MAX_BYTES}.")
    if _folder().is_dir():
        for old in _folder().iterdir():
            if old.is_dir() and time.time() - old.stat().st_mtime > KEEP_SECONDS:
                shutil.rmtree(old, ignore_errors=True)
    stored = sum(f.stat().st_size for f in _folder().rglob("*") if f.is_file()) if _folder().is_dir() else 0
    if stored + len(data) > MAX_STORED:
        raise policy.PolicyError("too many uploads are waiting to be used; use or wait for them to expire.")
    upload_id = uuid.uuid4().hex
    folder = _folder() / upload_id
    folder.mkdir(parents=True)
    (folder / name).write_bytes(data)
    meta = {"upload_id": upload_id, "name": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    (folder / ".meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


def get(upload_id: str) -> tuple[Path, dict]:
    """(file path, metadata) of an upload, or PolicyError."""
    folder = _folder() / (upload_id or "")
    if not ID.match(upload_id or "") or not (folder / ".meta.json").is_file():
        raise policy.PolicyError(f"unknown upload id '{upload_id}'. Send the file to POST /upload?name=<file name> first.")
    meta = json.loads((folder / ".meta.json").read_text(encoding="utf-8"))
    path = folder / meta["name"]
    if not path.is_file() or path.stat().st_size != meta["bytes"]:
        raise policy.PolicyError(f"the upload '{upload_id}' is damaged; send the file again.")
    return path, meta


def remove(upload_id: str) -> None:
    if ID.match(upload_id or ""):
        shutil.rmtree(_folder() / upload_id, ignore_errors=True)
