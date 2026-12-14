#!/usr/bin/env python3
"""Imprime um resumo (tamanhos e contagens, sem conteúdo) do que cada ferramenta devolve."""
import asyncio, json, sys
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

async def main():
    async with create_mcp_http_client() as http:
        async with streamable_http_client(sys.argv[1].rstrip("/") + "/mcp", http_client=http) as f:
            async with ClientSession(f[0], f[1]) as s:
                await s.initialize()
                t = lambda r: "".join(getattr(c, "text", "") for c in r.content)
                print("ferramentas:", len((await s.list_tools()).tools))
                d = t(await s.call_tool("decisoes_listar", {"limite": 200})); print("decisoes:", d.split("\n")[0], "|", len(d), "chars")
                r = t(await s.call_tool("reunioes_do_dia", {"data": sys.argv[2]}))
                try:
                    j = json.loads(r); print("reunioes", j["dia"], "qtd", len(j["reunioes"]), "cobertura", j["cobertura"], "presencas", sorted({x["presenca"] for x in j["reunioes"]}))
                except Exception: print("reunioes:", r[:90])
                e = json.loads(t(await s.call_tool("execucoes_faltas", {"dias": 3}))); print("faltas:", len(e["faltas"]), sorted({x["tarefa"] for x in e["faltas"]}))
                q = t(await s.call_tool("tarefas_quadro", {"secao": "atencao"})); print("quadro:", q.split("\n")[0][:110], "| itens", q.count("\n- "))
                i = t(await s.call_tool("ingestao_status", {})); print("ingestao:", " / ".join(i.strip().splitlines()[:3])[:200])
                m = json.loads(t(await s.call_tool("memoria_secoes", {}))); print("secoes:", [(x["secao"], x["linhas"]) for x in m])
                v = t(await s.call_tool("nota_vizinhos", {"nota": "MEMORY"})); print("vizinhos MEMORY:", len(v), "chars,", v.count("[["), "links")
asyncio.run(main())
