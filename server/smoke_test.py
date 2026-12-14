#!/usr/bin/env python3
"""Teste de fumaça do servidor MCP: autenticação, ferramentas e limites de acesso.

    python server/smoke_test.py http://127.0.0.1:8811 ../runtime/personal.env
    python server/smoke_test.py http://127.0.0.1:8811 --sem-auth     # servidor com PERSONAL_OS_AUTH=off

Lê o token do arquivo e nunca o imprime. Sai 1 se algum caso falhar.
"""
from __future__ import annotations

import asyncio
import json
import sys
import urllib.error
import urllib.request

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

BASE = sys.argv[1].rstrip("/")
SEM_AUTH = sys.argv[2] == "--sem-auth"
TOKEN = "" if SEM_AUTH else next(l.split("=", 1)[1].strip() for l in open(sys.argv[2]) if l.startswith("PERSONAL_OS_TOKEN="))
OK = ERRO = 0


def caso(nome: str, passou: bool, detalhe: str = "") -> None:
    global OK, ERRO
    OK += passou
    ERRO += not passou
    print(f"  {'ok   ' if passou else 'FALHA'}  {nome}" + (f"  [{detalhe}]" if detalhe and not passou else ""))


def status(caminho: str, token: str | None = None, metodo: str = "POST") -> int:
    req = urllib.request.Request(BASE + caminho, method=metodo, data=b"{}" if metodo == "POST" else None)
    if token is not None:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        return urllib.request.urlopen(req, timeout=10).status
    except urllib.error.HTTPError as e:
        return e.code


def texto(res) -> str:
    return "".join(getattr(c, "text", "") for c in res.content)


async def sessao() -> None:
    async with create_mcp_http_client(headers=None if SEM_AUTH else {"Authorization": f"Bearer {TOKEN}"}) as http:
        async with streamable_http_client(BASE + "/mcp", http_client=http) as fluxos:
            async with ClientSession(fluxos[0], fluxos[1]) as s:
                await s.initialize()
                nomes = sorted(t.name for t in (await s.list_tools()).tools)
                print("  ferramentas:", ", ".join(nomes))
                for esperado in ("workspace_info", "instrucoes_listar", "instrucao_ler", "cofre_status", "cofre_buscar", "cofre_ler", "cofre_contexto", "cofre_anotar"):
                    caso(f"ferramenta {esperado} publicada", esperado in nomes)

                info = json.loads(texto(await s.call_tool("workspace_info", {})))
                print("  workspace:", info)
                caso("workspace_info devolve perfil válido", info.get("perfil") in ("pessoal", "trabalho"))
                caso("índice existe", info.get("indice_existe") is True)

                lista = json.loads(texto(await s.call_tool("instrucoes_listar", {})))
                vistos = {i["nome"] for i in lista}
                print("  instruções:", ", ".join(sorted(vistos)))
                proprio, alheio = ("humanizer", "nota-de-reuniao") if info["perfil"] == "pessoal" else ("nota-de-reuniao", "humanizer")
                caso(f"instrução do workspace visível ({proprio})", proprio in vistos)
                caso(f"instrução do outro workspace oculta ({alheio})", alheio not in vistos)
                caso("instrucao_ler devolve o procedimento", len(texto(await s.call_tool("instrucao_ler", {"nome": proprio}))) > 500)
                caso("instrucao_ler recusa a do outro workspace", "não existe neste workspace" in texto(await s.call_tool("instrucao_ler", {"nome": alheio})))
                caso("instrucao_ler recusa sair da pasta", "fora do procedimento" in texto(await s.call_tool("instrucao_ler", {"nome": proprio, "arquivo": f"../{alheio}/SKILL.md"})))

                st = texto(await s.call_tool("cofre_status", {}))
                caso("cofre_status responde", "arquivo" in st.lower(), st[:120])
                busca = texto(await s.call_tool("cofre_buscar", {"consulta": "memória", "limite": 3}))
                caso("cofre_buscar devolve resultado", "memory/" in busca, busca[:160])
                fora = await s.call_tool("cofre_ler", {"caminho": "memory/../_raw/manifest.ndjson"})
                caso("cofre_ler recusa travessia para _raw", fora.is_error or "manifest" not in texto(fora)[:2000] or "fora" in texto(fora).lower(), texto(fora)[:120])
                cru = await s.call_tool("cofre_ler", {"caminho": "_raw/manifest.ndjson"})
                caso("cofre_ler recusa _raw direto", cru.is_error or "ingestao" not in texto(cru), texto(cru)[:120])
                dentro = await s.call_tool("cofre_ler", {"caminho": "memory/SOUL.md"})
                caso("cofre_ler abre nota permitida", not dentro.is_error and len(texto(dentro)) > 200)


def main() -> int:
    print(f"servidor: {BASE}")
    caso("healthz sem token responde 200", status("/healthz", metodo="GET") == 200)
    if SEM_AUTH:
        print("  (servidor sem autenticação: casos de 401 não se aplicam)")
    else:
        caso("/mcp sem token é 401", status("/mcp") == 401)
        caso("/mcp com token errado é 401", status("/mcp", "errado" * 8) == 401)
    asyncio.run(sessao())
    print(f"ok: {OK}  falhas: {ERRO}")
    return 1 if ERRO else 0


if __name__ == "__main__":
    raise SystemExit(main())
