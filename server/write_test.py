#!/usr/bin/env python3
"""Write-path test. ALWAYS run it against a throwaway clone of a vault.

    python server/write_test.py http://127.0.0.1:8813 <file.env | --no-auth>

It creates two inbox notes and ingests one document (twice, to see the duplicate
come back as the first receipt).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import sys

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

BASE = sys.argv[1].rstrip("/")
NO_AUTH = sys.argv[2] == "--no-auth"
TOKEN = "" if NO_AUTH else next(l.split("=", 1)[1].strip() for l in open(sys.argv[2]) if l.startswith("PERSONAL_OS_TOKEN="))
DOCUMENT = b"%PDF-1.4\r\n" + bytes(range(256)) * 8


def text(result) -> str:
    return "".join(getattr(c, "text", "") for c in result.content)


async def main() -> int:
    headers = None if NO_AUTH else {"Authorization": f"Bearer {TOKEN}"}
    async with create_mcp_http_client(headers=headers) as http:
        async with streamable_http_client(BASE + "/mcp", http_client=http) as streams:
            async with ClientSession(streams[0], streams[1]) as s:
                await s.initialize()
                first = text(await s.call_tool("capture_create", {"title": "Write test", "content": "first", "source": "test"}))
                second = text(await s.call_tool("capture_create", {"title": "Write test", "content": "second", "source": "test"}))
                empty = text(await s.call_tool("capture_create", {"title": "", "content": "x"}))
                document = {
                    "filename": "write-test.pdf", "kind": "document", "source": "write test",
                    "content_base64": base64.b64encode(DOCUMENT).decode(), "sha256": hashlib.sha256(DOCUMENT).hexdigest(),
                }
                stored = text(await s.call_tool("document_ingest", document))
                again = text(await s.call_tool("document_ingest", {**document, "filename": "another-name.pdf"}))
                pending = text(await s.call_tool("ingestion_pending", {"limit": 200}))
    for answer in (first, second, empty, stored, again):
        print(answer)
    a, b = (re.search(r"saved to (\S+), commit (\w+)", x) for x in (first, second))
    ok = bool(a and b and a.group(1) != b.group(1) and a.group(2) != b.group(2) and empty.startswith("refused"))
    try:
        one, two = json.loads(stored), json.loads(again)
        ok = ok and one["duplicate"] is False and bool(one["commit"]) and one["sha256"] == document["sha256"]
        ok = ok and one["path"].startswith("_raw/documentos/write-test/") and one["bytes"] == len(DOCUMENT)
        ok = ok and two["duplicate"] is True and two["id"] == one["id"] and two["commit"] == ""
        ok = ok and any(d["id"] == one["id"] for d in json.loads(pending)["documents"])
    except (ValueError, KeyError) as error:
        print("unexpected answer:", error)
        ok = False
    print("ok" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
