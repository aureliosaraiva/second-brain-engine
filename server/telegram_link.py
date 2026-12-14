#!/usr/bin/env python3
"""Finds the private chat that sent a pairing code to the bot. Prints one JSON line.

    python telegram_link.py <code>

Uses the legacy telegram module for the API call, so the token never appears in
an error. Exit 0 with {"chat_id", "user"}; exit 1 with {"error"}.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"))


def pick_chat(updates: list[dict], code: str) -> dict:
    """The one private chat whose message is exactly the code."""
    chats = {}
    for update in updates:
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") == "private" and (message.get("text") or "").strip() == code:
            chats[str(chat["id"])] = chat.get("username") or chat.get("first_name") or ""
    if not chats:
        return {"error": "no private chat sent this code to the bot yet."}
    if len(chats) > 1:
        return {"error": "more than one chat sent this code: start again with a new code."}
    (chat_id, user), = chats.items()
    return {"chat_id": chat_id, "user": user}


def main() -> int:
    import telegram
    try:
        updates = telegram._chamar("getUpdates")
    except RuntimeError as error:
        print(json.dumps({"error": f"the bot could not be reached: {error}"}, ensure_ascii=False))
        return 1
    found = pick_chat(updates, sys.argv[1])
    print(json.dumps(found, ensure_ascii=False))
    return 1 if "error" in found else 0


if __name__ == "__main__":
    raise SystemExit(main())
