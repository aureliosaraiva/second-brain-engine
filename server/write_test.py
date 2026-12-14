#!/usr/bin/env python3
"""Teste da gravação pelo servidor. Rode SEMPRE contra um clone descartável do vault.

    python server/write_test.py http://127.0.0.1:8813 <arquivo.env>
"""
from __future__ import annotations

import asyncio
import re
import sys

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

BASE = sys.argv[1].rstrip("/")
TOKEN = next(l.split("=", 1)[1].strip() for l in open(sys.argv[2]) if l.startswith("PERSONAL_OS_TOKEN="))


def texto(res) -> str:
    return "".join(getattr(c, "text", "") for c in res.content)


async def main() -> int:
    async with create_mcp_http_client(headers={"Authorization": f"Bearer {TOKEN}"}) as http:
        async with streamable_http_client(BASE + "/mcp", http_client=http) as fluxos:
            async with ClientSession(fluxos[0], fluxos[1]) as s:
                await s.initialize()
                a = texto(await s.call_tool("cofre_anotar", {"titulo": "Teste de escrita", "conteudo": "primeira", "origem": "teste"}))
                b = texto(await s.call_tool("cofre_anotar", {"titulo": "Teste de escrita", "conteudo": "segunda", "origem": "teste"}))
                c = texto(await s.call_tool("cofre_anotar", {"titulo": "", "conteudo": "x"}))
    print(a); print(b); print(c)
    pa, pb = (re.search(r"gravado em (\S+), commit (\w+)", x) for x in (a, b))
    ok = bool(pa and pb and pa.group(1) != pb.group(1) and pa.group(2) != pb.group(2) and c.startswith("recusado"))
    print("ok" if ok else "FALHA")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
