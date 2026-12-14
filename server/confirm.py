"""Confirmation by two identical deliveries.

Text that reaches the engine as a tool argument was emitted by the model and can
be cut or reworded on the way. When the source offers no hash, the engine keeps
the first delivery outside the vault and accepts the content only when a second,
separate delivery matches it byte for byte. Strong evidence, not proof.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from sb_paths import data_dir

NEXT = "read the source again in a new call and deliver the same content again; it is accepted when two deliveries match."


def _file(kind: str, key: str) -> Path:
    return data_dir() / "awaiting" / kind / (hashlib.sha256(key.encode()).hexdigest()[:24] + ".json")


def deliver(kind: str, key: str, content: str) -> dict:
    """{'state': 'confirmed'} on the second identical delivery; otherwise the answer for the agent."""
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    path = _file(kind, key)
    previous = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    if previous and previous["sha256"] == digest:
        return {"state": "confirmed", "sha256": digest}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"key": key, "sha256": digest, "content": content,
                                "received_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, ensure_ascii=False), encoding="utf-8")
    answer = {"sha256": digest, "bytes": len(content.encode("utf-8")), "next": NEXT}
    if previous is None:
        return {"state": "awaiting_confirmation", **answer}
    old = previous.get("content", "")
    offset = next((i for i, (a, b) in enumerate(zip(old, content)) if a != b), min(len(old), len(content)))
    return {"state": "diverged", **answer,
            "difference": {"first_difference_at_character": offset, "line": content.count("\n", 0, offset) + 1,
                           "previous_length": len(old), "this_length": len(content)},
            "note": "this delivery differs from the previous one, so one of them was altered on the way. This one replaced it."}


def clear(kind: str, key: str) -> None:
    _file(kind, key).unlink(missing_ok=True)
