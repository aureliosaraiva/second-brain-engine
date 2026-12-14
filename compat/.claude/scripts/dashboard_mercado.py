#!/usr/bin/env python3
"""Dashboard dos gastos de supermercado — os tickets da Mercadona, item a item.

    uv run --project .claude/scripts python .claude/scripts/dashboard_mercado.py

Escopo: **só o que tem ticket.** São 191 tickets e 2.490 itens, e é a única
fonte do cofre que sabe *o que* foi comprado — o extrato bancário sabe só
quanto. Em troca, cobre menos de um terço do gasto de mercado: a categoria
`alimentacao` do ledger soma ~25 mil €, entre Mercadona sem ticket, Consum,
Carrefour, padaria e açougue do bairro. A aba "Fontes e ressalvas" diz isso na
cara, para o detalhe nunca ser lido como se fosse o total.

A taxonomia de produto vem da aba `produtos` da planilha; sem ela, das regras
semente de `taxonomia_produtos.py`. A página declara qual das duas usou — um
dashboard que não diz de onde veio a classificação é um que ninguém audita.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path

AQUI = Path(__file__).resolve().parent
from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
sys.path.insert(0, str(AQUI))
sys.path.insert(0, str(AQUI / "gsuite"))

import taxonomia_produtos as tx  # noqa: E402

NORMALIZADO = ROOT / "_normalized" / "financas" / "mercadona" / "tickets.ndjson"
TEMPLATE = AQUI / "templates" / "dashboard_mercado.html"
SAIDA = ROOT / "_reports" / "mercado.html"

# Produto precisa de um mínimo de compras para a série de preço dizer algo.
# Com 2 pontos, "variação" é ruído de embalagem; o corte é conservador de
# propósito, e a página diz quantos produtos ficaram de fora por ele.
MIN_COMPRAS_SERIE = 5


def carregar_tickets() -> list[dict]:
    if not NORMALIZADO.exists():
        raise SystemExit(f"não achei {NORMALIZADO.relative_to(ROOT)} — rode 'mercadona.py sync'")
    return [json.loads(linha) for linha in NORMALIZADO.open(encoding="utf-8") if linha.strip()]


def carregar_regras(usar_planilha: bool) -> tuple[list[tuple], str]:
    """Regras da aba `produtos`; cai para a semente se ela não existir."""
    if usar_planilha:
        try:
            import ledger
            linhas = ledger.linhas_de("produtos")
            regras = []
            for linha in linhas:
                padrao = str(linha.get("padrao_regex", "")).strip()
                if not padrao:
                    continue
                try:
                    prioridade = int(float(str(linha.get("prioridade", 50)).replace(",", ".")))
                except ValueError:
                    prioridade = 50
                regras.append((prioridade, padrao,
                               str(linha.get("categoria", "")).strip(),
                               str(linha.get("subcategoria", "")).strip(),
                               str(linha.get("observacao", "")).strip()))
            if regras:
                return sorted(regras), "planilha"
        except Exception as erro:                                  # noqa: BLE001
            print(f"  ! aba 'produtos' indisponível ({erro}) — usando as regras semente")
    return sorted(tx.REGRAS), "semente"


def classificar(regras: list[tuple]) -> callable:
    compiladas = []
    for _, padrao, categoria, subcategoria, _obs in regras:
        try:
            compiladas.append((re.compile(padrao, re.I), categoria, subcategoria))
        except re.error as erro:
            print(f"  ! regex inválida, ignorada: {padrao!r} ({erro})")

    def resolver(descricao: str) -> tuple[str, str]:
        for rx, categoria, subcategoria in compiladas:
            if rx.search(descricao):
                return categoria, subcategoria
        return "", ""

    return resolver


def chave_produto(descricao: str) -> str:
    """Normaliza para agrupar o mesmo produto escrito de dois jeitos.

    O ledger já ensinou isto duas vezes: `Maria Desamparado` virou
    `MARIA DESAMPARADOS` e criou duas linhas para o mesmo aluguel (Fase 10.7).
    Aqui o risco é o mesmo — caixa, acento e espaço duplo separam o que é um
    produto só. Uma letra a mais continua criando dois; isso a normalização
    não resolve, e é por isso que a página lista os produtos por gasto, onde
    um par duplicado salta à vista.
    """
    limpo = unicodedata.normalize("NFKD", descricao.strip().upper())
    limpo = "".join(c for c in limpo if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", limpo)


def montar(tickets: list[dict], resolver) -> dict:
    tickets = sorted(tickets, key=lambda t: (t.get("data") or "", t.get("numero") or ""))

    rotulo_de: dict[str, str] = {}
    cat_de: dict[str, str] = {}
    compras: dict[str, list] = defaultdict(list)
    gasto_produto: defaultdict[str, float] = defaultdict(float)
    qtd_produto: defaultdict[str, float] = defaultdict(float)

    linhas_ticket = []
    itens_flat = []
    sem_itens = 0

    for idx, ticket in enumerate(tickets):
        data = ticket.get("data") or ""
        itens = ticket.get("itens") or []
        if not itens:
            sem_itens += 1
        linhas_ticket.append([data, round(float(ticket.get("total") or 0), 2), len(itens)])

        for item in itens:
            bruto = (item.get("descricao") or "").strip()
            if not bruto:
                continue
            chave = chave_produto(bruto)
            rotulo_de.setdefault(chave, bruto)
            if chave not in cat_de:
                cat_de[chave] = resolver(bruto)[0]
            total = round(float(item.get("total") or 0), 2)
            qtd = float(item.get("quantidade") or 0) or None
            peso = item.get("peso_kg")
            unit = item.get("preco_unit")
            if unit is None and item.get("preco_kg") is not None:
                unit = item.get("preco_kg")
            gasto_produto[chave] += total
            qtd_produto[chave] += (qtd or 0)
            itens_flat.append([chave, idx, total])
            if unit:
                compras[chave].append([data, round(float(unit), 4), bool(peso)])

    produtos = sorted(gasto_produto, key=lambda k: -gasto_produto[k])
    ip = {chave: i for i, chave in enumerate(produtos)}

    categorias = [c for c in tx.ORDEM if c in set(cat_de.values())]
    categorias += sorted({c for c in cat_de.values() if c and c not in categorias})
    categorias.append("")                                   # o sem categoria, sempre por último
    ik = {c: i for i, c in enumerate(categorias)}

    # Série de preço só para quem tem repetição bastante. Guardamos a série
    # inteira: a página calcula a variação, e mostrar os pontos é o que permite
    # desconfiar dela — três compras num mês e uma dois anos depois "sobem" de
    # preço sem que isso signifique inflação.
    series = {}
    descartados_serie = 0
    for chave, pontos in compras.items():
        distintos = {p[0] for p in pontos}
        if len(distintos) < MIN_COMPRAS_SERIE:
            descartados_serie += 1
            continue
        series[ip[chave]] = sorted(pontos, key=lambda p: p[0])

    total_geral = sum(gasto_produto.values())
    por_categoria: defaultdict[str, float] = defaultdict(float)
    for chave, valor in gasto_produto.items():
        por_categoria[cat_de[chave]] += valor

    # Mês × categoria, que é a tendência de composição.
    mes_cat: defaultdict[tuple, float] = defaultdict(float)
    mes_total: defaultdict[str, float] = defaultdict(float)
    mes_tickets: defaultdict[str, int] = defaultdict(int)
    for chave, idx, total in itens_flat:
        mes = linhas_ticket[idx][0][:7]
        mes_cat[(mes, cat_de[chave])] += total
        mes_total[mes] += total
    for linha in linhas_ticket:
        mes_tickets[linha[0][:7]] += 1

    meses = sorted(mes_total)
    # Mês sem nenhum ticket dentro do intervalo não pode sumir do eixo: é
    # justamente o buraco (agosto/2026, ele estava no Brasil) que conta algo.
    if meses:
        preenchidos, ano, mes = [], int(meses[0][:4]), int(meses[0][5:7])
        while f"{ano:04d}-{mes:02d}" <= meses[-1]:
            preenchidos.append(f"{ano:04d}-{mes:02d}")
            mes += 1
            if mes == 13:
                ano, mes = ano + 1, 1
        meses = preenchidos

    return {
        "gerado": date.today().isoformat(),
        "categorias": categorias,
        "rotulos": [tx.ROTULOS.get(c, c or "(sem categoria)") for c in categorias],
        "produtos": [[rotulo_de[c], ik[cat_de[c]], round(gasto_produto[c], 2),
                      sum(1 for i in itens_flat if i[0] == c)] for c in produtos],
        "series": {str(k): v for k, v in series.items()},
        "tickets": linhas_ticket,
        "meses": meses,
        "mes_total": [round(mes_total.get(m, 0.0), 2) for m in meses],
        "mes_tickets": [mes_tickets.get(m, 0) for m in meses],
        "mes_cat": [[round(mes_cat.get((m, c), 0.0), 2) for c in categorias] for m in meses],
        "por_categoria": [round(por_categoria.get(c, 0.0), 2) for c in categorias],
        "resumo": {
            "total": round(total_geral, 2),
            "tickets": len(linhas_ticket),
            "itens": len(itens_flat),
            "produtos": len(produtos),
            "sem_itens": sem_itens,
            "cobertura_gasto": round(
                (total_geral - por_categoria.get("", 0.0)) / total_geral * 100, 1)
            if total_geral else 0.0,
            "descartados_serie": descartados_serie,
            "min_compras_serie": MIN_COMPRAS_SERIE,
            "primeiro": linhas_ticket[0][0] if linhas_ticket else "",
            "ultimo": linhas_ticket[-1][0] if linhas_ticket else "",
        },
    }


def gerar(dados: dict, saida: Path, origem_regras: str) -> Path:
    if not TEMPLATE.exists():
        raise SystemExit(f"template ausente: {TEMPLATE}")
    html = TEMPLATE.read_text(encoding="utf-8")
    dados["origem_regras"] = origem_regras
    html = html.replace("__DADOS__", json.dumps(dados, ensure_ascii=False, separators=(",", ":")))
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(html, encoding="utf-8")
    return saida


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--saida", default=str(SAIDA.relative_to(ROOT)),
                        help="caminho relativo à raiz do repo")
    parser.add_argument("--sem-planilha", action="store_true",
                        help="não consulta a aba `produtos`; usa só as regras semente")
    args = parser.parse_args()

    tickets = carregar_tickets()
    regras, origem = carregar_regras(not args.sem_planilha)
    dados = montar(tickets, classificar(regras))

    resumo = dados["resumo"]
    destino = gerar(dados, ROOT / args.saida, origem)
    print(f"regras: {len(regras)} ({origem})")
    print(f"{resumo['tickets']} tickets · {resumo['itens']} itens · "
          f"{resumo['produtos']} produtos · {resumo['total']:.2f} €")
    print(f"classificado: {resumo['cobertura_gasto']:.1f}% do gasto")
    print(f"escrito: {destino.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
