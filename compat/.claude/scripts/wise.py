#!/usr/bin/env python3
"""Wise — o elo que faltava entre a conta espanhola e a brasileira.

Até aqui o ledger via as duas pontas e não via o meio. Saía euro da N26 para
"outra conta sua"; entrava real no Nubank de "outra conta sua"; e a ligação
entre as duas era conjectura, porque a Wise não tinha extrato aqui. Pior: casar
as pernas por proximidade de data produzia taxas que se contradiziam — 1.000 €
viravam R$ 7.341,60 num dia e 2.000 € viravam R$ 10.000,00 duas semanas antes.

Com este extrato a contradição se explica: **a Wise tem saldo**. O que entra num
dia não é o que sai no outro; entre os dois existe uma conversão datada, com
taxa e tarifa próprias. Por isso o CSV tem três direções, e cada uma é um tipo
de evento diferente:

| Direção | O que é | Moedas |
|---|---|---|
| `IN` | dinheiro entrando na Wise (da N26, do MyInvestor, cashback) | uma só |
| `NEUTRAL` | **a conversão** — o único lugar onde EUR vira BRL | duas |
| `OUT` | dinheiro saindo da Wise (Pix para o Nubank) | uma só |

O `NEUTRAL` é o que este módulo existe para extrair. Ele carrega a **taxa de
câmbio realmente praticada**, com data — a série que o relatório financeiro usava
como premissa editável e agora pode usar como medição.

Uma ressalva que o parser não resolve: este export cobre de 2026-04 em diante,
e a N26 tem saídas para conta própria desde 2025-02. **A série é parcial**, e
`verificar` diz isso em vez de deixar parecer completa.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "gsuite"))

import ledger  # noqa: E402

FONTE = "wise"
CONTA_LEDGER = "wise"
RAW = ROOT / "_raw" / "financas" / FONTE
NORM = ROOT / "_normalized" / "financas" / FONTE
NDJSON = NORM / "transferencias.ndjson"
CAMBIO = NORM / "cambio.json"

# Centavo. As duas moedas do CSV vêm com casas decimais completas, e a soma de
# controle é exata — não há truncamento como no `LEDGERBAL` do cartão.
TOLERANCIA = 0.01


def num(txt: str) -> float:
    txt = (txt or "").strip()
    return float(txt) if txt else 0.0


def ler_csv(caminho: Path) -> list[dict]:
    """Uma linha por transferência, já com os campos que interessam."""
    with caminho.open(newline="", encoding="utf-8") as fh:
        brutas = list(csv.DictReader(fh))

    saida = []
    for b in brutas:
        concluida = (b.get("Concluída em") or b.get("Criada em") or "").strip()
        if not concluida:
            continue
        saida.append({
            "id": b["Número da transferência"].strip(),
            "situacao": b["Situação"].strip(),
            "direcao": b["Direção"].strip(),
            "data": concluida[:10],
            "hora": concluida[11:19],
            # O nome da coluna diz "tarifas inclusas" e o número é **líquido**:
            # em 09/09/2026 origem 9.899,02 € + tarifa 100,98 € = os 10.000 €
            # que saíram do saldo, e 9.899,02 × 5,93317 dá exatamente o destino.
            # Somar a tarifa de novo contaria 1% a mais em toda travessia.
            "valor_origem": num(b["Valor de origem (tarifas inclusas)"]),
            "moeda_origem": b["Moeda de origem"].strip(),
            "valor_destino": num(b["Valor de destino (tarifas inclusas)"]),
            "moeda_destino": b["Moeda de destino"].strip(),
            "tarifa": num(b["Valor da tarifa de origem"]),
            "moeda_tarifa": b["Moeda da tarifa de origem"].strip(),
            "taxa": num(b["Taxa de câmbio"]),
            "referencia": (b.get("Referência") or "").strip(),
            "categoria_wise": (b.get("Categoria") or "").strip(),
        })
    saida.sort(key=lambda x: (x["data"], x["hora"]))
    return saida


def conversoes(linhas: list[dict]) -> list[dict]:
    """Só os `NEUTRAL` de moeda cruzada — onde a taxa existe de verdade.

    Um `NEUTRAL` de mesma moeda seria movimento interno de saldo; um `IN`/`OUT`
    traz `taxa = 1.0`, que não é câmbio, é ausência dele. Tratar esses 1.0 como
    cotação encheria a série de taxas falsas.
    """
    out = []
    for x in linhas:
        if x["direcao"] != "NEUTRAL" or x["situacao"] != "COMPLETED":
            continue
        if x["moeda_origem"] == x["moeda_destino"]:
            continue
        bruto = x["valor_origem"] + x["tarifa"]
        out.append({
            "data": x["data"],
            "de": x["moeda_origem"], "para": x["moeda_destino"],
            "taxa": round(x["taxa"], 6),
            # A efetiva é o que ele de fato recebeu por unidade debitada, tarifa
            # dentro. É a taxa honesta para converter gasto; a nominal é a
            # cotação, e as duas diferem por volta de 1%.
            "taxa_efetiva": round(x["valor_destino"] / bruto, 6) if bruto else 0.0,
            "origem": x["valor_origem"], "destino": x["valor_destino"],
            "tarifa": x["tarifa"], "debitado": round(bruto, 2),
            "id": x["id"],
        })
    return out


def saldos(linhas: list[dict]) -> dict[str, float]:
    """Saldo reconstruído por moeda, a partir dos três tipos de evento."""
    saldo: dict[str, float] = {}
    for x in linhas:
        if x["situacao"] != "COMPLETED":
            continue
        if x["direcao"] == "IN":
            saldo[x["moeda_destino"]] = saldo.get(x["moeda_destino"], 0.0) + x["valor_destino"]
        elif x["direcao"] == "OUT":
            saldo[x["moeda_origem"]] = saldo.get(x["moeda_origem"], 0.0) - x["valor_origem"]
        else:  # NEUTRAL — debita origem com tarifa, credita destino
            saldo[x["moeda_origem"]] = saldo.get(x["moeda_origem"], 0.0) - x["valor_origem"] - x["tarifa"]
            saldo[x["moeda_destino"]] = saldo.get(x["moeda_destino"], 0.0) + x["valor_destino"]
    return {m: round(v, 2) for m, v in saldo.items()}


def para_ledger(linhas: list[dict]) -> list[dict]:
    """Lançamentos na visão da conta Wise, uma moeda por linha.

    A conversão vira **duas** linhas — a saída em euro e a entrada em real —
    porque é isso que ela é do ponto de vista do saldo, e porque o ledger tem uma
    moeda por lançamento. Mantê-la como uma linha só obrigaria a coluna `valor` a
    significar coisas diferentes conforme a moeda.
    """
    out = []
    for x in linhas:
        if x["situacao"] != "COMPLETED":
            continue
        ref = x["referencia"] or x["categoria_wise"] or "Wise"
        if x["direcao"] == "IN":
            out.append({"data": x["data"], "valor": x["valor_destino"],
                        "moeda": x["moeda_destino"],
                        "descricao": f"Wise — entrada ({ref})", "id": x["id"]})
        elif x["direcao"] == "OUT":
            out.append({"data": x["data"], "valor": -x["valor_origem"],
                        "moeda": x["moeda_origem"],
                        "descricao": f"Wise — saída ({ref})", "id": x["id"]})
        else:
            out.append({"data": x["data"], "valor": -(x["valor_origem"] + x["tarifa"]),
                        "moeda": x["moeda_origem"],
                        "descricao": (f"Wise — conversão {x['moeda_origem']}→{x['moeda_destino']} "
                                      f"a {x['taxa']:.4f} (tarifa {x['tarifa']:.2f})"),
                        "id": x["id"]})
            out.append({"data": x["data"], "valor": x["valor_destino"],
                        "moeda": x["moeda_destino"],
                        "descricao": (f"Wise — conversão {x['moeda_origem']}→{x['moeda_destino']} "
                                      f"a {x['taxa']:.4f}"),
                        "id": x["id"]})
    return out


def arquivos_raw() -> list[Path]:
    return sorted(RAW.glob("*.csv"))


def carregar() -> list[dict]:
    linhas = []
    for caminho in arquivos_raw():
        linhas.extend(ler_csv(caminho))
    # Reenvio do mesmo export gera arquivo novo em `_raw/` quando o conteúdo
    # muda; o número da transferência é o que impede a linha de contar duas vezes.
    vistos, unicas = set(), []
    for x in sorted(linhas, key=lambda y: (y["data"], y["hora"])):
        if x["id"] in vistos:
            continue
        vistos.add(x["id"])
        unicas.append(x)
    return unicas


# --- comandos -----------------------------------------------------------------


def cmd_normalizar(args) -> int:
    linhas = carregar()
    if not linhas:
        print(f"nada em {RAW} — ingira o CSV com "
              f"'ingest.py add <arquivo> --tipo extrato-conta --fonte wise'", file=sys.stderr)
        return 1
    NORM.mkdir(parents=True, exist_ok=True)
    with NDJSON.open("w", encoding="utf-8") as fh:
        for x in linhas:
            fh.write(json.dumps(x, ensure_ascii=False) + "\n")
    conv = conversoes(linhas)
    CAMBIO.write_text(json.dumps({
        "par": "EUR/BRL",
        "fonte": "Wise — coluna 'Taxa de câmbio' das conversões concluídas",
        "conversoes": conv,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(linhas)} transferência(s) → {NDJSON.relative_to(ROOT)}")
    print(f"{len(conv)} conversão(ões) → {CAMBIO.relative_to(ROOT)}")
    return 0


def cmd_verificar(args) -> int:
    linhas = carregar()
    if not linhas:
        print("nada normalizado.", file=sys.stderr)
        return 1
    problemas = []

    conv = conversoes(linhas)
    for c in conv:
        esperado = c["origem"] * c["taxa"]
        if abs(esperado - c["destino"]) > TOLERANCIA:
            problemas.append(f"{c['data']}: origem × taxa = {esperado:.2f}, "
                             f"destino = {c['destino']:.2f}")

    s = saldos(linhas)
    print(f"{len(linhas)} transferência(s) · {linhas[0]['data']} → {linhas[-1]['data']}")
    print(f"{len(conv)} conversão(ões) de moeda cruzada")
    for c in conv:
        print(f"  {c['data']}  {c['origem']:>10.2f} {c['de']} → {c['destino']:>10.2f} "
              f"{c['para']}   nominal {c['taxa']:.5f}   efetiva {c['taxa_efetiva']:.5f}")
    print("\nsaldo reconstruído:")
    for moeda, v in sorted(s.items()):
        print(f"  {moeda}  {v:>12.2f}")
    print("  (confira no app — o CSV não declara saldo)")

    cancel = [x for x in linhas if x["situacao"] != "COMPLETED"]
    if cancel:
        print(f"\n{len(cancel)} não concluída(s), fora de toda soma:")
        for x in cancel:
            print(f"  {x['data']}  {x['situacao']}  {x['valor_origem']:.2f} {x['moeda_origem']}")

    # A cobertura é a ressalva que mais engana: o arquivo fecha em si mesmo e
    # mesmo assim conta só parte da história.
    print(f"\ncobertura: {linhas[0]['data']} em diante. A N26 tem saída para conta "
          f"própria desde 2025-02 — se houve travessia antes, este export não a traz.")

    if problemas:
        print(f"\n✘ {len(problemas)} divergência(s):", file=sys.stderr)
        for p in problemas:
            print(f"  {p}", file=sys.stderr)
        return 1
    print("\n✔ toda conversão fecha: origem × taxa = destino")
    return 0


def cmd_ledger(args) -> int:
    linhas = carregar()
    if not linhas:
        print("nada normalizado.", file=sys.stderr)
        return 1
    lancamentos = para_ledger(linhas)

    regras = ledger.carregar_regras()
    existentes = {str(l["hash"]) for l in ledger.linhas_de("transacoes")}
    agora = datetime.now().astimezone().isoformat(timespec="seconds")

    novas, repetidas = [], 0
    ocorrencias: dict[tuple, int] = {}
    for x in lancamentos:
        valor = round(x["valor"], 2)
        norm = ledger.normalizar_descricao(x["descricao"])
        base = (x["data"], valor, norm)
        ocorrencias[base] = ocorrencias.get(base, 0) + 1
        chave = ledger.hash_transacao(CONTA_LEDGER, x["data"], valor, norm, ocorrencias[base])
        if chave in existentes:
            repetidas += 1
            continue
        existentes.add(chave)
        categoria, subcategoria = ledger.categorizar(norm, regras)
        novas.append([ledger.hash_como_texto(chave), x["data"], x["data"][:7],
                      CONTA_LEDGER, x["descricao"], norm, valor, x["moeda"],
                      categoria, subcategoria, "", f"fin-2026-09-completo-{FONTE}", agora])

    sem_cat = sum(1 for l in novas if not l[8])
    if args.simular:
        print(f"SIMULAÇÃO — {len(novas)} nova(s), {repetidas} já no ledger, "
              f"{sem_cat} sem categoria.")
        for l in novas[:10]:
            print(f"  {l[1]}  {l[6]:>12.2f} {l[7]}  {l[4][:60]}")
        if len(novas) > 10:
            print(f"  … mais {len(novas) - 10}")
        return 0

    if novas:
        for i in range(0, len(novas), 500):
            ledger.sheets().append(ledger.LEDGER_ID, "transacoes!A:M", novas[i:i + 500])
        print(f"{len(novas)} lançamento(s) inseridos · {repetidas} repetido(s)")
        if sem_cat:
            print(f"  ! {sem_cat} sem categoria — acrescente regra na aba 'categorias'")
    else:
        print(f"nada novo — {repetidas} já estavam no ledger")
    return 0


# O export da Wise se reconhece pelo cabeçalho, não pelo nome: o app manda
# `Histórico de Transações.csv`, `statement_….csv` ou o que o idioma da conta mandar.
CABECALHO_WISE = ("Número da transferência", "Situação", "Direção")


def _e_export_wise(caminho: Path) -> bool:
    try:
        with caminho.open(encoding="utf-8-sig", newline="") as fh:
            primeira = next(csv.reader(fh), [])
    except (OSError, UnicodeDecodeError, StopIteration):
        return False
    return tuple(c.strip() for c in primeira[:3]) == CABECALHO_WISE


def cmd_colher(args) -> int:
    """O CSV que o agente baixou pelo MCP (anexo do Gmail ou arquivo do Drive) → `_raw/`.

    A Wise não manda extrato sozinha: ele exporta do app e o arquivo chega por
    e-mail ou pelo Drive. O agente baixa (`Gmail__download_gmail_attachment` ou
    `Google_Drive__download_file_content`); o harness grava em disco; aqui o
    arquivo é reconhecido pelo cabeçalho, ingerido e normalizado. Reenvio do mesmo
    export é recusado pelo sha256; export novo que cobre o anterior entra ao lado,
    e o número da transferência impede a linha de contar duas vezes.
    """
    import shutil
    from datetime import date

    import anexos_mcp
    import ingest

    candidatos = [Path(a) for a in (args.arquivo or [])]
    candidatos += [a.caminho for a in anexos_mcp.anexos(args.transcript)
                   if a.nome.lower().endswith(".csv") and a.integro]
    candidatos += [a.caminho for a in anexos_mcp.downloads_drive(args.transcript)
                   if a.integro]
    exports = [c for c in candidatos if c.exists() and _e_export_wise(c)]
    if not exports:
        return falhar_wise("nenhum export da Wise no transcript nem em --arquivo — baixe o CSV "
                           "pelo Gmail ou pelo Drive antes")
    novos = repetidos = falhas = 0
    periodo = f"{date.today():%Y-%m}-completo"
    for origem in exports:
        temporario = ROOT / "_raw" / "_inbox" / f"wise-{origem.stem}.csv"
        temporario.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origem, temporario)
        codigo = ingest.cmd_add(argparse.Namespace(
            arquivo=str(temporario), tipo="extrato-conta", fonte=FONTE, periodo=periodo,
            data=None, slug=None, nota=None, copiar=False, forcar=False, json=False))
        temporario.unlink(missing_ok=True)
        if codigo == 3:
            repetidos += 1
        elif codigo != 0:
            falhas += 1
        else:
            novos += 1
    print(f"exports da Wise: {novos} novo(s), {repetidos} repetido(s) (mesmo sha256), "
          f"{falhas} falha(s)")
    if falhas:
        return 1
    return cmd_normalizar(args) if novos else 0


def falhar_wise(mensagem: str, codigo: int = 2) -> int:
    print(f"erro: {mensagem}", file=sys.stderr)
    return codigo


def main() -> int:
    p = argparse.ArgumentParser(description="Extrato da Wise — o meio do corredor.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("normalizar", help="_raw/ → _normalized/, incluindo a série de câmbio")
    sub.add_parser("verificar", help="conferências, sem rede")
    lg = sub.add_parser("ledger", help="publica na aba transacoes")
    lg.add_argument("--simular", action="store_true")
    co = sub.add_parser("colher", help="cloud: CSV baixado pelo MCP (Gmail ou Drive) → _raw/")
    co.add_argument("--transcript", help="um transcript só (padrão: todos)")
    co.add_argument("--arquivo", action="append", help="CSV já em disco (repetível)")
    args = p.parse_args()
    return {"normalizar": cmd_normalizar, "verificar": cmd_verificar,
            "ledger": cmd_ledger, "colher": cmd_colher}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
