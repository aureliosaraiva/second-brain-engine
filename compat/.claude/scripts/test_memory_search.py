"""Suíte da busca — escopo e peso por perfil (F3 do plano cloud).

Sem rede, sem banco e sem modelo: só as funções puras que decidem o que entra
no resultado e em que ordem. A recuperação vetorial e o BM25 são da Fase 3 e
não mudaram.

    uv run --project .claude/scripts python .claude/scripts/test_memory_search.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import memory_search as ms  # noqa: E402

OK = 0
FALHAS: list[str] = []


def confere(descricao: str, condicao: bool) -> None:
    global OK
    if condicao:
        OK += 1
    else:
        FALHAS.append(descricao)


# --- De onde veio cada chunk ---------------------------------------------------
confere("memory/trabalho/ é trabalho", ms.perfil_de("memory/trabalho/time/x.md") == "trabalho")
confere("memory/pessoal/ é pessoal", ms.perfil_de("memory/pessoal/financas/x.md") == "pessoal")
confere("raiz de memory/ é comum", ms.perfil_de("memory/MEMORY.md") == "comum")
confere("vault PARA é comum", ms.perfil_de("03-Recursos/runbook.md") == "comum")
confere("prefixo parecido não engana", ms.perfil_de("memory/trabalhos/x.md") == "comum")

# --- Peso do perfil ativo ------------------------------------------------------
caminhos = {1: "memory/pessoal/a.md", 2: "memory/trabalho/b.md", 3: "memory/MEMORY.md"}

# Scores próximos: o peso desempata a favor de quem pergunta.
perto = [(1, 0.80, 0, 0), (2, 0.75, 0, 0), (3, 0.70, 0, 0)]
r = ms.aplicar_peso_perfil(perto, caminhos, "trabalho", 1.15)
confere("perto: trabalho sobe para o topo no perfil trabalho", r[0][0] == 2)
confere("perto: o pessoal continua no resultado", 1 in [i[0] for i in r])
r = ms.aplicar_peso_perfil(perto, caminhos, "pessoal", 1.15)
confere("perto: no perfil pessoal, pessoal fica no topo", r[0][0] == 1)

# Scores distantes: o peso não esconde o que é claramente mais relevante.
longe = [(1, 0.95, 0, 0), (2, 0.40, 0, 0)]
r = ms.aplicar_peso_perfil(longe, caminhos, "trabalho", 1.15)
confere("longe: o pessoal muito mais relevante continua no topo", r[0][0] == 1)

# Peso 1 é neutro, e comum nunca ganha peso.
r = ms.aplicar_peso_perfil(perto, caminhos, "trabalho", 1.0)
confere("peso 1 mantém a ordem original", [i[0] for i in r] == [1, 2, 3])
r = ms.aplicar_peso_perfil([(3, 0.70, 0, 0)], caminhos, "trabalho", 1.15)
confere("comum não recebe peso", abs(r[0][1] - 0.70) < 1e-9)

# --- Escopo SQL ----------------------------------------------------------------
sql, params = ms.scope_sql("path", "trabalho", [], True)
confere("busca total: nenhuma restrição", sql == "" and params == [])
sql, params = ms.scope_sql("path", "trabalho", [], False)
confere("--so-perfil: exclui a outra subárvore", "<>" in sql and "memory/pessoal/" in params)
sql, params = ms.scope_sql("path", "trabalho", ["memory/pessoal/financas"], False)
confere("prefixo explícito na outra subárvore vence o --so-perfil", "<>" not in sql)
sql, params = ms.scope_sql("path", "pessoal", ["03-Recursos"], True)
confere("prefixo restringe mesmo na busca total", "03-Recursos" in params)

confere("o peso padrão é 1,15", ms.PESO_PERFIL == 1.15)

# --- Reuniões (2026-11-23) ------------------------------------------------------
cam = {1: "_normalized/reunioes/gemini/2026-10/a.md", 2: "memory/MEMORY.md",
       3: "_normalized/reunioes/notion/2026-09/b.md", 4: "_normalized/reunioes/gemini/2026-08/c.md",
       5: "03-Recursos/x.md"}
confere("reunião tem rótulo próprio", ms.perfil_de(cam[1]) == "reuniao")
r = ms.aplicar_peso_perfil([(1, 0.80, 0, 0), (2, 0.75, 0, 0)], cam, "trabalho", 1.15, 0.85)
confere("peso 0,85: nota destilada vence reunião quando o score é próximo", r[0][0] == 2)
r = ms.aplicar_peso_perfil([(1, 0.95, 0, 0), (2, 0.40, 0, 0)], cam, "trabalho", 1.15, 0.85)
confere("reunião muito mais relevante continua no topo", r[0][0] == 1)
itens = [(1, .9, 0, 0), (3, .8, 0, 0), (4, .7, 0, 0), (2, .6, 0, 0), (5, .5, 0, 0)]
r = ms.limitar_reunioes(itens, cam, 4, 2)
confere("teto: no máximo 2 reuniões, o resto completa com o cofre", [i[0] for i in r] == [1, 3, 2, 5])
r = ms.limitar_reunioes(itens, cam, 4, None)
confere("sem teto: corta só no limite", [i[0] for i in r] == [1, 3, 4, 2])

for falha in FALHAS:
    print(f"  FALHA  {falha}")
print(f"\nok: {OK}    falhas: {len(FALHAS)}")
raise SystemExit(1 if FALHAS else 0)
