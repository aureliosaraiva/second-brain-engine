#!/usr/bin/env python3
"""Write-path test. ALWAYS run it against a throwaway clone of a vault.

    python server/write_test.py http://127.0.0.1:8813 <file.env | --no-auth>
"""
from __future__ import annotations

import asyncio
import re
import sys

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

BASE = sys.argv[1].rstrip("/")
NO_AUTH = sys.argv[2] == "--no-auth"
TOKEN = "" if NO_AUTH else next(l.split("=", 1)[1].strip() for l in open(sys.argv[2]) if l.startswith("PERSONAL_OS_TOKEN="))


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
    print(first); print(second); print(empty)
    a, b = (re.search(r"saved to (\S+), commit (\w+)", x) for x in (first, second))
    ok = bool(a and b and a.group(1) != b.group(1) and a.group(2) != b.group(2) and empty.startswith("refused"))
    print("ok" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
