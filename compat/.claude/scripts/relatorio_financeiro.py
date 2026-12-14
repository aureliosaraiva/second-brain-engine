#!/usr/bin/env python3
"""Relatório financeiro interativo — o ledger virando uma página que se navega.

Por que existe: `ledger.py report` gera o agregado por categoria de **um** mês,
em markdown, para o cofre. Isso responde "quanto gastei em agosto". Não responde
"como o gasto do Brasil evoluiu contra o da Espanha em 21 meses", que é uma
pergunta de comparação — e comparação em prosa não se lê, se recalcula na cabeça.

A saída é **um arquivo HTML sem dependência externa**: todo o dado embutido,
todo o gráfico desenhado em SVG por JS próprio. Sem CDN, sem rede no momento de
abrir. É o que permite guardá-lo, mandá-lo por e-mail ou publicá-lo depois sem
que nada quebre.

Onde ele cai: `_reports/`, ao lado de `_raw/` e `_normalized/` — **versionado**,
pela mesma decisão que versiona o extrato original. O relatório lista transação
individual; `memory/` continua recebendo só o agregado, por `ledger.py report`,
porque a regra "nenhum segredo dentro de memory/" vale palavra por palavra.

Duas premissas que o relatório declara na própria tela, porque quem lê precisa
saber:

1. **A taxa EUR/BRL é única para todo o período, e é editável na página.** O
   ledger guarda cada lançamento na moeda em que aconteceu; converter pela taxa
   do dia exigiria série histórica de câmbio, que o sistema não tem. Uma taxa
   fixa erra de forma previsível e visível — melhor do que uma série inventada.
2. **Transferência e investimento não são gasto.** Mesma regra do
   `ledger.py report`: circulação interna infla entrada e saída sem que nada
   tenha entrado ou saído. O toggle na página mostra os dois mundos.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path

from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "gsuite"))

import ledger  # noqa: E402  — LEDGER_ID, linhas_de

TEMPLATE = Path(__file__).resolve().parent / "templates" / "relatorio_financeiro.html"
SAIDA_PADRAO = ROOT / "_reports" / "financeiro.html"

# A divisão entre os dois lados é pela **moeda**, não pela conta: cada aba do
# relatório fecha na moeda em que o dinheiro existe, sem conversão. O Space
# `n26-brasil` é euro em conta europeia — fica do lado espanhol, destacado como
# o que é: gasto de viagem ao Brasil, pago em euro. Chamá-lo de "Brasil" faria a
# aba brasileira somar duas moedas e deixar de fechar contra o extrato.
CONTA_VIAGEM_BR = "n26-brasil"

# Mesma regra do `ledger.py report`. `salario` fica de fora de propósito: é
# receita de verdade e pertence ao total.
NAO_GASTO = ("transferencia", "investimento")

# Serial do Sheets: algumas linhas antigas foram gravadas antes de o ledger
# passar a escrever data como texto ISO, e voltam como número.
EPOCH_SHEETS = dt.date(1899, 12, 30)


def _iso(valor) -> str:
    """Data do Sheets — texto ISO ou serial — sempre como YYYY-MM-DD."""
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return (EPOCH_SHEETS + dt.timedelta(days=int(valor))).isoformat()
    return str(valor).strip()[:10]


def _num(valor) -> float:
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return float(valor)
    texto = str(valor).strip().replace(" ", "")
    if not texto:
        return 0.0
    # O Sheets pode devolver "1.234,56" ou "1,234.56" dependendo do locale.
    if "," in texto and "." in texto:
        if texto.rfind(",") > texto.rfind("."):
            texto = texto.replace(".", "").replace(",", ".")
        else:
            texto = texto.replace(",", "")
    elif "," in texto:
        texto = texto.replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return 0.0


# O nome completo, e não só "AURELIO": `GREICY ALBANAES SARAIVA` e
# `JOAO CARLOS SARAIVA` também aparecem no extrato, e Pix com eles é
# transferência a terceiro, não dinheiro dele mudando de país.
NOME_PROPRIO = "AURELIO SARAIVA"


def pernas_da_ponte(linhas: list[dict]) -> dict:
    """As duas pontas do dinheiro que atravessa — medidas, não casadas.

    O elo do meio é a Wise, que **não tem extrato no ledger**. Sem ele, saída da
    Espanha e chegada no Brasil não se casam lançamento a lançamento, e forçar o
    casamento por proximidade de data produziria uma taxa de câmbio inventada com
    cara de medida. Então cada perna é reportada na própria moeda, e a diferença
    entre elas fica visível em vez de ser explicada.
    """
    pernas = {"es_saiu": {}, "es_entrou": {}, "br_saiu": {}, "br_entrou": {}}
    itens = {k: [] for k in pernas}
    cruzou = []
    for r in linhas:
        desc = r["descricao"].upper()
        if NOME_PROPRIO not in desc:
            continue
        lado = "br" if r["moeda"] == "BRL" else "es"
        chave = f"{lado}_{'saiu' if r['valor'] < 0 else 'entrou'}"
        p = r["data"][:7]
        # A Wise se nomeia na descrição do lado brasileiro
        # (`WISE BRASIL IP LTDA`). É a única prova, dentro do ledger, de que
        # aquele dinheiro atravessou de verdade — o resto é movimento entre
        # contas suas, que pode ser dentro do mesmo país.
        via_wise = "WISE" in desc
        pernas[chave][p] = round(pernas[chave].get(p, 0.0) + abs(r["valor"]), 2)
        item = {"data": r["data"], "valor": abs(r["valor"]), "conta": r["conta"],
                "descricao": r["descricao"], "wise": via_wise}
        itens[chave].append(item)
        if via_wise:
            cruzou.append(dict(item, moeda=r["moeda"], sentido=chave))
    return {
        "meses": {k: v for k, v in pernas.items()},
        "itens": {k: sorted(v, key=lambda x: x["data"]) for k, v in itens.items()},
        "totais": {k: round(sum(v.values()), 2) for k, v in pernas.items()},
        "wise": sorted(cruzou, key=lambda x: x["data"]),
    }


CAMBIO_WISE = ROOT / "_normalized" / "financas" / "wise" / "cambio.json"


def cambio_medido() -> dict:
    """A série de câmbio realmente praticada, extraída do extrato da Wise.

    Antes disto a taxa do relatório era premissa — 6,30 chutado, editável na
    página. Agora existe medição: cada conversão traz data, taxa nominal e
    tarifa. O default vira a **efetiva ponderada por volume**, que é o que ele de
    fato recebeu por euro debitado, tarifa dentro.

    Ponderar importa: a conversão de 09/09/2026 sozinha é 62% do volume, e uma
    média simples das cinco daria peso igual a uma travessia de mil euros e a
    uma de dez mil.
    """
    if not CAMBIO_WISE.exists():
        return {}
    dados = json.loads(CAMBIO_WISE.read_text(encoding="utf-8"))
    conv = [c for c in dados.get("conversoes", [])
            if c["de"] == "EUR" and c["para"] == "BRL"]
    if not conv:
        return {}
    debitado = sum(c["debitado"] for c in conv)
    recebido = sum(c["destino"] for c in conv)
    return {
        "conversoes": conv,
        "efetiva_ponderada": round(recebido / debitado, 4) if debitado else 0.0,
        "min": round(min(c["taxa_efetiva"] for c in conv), 4),
        "max": round(max(c["taxa_efetiva"] for c in conv), 4),
        "de": conv[0]["data"], "ate": conv[-1]["data"],
        "volume_eur": round(debitado, 2), "volume_brl": round(recebido, 2),
    }


def carregar_orcamento() -> dict:
    """Metas por categoria, da aba `orcamento`.

    A aba é dele, pelo mesmo motivo de `categorias` e `contas`: meta de gasto se
    revisa no mês seguinte, e exigir commit para isso mata o hábito. Sem a aba,
    a página cai para a régua do histórico e **diz** que caiu — orçamento que
    não distingue "minha meta" de "meu normal" responde a pergunta errada.

    Duas linhas não são categoria de gasto, e vivem aqui porque são a mesma
    decisão, revista na mesma hora:

    - `__teto_compartilhada__` — quanto é transferido para a conta compartilhada
      por mês. **É o teto do orçamento familiar**, não uma estimativa: o que
      passa disso sai de saldo que já estava lá.
    - `__poupanca_alvo__` — quanto ele quer investir por mês, do que sobra na
      conta principal depois do aporte.

    O teto mudou de valor no tempo — era 3.700 € em 2025, virou 4.000 €. Por
    isso ele é por ano (`__teto__2025`, `__teto__2026`), com
    `__teto_compartilhada__` como fallback para o ano sem linha própria.
    Comparar 2025 contra o alvo de 2026 faria a grade discordar da planilha que
    ele já validou.
    """
    metas: dict[str, float] = {}
    poupanca = 0.0
    teto = 0.0
    tetos: dict[str, float] = {}
    try:
        linhas = ledger.linhas_de("orcamento")
    except Exception as erro:                                       # noqa: BLE001
        print(f"  ! aba 'orcamento' indisponível ({erro}) — a página usa a régua do histórico")
        return {"metas": {}, "poupanca_alvo": 0.0, "teto": 0.0, "tetos": {},
                "origem": "historico"}
    for linha in linhas:
        categoria = str(linha.get("categoria", "")).strip()
        if not categoria:
            continue
        valor = _num(linha.get("meta_eur", 0))
        if categoria == "__poupanca_alvo__":
            poupanca = valor
        elif categoria == "__teto_compartilhada__":
            teto = valor
        elif categoria.startswith("__teto__"):
            tetos[categoria[len("__teto__"):]] = valor
        else:
            metas[categoria] = valor
    return {"metas": metas, "poupanca_alvo": poupanca, "teto": teto, "tetos": tetos,
            "origem": "planilha" if metas else "historico"}


def carregar(inicio: str) -> dict:
    """Lê a planilha e devolve o dataset já compactado para o navegador."""
    tx_raw = ledger.linhas_de("transacoes")
    contas_raw = ledger.linhas_de("contas")
    saldos_raw = ledger.linhas_de("saldos")

    contas_meta = {}
    for linha in contas_raw:
        slug = str(linha.get("slug", "")).strip()
        if not slug:
            continue
        contas_meta[slug] = {
            "banco": str(linha.get("banco", "")).strip(),
            "tipo": str(linha.get("tipo", "")).strip(),
            "moeda": str(linha.get("moeda", "")).strip() or "EUR",
            "ativa": str(linha.get("ativa", "")).strip(),
        }

    linhas = []
    for linha in tx_raw:
        data = _iso(linha.get("data", ""))
        if not data or data < inicio:
            continue
        linhas.append({
            "data": data,
            "conta": str(linha.get("conta", "")).strip(),
            "descricao": str(linha.get("descricao", "")).strip(),
            "valor": _num(linha.get("valor", 0)),
            "moeda": str(linha.get("moeda", "")).strip() or "EUR",
            "categoria": str(linha.get("categoria", "")).strip(),
            "subcategoria": str(linha.get("subcategoria", "")).strip(),
        })
    linhas.sort(key=lambda r: (r["data"], r["conta"]))

    contas = sorted({r["conta"] for r in linhas})
    categorias = sorted({r["categoria"] for r in linhas if r["categoria"]})
    subcategorias = sorted({r["subcategoria"] for r in linhas if r["subcategoria"]})
    moedas = ["EUR", "BRL"]

    ic = {c: i for i, c in enumerate(contas)}
    ik = {c: i for i, c in enumerate(categorias)}
    isub = {s: i for i, s in enumerate(subcategorias)}
    im = {m: i for i, m in enumerate(moedas)}

    tx = [[
        r["data"],
        ic[r["conta"]],
        r["descricao"],
        round(r["valor"], 2),
        im.get(r["moeda"], 0),
        ik.get(r["categoria"], -1),
        isub.get(r["subcategoria"], -1),
        1 if r["moeda"] == "BRL" else 0,
        1 if r["conta"] == CONTA_VIAGEM_BR else 0,
    ] for r in linhas]

    saldos = []
    for linha in saldos_raw:
        conta = str(linha.get("conta", "")).strip()
        if not conta:
            continue
        saldos.append({
            "conta": conta,
            "periodo": str(linha.get("periodo", "")).strip(),
            "declarado": _num(linha.get("saldo_declarado", 0)),
            "delta": _num(linha.get("delta", 0)),
        })

    ponte = pernas_da_ponte(linhas)
    cambio = cambio_medido()

    sem_cat = [r for r in linhas if not r["categoria"]]
    volume_sem_cat = Counter()
    for r in sem_cat:
        volume_sem_cat[r["moeda"]] += abs(r["valor"])

    periodos = sorted({r["data"][:7] for r in linhas})
    agora = dt.datetime.now().astimezone()

    return {
        "gerado_em": agora.isoformat(timespec="minutes"),
        "gerado_em_legivel": agora.strftime("%d/%m/%Y %H:%M"),
        "inicio": inicio,
        "periodos": periodos,
        "contas": contas,
        "contas_meta": [contas_meta.get(c, {}) for c in contas],
        "categorias": categorias,
        "subcategorias": subcategorias,
        "moedas": moedas,
        "nao_gasto": [ik[c] for c in NAO_GASTO if c in ik],
        "receita": [ik[c] for c in ("salario",) if c in ik],
        "tx": tx,
        "saldos": saldos,
        "ponte": ponte,
        "cambio": cambio,
        "orcamento": carregar_orcamento(),
        "qualidade": {
            "total": len(linhas),
            "sem_categoria": len(sem_cat),
            "volume_sem_categoria": {m: round(v, 2) for m, v in volume_sem_cat.items()},
        },
    }


def gerar(dados: dict, saida: Path, taxa: float | None) -> Path:
    html = TEMPLATE.read_text(encoding="utf-8")
    # `--taxa` explícito vence; sem ele, a medição da Wise vence o chute.
    medida = (dados.get("cambio") or {}).get("efetiva_ponderada")
    dados = dict(dados, taxa_padrao=taxa or medida or 6.30,
                 taxa_e_medida=bool(taxa is None and medida))
    # `</script>` dentro de uma descrição fecharia o bloco cedo; `<` escapado
    # continua sendo JSON válido e não é reinterpretado pelo parser de HTML.
    payload = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    html = html.replace("__DADOS__", payload)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(html, encoding="utf-8")
    return saida


def main() -> int:
    p = argparse.ArgumentParser(description="Relatório financeiro interativo em HTML.")
    # Dezembro de 2024 entra de propósito: o salário que financia janeiro de 2025
    # cai em 30/12/2024, e a aba Orçamento conta por competência. Sem esse mês a
    # grade abre o ano com janeiro zerado — e a planilha dele mostra 5.227,83.
    p.add_argument("--inicio", default="2024-12-01",
                   help="Primeira data incluída (YYYY-MM-DD). Padrão: 2024-12-01")
    p.add_argument("--saida", type=Path, default=SAIDA_PADRAO,
                   help=f"Arquivo HTML de saída. Padrão: {SAIDA_PADRAO}")
    p.add_argument("--taxa", type=float, default=None,
                   help="Força a taxa BRL/EUR da página. Sem ela, usa a efetiva "
                        "ponderada medida no extrato da Wise (e, sem Wise, 6,30).")
    args = p.parse_args()

    dados = carregar(args.inicio)
    if not dados["tx"]:
        print(f"Nenhum lançamento a partir de {args.inicio}.", file=sys.stderr)
        return 1

    destino = gerar(dados, args.saida, args.taxa)
    q = dados["qualidade"]
    print(f"{destino}")
    print(f"  {q['total']} lançamentos · {len(dados['periodos'])} meses "
          f"({dados['periodos'][0]} → {dados['periodos'][-1]})")
    print(f"  {q['sem_categoria']} sem categoria "
          f"({q['sem_categoria'] * 100 // max(q['total'], 1)}%)")
    c = dados.get("cambio") or {}
    if c:
        print(f"  câmbio medido: {c['efetiva_ponderada']} R$/€ efetivos "
              f"({len(c['conversoes'])} conversões, {c['de']} a {c['ate']})")
    else:
        print("  câmbio: sem medição — usando premissa")
    print(f"  {destino.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
