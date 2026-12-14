#!/usr/bin/env python3
"""Extratos mensais da conta Nubank — do e-mail ao ledger.

O Nubank manda o extrato do mês em **três formatos no mesmo e-mail**, e os três
são fontes independentes do mesmo fato:

| Anexo | O que traz | Papel |
|---|---|---|
| `.csv` | `Data,Valor,Identificador,Descrição` | o dado — é ele que vira `transacoes` |
| `.ofx` | `<STMTTRN>` + `<LEDGERBAL>` | contagem e **saldo final declarado pelo banco** |
| `.pdf` | saldo inicial, entradas, saídas, saldo final | o cabeçalho do extrato, legível por humano |

Guardar um só e descartar os outros seria jogar fora a conferência de graça. A
Fase 10.2 fechou o N26 com um saldo digitado à mão do app, porque o CSV da N26
não traz saldo nenhum; aqui o banco declara o saldo no próprio arquivo, e a
soma de controle deixa de depender de alguém lembrar de conferir.

**Quatro testemunhas por mês**, e cada uma pega um defeito diferente:

1. `n_csv == n_ofx` — anexo truncado ou parse comendo linha;
2. `soma(csv) + rendimento == saldo_final − saldo_inicial` (PDF) — lançamento
   perdido;
3. `saldo_final(PDF) == LEDGERBAL(OFX)` — mês trocado no casamento e-mail↔anexo;
4. `saldo_final(mês N−1) == saldo_inicial(mês N)` — **lacuna de mês**, que é a
   única falha que nenhuma conferência dentro de um mês consegue enxergar.

A quarta é a que justifica o resto. Um mês ausente não produz erro em lugar
nenhum: produz um ano que fecha, com um buraco no meio.

O `+ rendimento` da segunda não é detalhe de arredondamento: **o CSV do Nubank
não é o fluxo completo da conta.** A remuneração do saldo entra no balanço e não
aparece como lançamento em nenhum dos três anexos — em 15 dos 27 meses medidos, a
soma fica exatamente o rendimento abaixo do movimento declarado. Ver
`csv_para_ledger`, que é onde isso vira linha.

Três camadas, as de sempre:

- `_raw/financas/nubank/YYYY-MM.{csv,ofx,pdf}` — os anexos como vieram;
- `_normalized/financas/nubank/extratos.ndjson` — um objeto por mês;
- abas `transacoes` e `saldos` do ledger — o dado consultável.

Valores em real, sempre. Nenhuma conversão — a conta é brasileira e o ledger
guarda a moeda por lançamento.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from calendar import monthrange
from datetime import date, datetime
from pathlib import Path

from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "gsuite"))

REMETENTE = "todomundo@nubank.com.br"
ASSUNTO_EXTRATO = "Extrato da sua conta do Nubank"
FONTE = "nubank"
CONTA_LEDGER = "nubank"
MOEDA = "BRL"
NORMALIZADO = ROOT / "_normalized" / "financas" / FONTE / "extratos.ndjson"
RAW = ROOT / "_raw" / "financas" / FONTE

FORMATOS = ("csv", "ofx", "pdf")

# `NU_8647428831_01JUN2024_30JUN2024.csv` — o nome do anexo carrega conta e
# período. É fonte melhor que o corpo do e-mail: o corpo é prosa gerada por
# template ("extrato de junho de 2024"), o nome é o que o gerador do arquivo
# escreveu. Quando as duas discordam, a do arquivo vence.
ANEXO = re.compile(
    r"^NU_(?P<conta>\d+)_"
    r"(?P<d1>\d{2})(?P<m1>[A-Z]{3})(?P<a1>\d{4})_"
    r"(?P<d2>\d{2})(?P<m2>[A-Z]{3})(?P<a2>\d{4})"
    r"\.(?P<ext>csv|ofx|pdf)$",
    re.IGNORECASE,
)

MESES = {"JAN": 1, "FEV": 2, "MAR": 3, "ABR": 4, "MAI": 5, "JUN": 6,
         "JUL": 7, "AGO": 8, "SET": 9, "OUT": 10, "NOV": 11, "DEZ": 12}

# Rótulos do cabeçalho do PDF, na ordem em que o gerador os emite. Os valores
# vêm depois, em bloco, na mesma ordem — parear por posição é o que sobrevive a
# um mês sem rendimento, em que o rótulo pode não aparecer.
ROTULOS_PDF = ("Saldo inicial", "Rendimento líquido",
               "Total de entradas", "Total de saídas", "Saldo final do período")
CAMPO_PDF = {"Saldo inicial": "saldo_inicial", "Rendimento líquido": "rendimento",
             "Total de entradas": "entradas", "Total de saídas": "saidas",
             "Saldo final do período": "saldo_final"}
NUMERO_PDF = re.compile(r"^[+-]?\d{1,3}(?:\.\d{3})*,\d{2}$")

TOLERANCIA = 0.01


def rel(caminho: Path) -> str:
    """Caminho relativo à raiz do repo — absoluto se estiver fora dela.

    `_raw/` está sempre dentro; um arquivo de fora só aparece em teste, e
    estourar ali seria o parser falhando por um motivo que não é o do teste.
    """
    resolvido = caminho.resolve()
    try:
        return resolvido.relative_to(ROOT).as_posix()
    except ValueError:
        return resolvido.as_posix()


def real(texto: str) -> float:
    """`118.197,89` → 118197.89. Formato brasileiro, que é o do extrato."""
    return round(float(texto.strip().replace(".", "").replace(",", ".")), 2)


def moeda(valor: float) -> str:
    """`4863.89` → `4.863,89`."""
    inteiro, _, decimal = f"{valor:,.2f}".partition(".")
    return f"{inteiro.replace(',', '.')},{decimal}"


def mes_seguinte(periodo: str) -> str:
    ano, mes = int(periodo[:4]), int(periodo[5:7])
    return f"{ano + (mes == 12)}-{(mes % 12) + 1:02d}"


def mes_anterior(periodo: str) -> str:
    ano, mes = int(periodo[:4]), int(periodo[5:7])
    return f"{ano - (mes == 1)}-{(mes - 2) % 12 + 1:02d}"


def periodo_de_anexo(nome: str) -> dict | None:
    """Conta, início e fim, tirados do nome do anexo."""
    achado = ANEXO.match(nome.strip())
    if not achado:
        return None
    grupos = achado.groupdict()
    try:
        inicio = date(int(grupos["a1"]), MESES[grupos["m1"].upper()], int(grupos["d1"]))
        fim = date(int(grupos["a2"]), MESES[grupos["m2"].upper()], int(grupos["d2"]))
    except (KeyError, ValueError):
        return None
    return {"conta": grupos["conta"], "ext": grupos["ext"].lower(),
            "inicio": inicio.isoformat(), "fim": fim.isoformat(),
            "periodo": inicio.strftime("%Y-%m")}


# --- parsers ------------------------------------------------------------------


def parse_csv(caminho: Path) -> dict:
    """As transações. É este arquivo que vira linha em `transacoes`."""
    with caminho.open(newline="", encoding="utf-8") as fh:
        linhas = list(csv.DictReader(fh))
    transacoes = []
    for linha in linhas:
        valor = float(str(linha["Valor"]).strip())
        transacoes.append({
            "data": datetime.strptime(linha["Data"].strip(), "%d/%m/%Y").date().isoformat(),
            "valor": round(valor, 2),
            "identificador": (linha.get("Identificador") or "").strip(),
            "descricao": " ".join((linha.get("Descrição") or "").split()),
        })
    entradas = round(sum(t["valor"] for t in transacoes if t["valor"] > 0), 2)
    saidas = round(sum(t["valor"] for t in transacoes if t["valor"] < 0), 2)
    return {"n": len(transacoes), "entradas": entradas, "saidas": saidas,
            "soma": round(entradas + saidas, 2), "transacoes": transacoes}


def parse_ofx(caminho: Path) -> dict:
    """Contagem de lançamentos e o saldo final que o banco declara.

    O OFX é SGML, não XML — tag sem fechamento é legal nele, e um parser de XML
    engasga. Como só se quer `<LEDGERBAL>` e a contagem de `<STMTTRN>`, regex
    sobre o texto é suficiente e não traz dependência nova.
    """
    texto = caminho.read_text(encoding="utf-8", errors="replace")
    saldo = re.search(r"<LEDGERBAL>.*?<BALAMT>\s*([-\d.]+)", texto, re.DOTALL)
    data_saldo = re.search(r"<LEDGERBAL>.*?<DTASOF>\s*(\d{8})", texto, re.DOTALL)
    valores = [round(float(v), 2) for v in re.findall(r"<TRNAMT>\s*([-\d.]+)", texto)]
    return {
        "n": texto.count("<STMTTRN>"),
        "saldo_final": round(float(saldo.group(1)), 2) if saldo else None,
        "saldo_em": (datetime.strptime(data_saldo.group(1), "%Y%m%d").date().isoformat()
                     if data_saldo else None),
        "soma": round(sum(valores), 2),
    }


def parse_pdf(caminho: Path) -> dict:
    """Só o cabeçalho: saldo inicial, rendimento, entradas, saídas, saldo final.

    A tabela de movimentações do PDF **não** é parseada, de propósito. O layout
    é de duas colunas e a extração de texto embaralha entrada com saída — medido:
    em junho/2024 o bloco `24 JUN 2024 Total de entradas` vem seguido de três
    compras, que são saídas. Parsear isso daria um número plausível e errado,
    quando o CSV ao lado já traz a mesma informação sem ambiguidade.
    """
    from pypdf import PdfReader

    texto = PdfReader(str(caminho)).pages[0].extract_text() or ""
    linhas = [l.strip() for l in texto.splitlines()]

    rotulos = [l for l in linhas if l in ROTULOS_PDF]
    # O primeiro `Saldo final do período` é o destaque do topo (`R$ 91.201,28`),
    # não faz parte do bloco de rótulos. O bloco começa em `Saldo inicial`.
    try:
        inicio_rotulos = linhas.index("Saldo inicial")
    except ValueError:
        return {}
    ordem, posicao = [], inicio_rotulos
    while posicao < len(linhas) and linhas[posicao] in ROTULOS_PDF:
        ordem.append(linhas[posicao])
        posicao += 1

    valores = []
    while posicao < len(linhas) and len(valores) < len(ordem):
        if NUMERO_PDF.match(linhas[posicao]):
            valores.append(real(linhas[posicao]))
        elif linhas[posicao]:
            break
        posicao += 1
    if len(valores) != len(ordem):
        return {}

    saida = {CAMPO_PDF[rotulo]: valor for rotulo, valor in zip(ordem, valores)}
    conta = re.search(r"^(\d{6,})-(\d)$", "\n".join(linhas), re.MULTILINE)
    if conta:
        saida["conta"] = conta.group(0)
    return saida


# --- conferência ---------------------------------------------------------------


def conferir(extrato: dict) -> dict:
    """As três conferências que cabem dentro de um mês.

    A quarta — encadeamento entre meses — é de `encadear`, porque precisa do
    mês anterior e portanto não é propriedade de um extrato isolado.
    """
    checagens = {}
    csv_info, ofx, pdf = extrato["csv"], extrato["ofx"], extrato.get("pdf") or {}

    checagens["contagem"] = csv_info["n"] == ofx["n"]
    if pdf.get("saldo_final") is not None and pdf.get("saldo_inicial") is not None:
        movimento = round(pdf["saldo_final"] - pdf["saldo_inicial"], 2)
        # O rendimento entra no saldo e **não** aparece como lançamento — nem no
        # CSV, nem no OFX. Ver `RENDIMENTO` mais abaixo: é por isso que ele vira
        # linha sintética no ledger.
        rendimento = pdf.get("rendimento") or 0.0
        checagens["movimento"] = abs(csv_info["soma"] + rendimento - movimento) < TOLERANCIA
    if pdf.get("saldo_final") is not None and ofx.get("saldo_final") is not None:
        checagens["saldo"] = abs(pdf["saldo_final"] - ofx["saldo_final"]) < TOLERANCIA
    extrato["checagens"] = checagens
    extrato["confere"] = all(checagens.values()) and len(checagens) == 3
    return extrato


def encadear(extratos: list[dict]) -> list[str]:
    """Saldo final de um mês contra saldo inicial do seguinte.

    É o detector de lacuna. Mês ausente não produz erro em lugar nenhum: o mês
    anterior fecha, o seguinte fecha, e o ano tem um buraco que só aparece aqui.
    """
    problemas = []
    ordenados = sorted(extratos, key=lambda e: e["periodo"])
    for anterior, atual in zip(ordenados, ordenados[1:]):
        esperado = mes_seguinte(anterior["periodo"])
        if atual["periodo"] != esperado:
            problemas.append(
                f"lacuna: depois de {anterior['periodo']} vem {atual['periodo']} "
                f"— falta(m) mês(es) a partir de {esperado}")
            continue
        fim = anterior.get("saldo_final")
        comeco = atual.get("saldo_inicial")
        if fim is None or comeco is None:
            continue
        if abs(fim - comeco) >= TOLERANCIA:
            problemas.append(
                f"{anterior['periodo']}→{atual['periodo']}: fecha em {moeda(fim)} "
                f"e abre em {moeda(comeco)} (diferença {moeda(comeco - fim)})")
    return problemas


# --- normalizado ---------------------------------------------------------------


def carregar() -> dict[str, dict]:
    if not NORMALIZADO.exists():
        return {}
    saida = {}
    for linha in NORMALIZADO.read_text(encoding="utf-8").splitlines():
        if linha.strip():
            obj = json.loads(linha)
            saida[obj["periodo"]] = obj
    return saida


def gravar(extratos: list[dict]) -> None:
    NORMALIZADO.parent.mkdir(parents=True, exist_ok=True)
    with NORMALIZADO.open("w", encoding="utf-8") as fh:
        for extrato in sorted(extratos, key=lambda e: e["periodo"]):
            enxuto = {k: v for k, v in extrato.items() if k != "transacoes"}
            enxuto["csv"] = {k: v for k, v in extrato["csv"].items() if k != "transacoes"}
            fh.write(json.dumps(enxuto, ensure_ascii=False, sort_keys=True) + "\n")


def montar(periodo: str, arquivos: dict[str, Path], extra: dict) -> dict:
    """Lê os três anexos de um período e devolve o extrato conferido."""
    extrato = {"periodo": periodo, "arquivos": {}}
    extrato.update(extra)
    for ext, caminho in arquivos.items():
        extrato["arquivos"][ext] = rel(caminho)
    extrato["csv"] = parse_csv(arquivos["csv"])
    extrato["ofx"] = parse_ofx(arquivos["ofx"]) if "ofx" in arquivos else {"n": None}
    extrato["pdf"] = parse_pdf(arquivos["pdf"]) if "pdf" in arquivos else {}
    for campo in ("saldo_inicial", "saldo_final", "rendimento"):
        if extrato["pdf"].get(campo) is not None:
            extrato[campo] = extrato["pdf"][campo]
    if extrato.get("saldo_final") is None:
        extrato["saldo_final"] = extrato["ofx"].get("saldo_final")
    # O fim do período vem do `DTASOF` do OFX — é a data que o banco carimbou no
    # saldo. O último dia do mês seria chute: no mês corrente o extrato é
    # parcial, e a linha de rendimento cairia numa data que ainda não aconteceu.
    fim = extrato["ofx"].get("saldo_em")
    if not fim:
        ultimo = monthrange(int(periodo[:4]), int(periodo[5:7]))[1]
        fim = f"{periodo}-{ultimo:02d}"
    extrato["inicio"] = f"{periodo}-01"
    extrato["fim"] = fim
    extrato["n_transacoes"] = extrato["csv"]["n"]
    extrato["entradas"] = extrato["csv"]["entradas"]
    extrato["saidas"] = extrato["csv"]["saidas"]
    extrato["movimento"] = extrato["csv"]["soma"]
    return conferir(extrato)


def arquivos_em_raw() -> dict[str, dict[str, Path]]:
    """Os anexos já ingeridos, por período. `2026-08.csv` → `{'2026-08': {...}}`.

    **O nome canônico ganha do sufixado.** Quando o banco reenvia o mesmo mês, o
    CSV volta byte a byte igual e o dedup por sha256 o recusa — mas o OFX e o PDF
    carregam a data de geração ("Extrato gerado dia …"), então o sha muda e o
    `ingest` grava `2024-10-7399383c.ofx` ao lado de `2024-10.ofx`. O conteúdo
    financeiro é o mesmo; o que não pode é a escolha entre os dois depender da
    ordem alfabética, que é como estava funcionando por acidente.
    """
    indice: dict[str, dict[str, Path]] = {}
    for caminho in sorted(RAW.glob("*.*")):
        achado = re.match(r"^(\d{4}-\d{2})(?P<sufixo>-[0-9a-f]{8})?$", caminho.stem)
        ext = caminho.suffix.lstrip(".").lower()
        if not achado or ext not in FORMATOS:
            continue
        atual = indice.setdefault(achado.group(1), {}).get(ext)
        if atual is not None and achado.group("sufixo"):
            continue
        indice[achado.group(1)][ext] = caminho
    return indice


# --- sync ----------------------------------------------------------------------


class ns:
    """Espelha o namespace do argparse de outro script, sem linha de comando."""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


def com_retentativa(funcao, *args, tentativas: int = 6, **kwargs):
    """Backoff exponencial para o rate limit do Gmail.

    Coletar 27 meses são ~110 chamadas em rajada, e a API devolve
    `403 rateLimitExceeded` — medido — bem antes do teto documentado de unidades
    por minuto. Sem espera, a coleta histórica falha no meio e deixa `_raw/` pela
    metade; e como o `sync` é idempotente, a tentativa seguinte falharia no mesmo
    ponto. A espera vai até ~2 min, que é a janela do limite.
    """
    import time

    for tentativa in range(tentativas):
        try:
            return funcao(*args, **kwargs)
        except Exception as erro:  # noqa: BLE001 — a lib do Google não exporta um tipo útil aqui
            texto = str(erro)
            transitorio = any(m in texto for m in (
                "rateLimitExceeded", "userRateLimitExceeded", "Quota exceeded",
                "backendError", "internalError", "429", "503"))
            if not transitorio or tentativa == tentativas - 1:
                raise
            espera = min(2 ** tentativa * 5, 120)
            print(f"    … rate limit, aguardando {espera}s")
            time.sleep(espera)


def ingest_args(**kwargs) -> ns:
    padrao = dict(json=False, copiar=False, forcar=False, nota=None, slug=None,
                  periodo=None, data=None)
    padrao.update(kwargs)
    return ns(**padrao)


def cmd_sync(args) -> int:
    import gmail
    import ingest

    if getattr(args, "se_pendente", False) and not meses_pendentes():
        cobertos = carregar()
        print(f"nada a coletar — coberto até {max(cobertos) if cobertos else '—'}")
        return 0

    existentes = arquivos_em_raw()
    print(f"períodos já em _raw/: {len(existentes)}")

    mensagens = com_retentativa(
        gmail.search, f'from:{REMETENTE} subject:"{ASSUNTO_EXTRATO}"', 0)
    print(f"e-mails de extrato: {len(mensagens)}")

    emails_por_periodo: dict[str, str] = {}
    baixados = pulados = falhos = 0
    for mensagem in mensagens:
        try:
            listagem = com_retentativa(gmail.attachments, mensagem["id"])
        except Exception as erro:  # noqa: BLE001 — um e-mail ruim não derruba a coleta
            print(f"  ! {mensagem['id']}: {erro}")
            falhos += 1
            continue

        for anexo in listagem["anexos"]:
            info = periodo_de_anexo(anexo["nome"])
            if not info:
                continue
            periodo = info["periodo"]
            emails_por_periodo.setdefault(periodo, mensagem["id"])
            if info["ext"] in existentes.get(periodo, {}) and not args.reingerir:
                pulados += 1
                continue

            temporario = ROOT / "_raw" / "_inbox" / anexo["nome"]
            try:
                com_retentativa(gmail.download_attachment,
                                mensagem["id"], str(temporario),
                                attachment_id=anexo["attachment_id"],
                                nome=anexo["nome"])
            except Exception as erro:  # noqa: BLE001
                print(f"  ! {periodo}.{info['ext']}: {erro}")
                falhos += 1
                continue

            # O mesmo extrato reenviado pelo banco tem o mesmo sha256 e é
            # recusado pelo `ingest` — daí o código 3 não ser falha aqui.
            codigo = ingest.cmd_add(ingest_args(
                arquivo=str(temporario), tipo="extrato-conta", fonte=FONTE,
                periodo=periodo, slug=f"{FONTE}-{info['ext']}"))
            temporario.unlink(missing_ok=True)
            if codigo == 3:
                pulados += 1
            elif codigo != 0:
                falhos += 1
            else:
                baixados += 1

    print(f"\nbaixados {baixados} · já existiam {pulados} · falhas {falhos}")
    return _renormalizar_conta(emails_por_periodo)


def _renormalizar_conta(emails_por_periodo: dict[str, str]) -> int:
    """`_raw/` → `extratos.ndjson`, inteiro. Comum ao `sync` (Mac) e ao `colher` (cloud)."""
    import ingest

    existentes = arquivos_em_raw()
    anteriores = carregar()
    por_arquivo = {doc["arquivo"]: ident for ident, doc in ingest.estado().items()}
    extratos = []
    for periodo, arquivos in sorted(existentes.items()):
        if "csv" not in arquivos:
            print(f"  ! {periodo}: sem CSV em _raw/ — só o CSV vira transação")
            continue
        extra = {"email_id": emails_por_periodo.get(periodo)
                             or (anteriores.get(periodo) or {}).get("email_id"),
                 "fonte_id": por_arquivo.get(rel(arquivos["csv"]))}
        extratos.append(montar(periodo, arquivos, extra))

    gravar(extratos)
    print(f"{len(extratos)} extrato(s) em {NORMALIZADO.relative_to(ROOT)}")
    return relatorio(extratos)


# --- verificar -----------------------------------------------------------------


def relatorio(extratos: list[dict]) -> int:
    if not extratos:
        print("nada normalizado — rode 'nubank.py sync'")
        return 1

    ordenados = sorted(extratos, key=lambda e: e["periodo"])
    ruins = [e for e in ordenados if not e["confere"]]
    lacunas = encadear(ordenados)

    print(f"\nperíodo coberto: {ordenados[0]['periodo']} … {ordenados[-1]['periodo']}"
          f"  ({len(ordenados)} mês(es))")
    print(f"transações: {sum(e['n_transacoes'] for e in ordenados)}")
    primeiro = ordenados[0].get("saldo_inicial")
    if primeiro is not None:
        print(f"saldo inicial em {ordenados[0]['periodo']}: R$ {moeda(primeiro)}"
              + ("  — a cobertura começa do zero, então o acumulado fecha"
                 if abs(primeiro) < TOLERANCIA else
                 "  ! não é zero: o acumulado do ledger não vai fechar sozinho"))
    ultimo = ordenados[-1].get("saldo_final")
    if ultimo is not None:
        print(f"saldo final em {ordenados[-1]['periodo']}: R$ {moeda(ultimo)}")

    for extrato in ruins:
        falhas = [k for k, v in extrato["checagens"].items() if not v]
        ausentes = [k for k in ("contagem", "movimento", "saldo")
                    if k not in extrato["checagens"]]
        print(f"  ✘ {extrato['periodo']}: "
              + ", ".join(filter(None, [
                  f"não bate em {', '.join(falhas)}" if falhas else "",
                  f"sem conferência de {', '.join(ausentes)}" if ausentes else ""])))
    for problema in lacunas:
        print(f"  ✘ {problema}")

    # Todos os extratos têm de ser da mesma conta. Um extrato de outra conta
    # entraria sem produzir erro nenhum — as somas dele fecham perfeitamente
    # sozinhas — e só apareceria como um degrau de saldo, que é fácil confundir
    # com parse errado. O número está no cabeçalho do PDF; é de graça conferir.
    contas = {e.get("pdf", {}).get("conta") for e in ordenados if e.get("pdf", {}).get("conta")}
    if len(contas) > 1:
        print(f"  ✘ {len(contas)} contas diferentes no mesmo conjunto de extratos")
        lacunas = lacunas + [f"contas misturadas: {', '.join(sorted(contas))}"]

    if ruins or lacunas:
        print(f"\n{len(ruins)} mês(es) com divergência, {len(lacunas)} problema(s) "
              "de encadeamento — nada sobe para o ledger assim")
        return 1
    print("\n✔ as quatro conferências fecham em todos os meses")
    return 0


def cmd_verificar(args) -> int:
    return relatorio(list(carregar().values()))


def cmd_reparse(args) -> int:
    """Reprocessa `_raw/` sem tocar no Gmail. É o que se roda ao mexer no parser."""
    import ingest

    anteriores = carregar()
    por_arquivo = {doc["arquivo"]: ident for ident, doc in ingest.estado().items()}
    extratos = []
    for periodo, arquivos in sorted(arquivos_em_raw().items()):
        if "csv" not in arquivos:
            continue
        anterior = anteriores.get(periodo, {})
        extra = {"email_id": anterior.get("email_id"),
                 "fonte_id": por_arquivo.get(rel(arquivos["csv"]))}
        extratos.append(montar(periodo, arquivos, extra))
    gravar(extratos)
    print(f"{len(extratos)} extrato(s) reprocessado(s)")
    return relatorio(extratos)


# --- ledger --------------------------------------------------------------------


RENDIMENTO = "Rendimento líquido da conta"


def csv_para_ledger(extrato: dict) -> Path:
    """O CSV que sobe para o ledger: o original mais o rendimento do mês.

    **O CSV do Nubank não é o fluxo completo da conta.** Medido nos 27 meses: em
    15 deles a soma dos lançamentos fica exatamente o rendimento líquido abaixo
    do movimento que o próprio extrato declara — a remuneração do saldo entra no
    balanço e não aparece como linha, nem no CSV nem no OFX.

    Importar só o CSV faria o ledger divergir do banco em todo mês remunerado, e
    o `report` se recusaria a rodar para sempre. Pior, seria uma receita real
    dele sumindo do agregado. O rendimento vira então um lançamento sintético no
    último dia do período, gravado em `_normalized/` — que é exatamente a camada
    para dado derivado: `_raw/` continua sendo o anexo como o banco mandou, e o
    diff mostra o que foi acrescentado.
    """
    origem = ROOT / extrato["arquivos"]["csv"]
    rendimento = extrato.get("rendimento") or 0.0
    destino = NORMALIZADO.parent / f"{extrato['periodo']}.csv"
    destino.parent.mkdir(parents=True, exist_ok=True)

    with origem.open(newline="", encoding="utf-8") as fh:
        linhas = list(csv.DictReader(fh))
    campos = ["Data", "Valor", "Identificador", "Descrição"]
    with destino.open("w", newline="", encoding="utf-8") as fh:
        escritor = csv.DictWriter(fh, fieldnames=campos)
        escritor.writeheader()
        for linha in linhas:
            escritor.writerow({campo: linha.get(campo, "") for campo in campos})
        if abs(rendimento) >= TOLERANCIA:
            fim = datetime.strptime(extrato["fim"], "%Y-%m-%d").date()
            escritor.writerow({"Data": fim.strftime("%d/%m/%Y"),
                               "Valor": f"{rendimento:.2f}",
                               "Identificador": f"rendimento-{extrato['periodo']}",
                               "Descrição": RENDIMENTO})
    return destino


def cmd_ledger(args) -> int:
    import ledger

    extratos = sorted(carregar().values(), key=lambda e: e["periodo"])
    if not extratos:
        return falhar("nada normalizado — rode 'nubank.py sync' antes")
    ruins = [e for e in extratos if not e["confere"]]
    lacunas = encadear(extratos)
    if (ruins or lacunas) and not args.ignorar_divergencia:
        return falhar(
            f"{len(ruins)} mês(es) não conferem e {len(lacunas)} problema(s) de "
            "encadeamento. Dado que não fecha não sobe para o ledger — "
            "use --ignorar-divergencia se for deliberado.", 3)

    # Uma leitura de regras, uma da aba `transacoes`, um append. Chamar
    # `ledger.cmd_import` uma vez por mês relia as duas abas a cada volta: 54
    # leituras contra o teto de 60/min do Sheets — medido, estoura — e a aba
    # `transacoes` sendo relida inteira 27 vezes enquanto cresce. As primitivas
    # de hash e categoria continuam sendo as do `ledger`; o que muda é só quem
    # faz o laço.
    regras = ledger.carregar_regras()
    existentes = {str(linha["hash"]) for linha in ledger.linhas_de("transacoes")}
    agora = datetime.now().astimezone().isoformat(timespec="seconds")

    novas, repetidas = [], 0
    for extrato in extratos:
        caminho = csv_para_ledger(extrato)
        rendimento = extrato.get("rendimento") or 0.0
        with caminho.open(newline="", encoding="utf-8") as fh:
            linhas = list(csv.DictReader(fh))

        # O ordinal conta ocorrências idênticas dentro de um documento, e o
        # documento aqui é o extrato do mês — o mesmo recorte que teria sido
        # importado arquivo a arquivo. Zerar por período é o que mantém o hash
        # igual ao que um `ledger.py import` do mesmo CSV produziria.
        ocorrencias: dict[tuple, int] = {}
        novas_mes = 0
        for linha in linhas:
            data = datetime.strptime(linha["Data"].strip(), "%d/%m/%Y").date().isoformat()
            valor = round(float(str(linha["Valor"]).strip()), 2)
            descricao = " ".join((linha.get("Descrição") or "").split())
            norm = ledger.normalizar_descricao(descricao)
            base = (data, valor, norm)
            ocorrencias[base] = ocorrencias.get(base, 0) + 1
            chave = ledger.hash_transacao(CONTA_LEDGER, data, valor, norm, ocorrencias[base])
            if chave in existentes:
                repetidas += 1
                continue
            existentes.add(chave)
            categoria, subcategoria = ledger.categorizar(norm, regras)
            novas.append([ledger.hash_como_texto(chave), data, extrato["periodo"],
                          CONTA_LEDGER, descricao, norm, valor, MOEDA,
                          categoria, subcategoria, "",
                          extrato.get("fonte_id") or "", agora])
            novas_mes += 1

        print(f"{extrato['periodo']}  {len(linhas):>3} lançamento(s)"
              + (f" (inclui rendimento R$ {moeda(rendimento)})"
                 if abs(rendimento) >= TOLERANCIA else "")
              + f" · {novas_mes} nova(s)")

    sem_categoria = sum(1 for linha in novas if not linha[8])
    if args.simular:
        print(f"\nSIMULAÇÃO — {len(novas)} nova(s), {repetidas} já no ledger, "
              f"{sem_categoria} sem categoria. Saldos não gravados.")
        return 0

    if novas:
        for inicio in range(0, len(novas), 500):
            ledger.sheets().append(ledger.LEDGER_ID, "transacoes!A:M",
                                   novas[inicio:inicio + 500])
        print(f"\n{len(novas)} transação(ões) inseridas · {repetidas} repetida(s)")
        if sem_categoria:
            print(f"  ! {sem_categoria} sem categoria — acrescente regra na aba "
                  "'categorias' e rode 'ledger.py recategorizar'")
    else:
        print(f"\nnada novo — {repetidas} lançamento(s) já estavam no ledger")
    codigo = 0
    return codigo or escrever_saldos(extratos)


def escrever_saldos(extratos: list[dict]) -> int:
    """Grava a soma de controle de cada mês, e o acumulado.

    O `saldo_declarado` de um período é **movimento**, não saldo — é o que a
    fórmula `SUMIFS` da aba compara, filtrando conta e período. O saldo em si
    entra como `ACUM`, que a aba trata como "toda a conta, sem filtro de mês", e
    só é válido porque o primeiro extrato abre em zero: sem isso, o acumulado
    compararia o saldo de hoje contra um ledger que começa no meio da história.

    Reescreve o bloco inteiro da aba porque a fórmula referencia o número da
    própria linha — mover uma linha sem reescrever a fórmula deixa o delta
    apontando para outro período, e delta errado que dá zero é pior que erro.
    """
    import ledger

    extratos = sorted(extratos, key=lambda e: e["periodo"])
    preservadas = [l for l in ledger.linhas_de("saldos") if l["conta"] != CONTA_LEDGER]

    novas = []
    for extrato in extratos:
        inicial, final = extrato.get("saldo_inicial"), extrato.get("saldo_final")
        if inicial is None or final is None:
            print(f"  ! {extrato['periodo']}: sem saldo declarado no extrato, pulado")
            continue
        novas.append({"conta": CONTA_LEDGER, "periodo": extrato["periodo"],
                      "saldo_declarado": round(final - inicial, 2),
                      "fonte_id": extrato.get("fonte_id") or ""})

    primeiro = extratos[0].get("saldo_inicial")
    ultimo = extratos[-1].get("saldo_final")
    if primeiro is not None and abs(primeiro) < TOLERANCIA and ultimo is not None:
        novas.append({"conta": CONTA_LEDGER, "periodo": ledger.PERIODO_ACUM,
                      "saldo_declarado": ultimo,
                      "fonte_id": extratos[-1].get("fonte_id") or ""})
    else:
        print(f"  ! primeiro extrato abre em R$ {moeda(primeiro or 0)} — sem linha ACUM, "
              "porque o ledger não cobre a história inteira da conta")

    linhas = []
    for indice, item in enumerate(preservadas + novas):
        numero = indice + 2
        formula = (ledger.FORMULA_SALDO_ACUM if item["periodo"] == ledger.PERIODO_ACUM
                   else ledger.FORMULA_SALDO)
        linhas.append([item["conta"], item["periodo"], item["saldo_declarado"],
                       formula.format(l=numero), ledger.FORMULA_DELTA.format(l=numero),
                       item["fonte_id"]])

    gs = ledger.sheets()
    gs.clear(ledger.LEDGER_ID, "saldos!A2:F10000")
    gs.write(ledger.LEDGER_ID, f"saldos!A2:F{len(linhas) + 1}", linhas)
    print(f"\n{len(novas)} linha(s) de saldo do {CONTA_LEDGER} "
          f"({len(preservadas)} de outras contas preservada(s))")

    if ledger.saldos_pendentes(CONTA_LEDGER):
        return 0
    ruins = [l for l in ledger.linhas_de("saldos")
             if l["conta"] == CONTA_LEDGER and abs(float(l["delta"] or 0)) >= TOLERANCIA]
    for linha in ruins:
        print(f"  ✘ {linha['periodo']}: delta {linha['delta']} — o extrato declara "
              f"{linha['saldo_declarado']} e a soma dá {linha['saldo_calculado']}")
    if ruins:
        return 1
    print(f"  ✔ soma de controle bate em todos os {len(novas)} período(s)")
    return 0


# --- resumo --------------------------------------------------------------------


def cmd_resumo(args) -> int:
    """Agregado por mês para o cofre. Nenhuma transação individual sai daqui."""
    extratos = sorted(carregar().values(), key=lambda e: e["periodo"])
    if not extratos:
        return falhar("nada normalizado — rode 'nubank.py sync' antes")

    linhas = [
        "# Nubank — extratos mensais",
        "",
        f"_Gerado por `nubank.py resumo` em {datetime.now().astimezone():%Y-%m-%d %H:%M}._",
        "",
        f"Conta corrente brasileira. Cobertura **{extratos[0]['periodo']} … "
        f"{extratos[-1]['periodo']}** ({len(extratos)} meses, "
        f"{sum(e['n_transacoes'] for e in extratos)} lançamentos). Valores em R$.",
        "",
        "O detalhe vive na planilha-ledger, aba `transacoes`; a prova em "
        "`_raw/financas/nubank/`. Aqui fica só o agregado.",
        "",
        "| Período | Lançamentos | Entradas | Saídas | Rendimento | Movimento | Saldo final |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for extrato in extratos:
        final = extrato.get("saldo_final")
        linhas.append(
            f"| {extrato['periodo']} | {extrato['n_transacoes']} "
            f"| {moeda(extrato['entradas'])} | {moeda(extrato['saidas'])} "
            f"| {moeda(extrato.get('rendimento') or 0.0)} "
            f"| {moeda(extrato['movimento'] + (extrato.get('rendimento') or 0.0))} "
            f"| {moeda(final) if final is not None else '—'} |")

    total_entradas = round(sum(e["entradas"] for e in extratos), 2)
    total_saidas = round(sum(e["saidas"] for e in extratos), 2)
    total_rendimento = round(sum(e.get("rendimento") or 0.0 for e in extratos), 2)
    linhas += [
        f"| **total** | **{sum(e['n_transacoes'] for e in extratos)}** "
        f"| **{moeda(total_entradas)}** | **{moeda(total_saidas)}** "
        f"| **{moeda(total_rendimento)}** "
        f"| **{moeda(total_entradas + total_saidas + total_rendimento)}** | |",
        "",
        f"O **rendimento** é coluna própria porque não é lançamento: ele entra no "
        f"saldo sem aparecer no extrato de movimentações. Sem ele, o movimento "
        f"somaria {moeda(total_entradas + total_saidas)} e não fecharia com o saldo "
        f"final que o banco declara.",
        "",
        "## Conferência",
        "",
        "Quatro testemunhas por mês — contagem CSV×OFX, movimento contra o saldo do "
        "PDF, saldo do PDF contra o `LEDGERBAL` do OFX, e o encadeamento de um mês "
        "para o outro, que é o que acusa mês faltando.",
        "",
    ]
    ruins = [e for e in extratos if not e["confere"]]
    lacunas = encadear(extratos)
    if ruins or lacunas:
        linhas.append(f"- ✘ {len(ruins)} mês(es) com divergência, "
                      f"{len(lacunas)} problema(s) de encadeamento")
        linhas += [f"  - {p}" for p in lacunas]
    else:
        linhas.append(f"- ✔ fecha nos {len(extratos)} meses")
    linhas.append("")

    texto = "\n".join(linhas)
    if args.saida:
        destino = Path(args.saida)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(texto, encoding="utf-8")
        print(f"escrito: {destino}")
    else:
        print(texto)
    return 0


def meses_pendentes(hoje: date | None = None, desde_dia: int = 5) -> list[str]:
    """Os meses que deveriam estar cobertos e não estão. Sem rede.

    Chamar `sync` todo dia custa uma busca no Gmail mais um `messages.get` por
    e-mail — hoje 29, crescendo um por mês — para, na imensa maioria dos dias,
    não haver nada novo. Esta função responde a mesma pergunta lendo só o disco,
    e é o que torna barato deixar a coleta no ciclo diário.

    O corte por dia do mês existe porque o extrato de um mês não nasce no dia 1º:
    o Nubank o disponibiliza depois do fechamento. Sem isso, todo dia 1º o
    sistema anunciaria uma pendência que ainda não é pendência.
    """
    hoje = hoje or date.today()
    cobertos = set(carregar())
    if not cobertos:
        return []
    # `limite` é exclusivo e vale o mês corrente: o mês em curso ainda não
    # fechou, então nunca é pendência. Antes do dia de corte, o mês anterior
    # também não é.
    limite = f"{hoje.year}-{hoje.month:02d}"
    if hoje.day < desde_dia:
        limite = mes_anterior(limite)

    faltando, periodo = [], mes_seguinte(max(cobertos))
    while periodo < limite:
        if periodo not in cobertos:
            faltando.append(periodo)
        periodo = mes_seguinte(periodo)
    return faltando


def cmd_pendente(args) -> int:
    """Sai 0 quando não falta mês; 1 quando falta. Barato o bastante para rodar sempre."""
    faltando = meses_pendentes(desde_dia=args.desde_dia)
    if not faltando:
        if not args.quieto:
            cobertos = carregar()
            ultimo = max(cobertos) if cobertos else "—"
            print(f"em dia — último extrato coberto: {ultimo}")
        return 0
    print(f"faltando {len(faltando)} extrato(s): {', '.join(faltando)}")
    print("  o Nubank manda por e-mail; se não chegou, peça em Conta → Extratos no app")
    return 1


def cmd_destilado(args) -> int:
    """Fecha a proveniência dos três anexos de cada mês, de uma vez.

    São 3 documentos por período, não 1: o OFX e o PDF entram no manifest com o
    mesmo direito do CSV, e ficariam pendentes para sempre. Um alarme que toca
    sempre — o bloco 12 do doctor — é um alarme que ninguém lê.
    """
    import ingest

    if not (ROOT / args.nota).exists():
        return falhar(f"a nota não existe: {args.nota}")

    marcados = 0
    for ident, doc in sorted(ingest.estado().items()):
        if doc.get("fonte") != FONTE or doc["destilado"]:
            continue
        ingest.registrar({"evento": "destilacao", "id": ident,
                          "nota": args.nota, "em": ingest.agora_iso()})
        marcados += 1
    print(f"{marcados} documento(s) marcado(s) como destilado(s) em {args.nota}")
    return 0


# --- cartão de crédito ---------------------------------------------------------
#
# A fatura **não é** o extrato da conta, e tratá-las como a mesma coisa conta a
# mesma compra duas vezes. São três diferenças que mudam o desenho:
#
# 1. **O ciclo não é o mês.** A fatura de 13/09 cobre 06/08 a 06/09. Agrupar por
#    mês-calendário parte um ciclo ao meio e nenhuma soma de controle fecha — daí
#    o `periodo` do ledger ser o **mês de vencimento**, com a data real na coluna
#    `data`.
# 2. **O pagamento aparece dos dois lados.** `Pagamento recebido` na fatura é o
#    mesmo dinheiro que sai da conta como `Pagamento de fatura`. É transferência
#    interna, não gasto — e é a aba `categorias` que tem de dizer isso, senão o
#    agregado soma o cartão inteiro duas vezes.
# 3. **Só vem OFX.** Sem CSV e sem PDF, sobra uma testemunha: o `LEDGERBAL`
#    contra a soma dos lançamentos. Não é o conforto das quatro da conta.

CARTAO_ASSUNTO = "Extrato da fatura do Cartão Nubank"
CARTAO_FONTE = "nubank-cartao"
CARTAO_CONTA = "nubank-cartao"
CARTAO_NORMALIZADO = ROOT / "_normalized" / "financas" / CARTAO_FONTE / "faturas.ndjson"
CARTAO_RAW = ROOT / "_raw" / "financas" / CARTAO_FONTE
PAGAMENTO = "Pagamento recebido"

# `Nubank_2026-09-13.ofx` — a data no nome é o **vencimento**, não o fim do ciclo.
CARTAO_ANEXO = re.compile(r"^Nubank_(\d{4})-(\d{2})-(\d{2})\.ofx$", re.IGNORECASE)

# O `LEDGERBAL` da fatura vem truncado, não arredondado: medido, erra até 2
# centavos para menos contra a soma dos lançamentos. Exigir igualdade ao centavo
# marcaria como divergente uma fatura que está correta.
CARTAO_TOLERANCIA = 0.03


def parse_ofx_cartao(caminho: Path) -> dict:
    """A fatura inteira: ciclo, lançamentos e total declarado.

    Diferente de `parse_ofx`, que só precisa da contagem e do saldo, aqui os
    lançamentos são o produto — não há CSV ao lado de onde tirá-los.
    """
    texto = caminho.read_text(encoding="latin-1", errors="replace")

    def um(padrao: str, alvo: str = texto) -> str | None:
        achado = re.search(padrao, alvo, re.DOTALL)
        return achado.group(1) if achado else None

    def data(bruta: str | None) -> str | None:
        return (datetime.strptime(bruta[:8], "%Y%m%d").date().isoformat()
                if bruta else None)

    lancamentos = []
    for bloco in re.findall(r"<STMTTRN>(.*?)</STMTTRN>", texto, re.DOTALL):
        valor = um(r"<TRNAMT>\s*([-\d.]+)", bloco)
        if valor is None:
            continue
        memo = (um(r"<MEMO>(.*?)(?:</MEMO>|\n)", bloco) or "").strip()
        lancamentos.append({
            "data": data(um(r"<DTPOSTED>\s*(\d{8})", bloco)),
            "valor": round(float(valor), 2),
            "tipo": um(r"<TRNTYPE>\s*(\w+)", bloco) or "",
            "id": (um(r"<FITID>\s*(\S+)", bloco) or "").strip(),
            "descricao": " ".join(memo.split()),
        })

    debitos = round(sum(l["valor"] for l in lancamentos if l["valor"] < 0), 2)
    pagamentos = round(sum(l["valor"] for l in lancamentos
                           if l["valor"] > 0 and PAGAMENTO in l["descricao"]), 2)
    estornos = round(sum(l["valor"] for l in lancamentos
                         if l["valor"] > 0 and PAGAMENTO not in l["descricao"]), 2)
    saldo = um(r"<LEDGERBAL>.*?<BALAMT>\s*([-\d.]+)")
    return {
        "inicio": data(um(r"<DTSTART>\s*(\d{8})")),
        "fim": data(um(r"<DTEND>\s*(\d{8})")),
        "conta": (um(r"<ACCTID>\s*(\S+)") or "").strip(),
        "moeda": (um(r"<CURDEF>\s*(\w+)") or MOEDA).strip(),
        "n": len(lancamentos),
        "debitos": debitos,
        "pagamentos": pagamentos,
        "estornos": estornos,
        "movimento": round(debitos + pagamentos + estornos, 2),
        "ledgerbal": round(float(saldo), 2) if saldo else None,
        "lancamentos": lancamentos,
    }


def conferir_fatura(fatura: dict) -> dict:
    """A única testemunha que o cartão tem, e ela aceita duas leituras.

    O `LEDGERBAL` bate ora com `débitos + estornos` (o pagamento da fatura
    anterior não entra no total), ora com `débitos + estornos + pagamentos` —
    medido, 9 faturas seguem a primeira e uma segue a segunda, e o arquivo não
    diz qual das duas está em vigor.

    Aceitar as duas enfraquece a conferência de propósito: ela continua pegando
    parse quebrado (nenhuma das duas bateria) e para de marcar como divergente
    uma fatura correta. Qual das duas fechou fica registrado em `base`, para que
    a escolha apareça no dado em vez de ficar escondida no código.
    """
    sem_pagamento = round(fatura["debitos"] + fatura["estornos"], 2)
    com_pagamento = fatura["movimento"]
    declarado = fatura.get("ledgerbal")

    fatura["base"] = None
    if declarado is None:
        fatura["confere"] = False
        return fatura
    if abs(sem_pagamento - declarado) <= CARTAO_TOLERANCIA:
        fatura["base"] = "sem-pagamento"
    elif abs(com_pagamento - declarado) <= CARTAO_TOLERANCIA:
        fatura["base"] = "com-pagamento"
    fatura["confere"] = fatura["base"] is not None
    return fatura


def encadear_faturas(faturas: list[dict]) -> list[str]:
    """Fim de um ciclo contra início do seguinte.

    No cartão não há saldo que se conserve de um mês para o outro, então o
    encadeamento é de **datas**, não de dinheiro. Continua sendo o único jeito de
    ver fatura faltando: cada uma fecha sozinha, e a série tem buracos.
    """
    problemas = []
    ordenadas = sorted(faturas, key=lambda f: f["vencimento"])
    for anterior, atual in zip(ordenadas, ordenadas[1:]):
        if not (anterior.get("fim") and atual.get("inicio")):
            continue
        if anterior["fim"] == atual["inicio"]:
            continue
        problemas.append(
            f"{anterior['fim']} → {atual['inicio']} descoberto: "
            f"falta(m) a(s) fatura(s) de {', '.join(vencimentos_no_buraco(anterior, atual))}")
    return problemas


def vencimentos_no_buraco(anterior: dict, atual: dict) -> list[str]:
    """Os vencimentos que deveriam existir dentro de um intervalo descoberto.

    Dizer "falta fatura entre outubro e junho" não aciona ninguém; dizer
    "faltam 2024-11-13" manda direto ao app. O ciclo é mensal, então basta
    andar de mês em mês entre o fim de um e o início do seguinte.

    Pode superestimar: quando o cartão passa meses sem uso, o Nubank emite **uma**
    fatura cobrindo o intervalo inteiro — o arquivo de 2025-06-13 cobre sete
    meses. Pedir a mais custa um clique; pedir a menos deixa o buraco.
    """
    dia = anterior["vencimento"][-2:]
    periodo = mes_seguinte(anterior["fim"][:7])
    limite = atual["inicio"][:7]
    faltando = []
    while periodo <= limite and len(faltando) < 60:
        faltando.append(f"{periodo}-{dia}")
        periodo = mes_seguinte(periodo)
    return faltando


def carregar_faturas() -> dict[str, dict]:
    if not CARTAO_NORMALIZADO.exists():
        return {}
    saida = {}
    for linha in CARTAO_NORMALIZADO.read_text(encoding="utf-8").splitlines():
        if linha.strip():
            obj = json.loads(linha)
            saida[obj["periodo"]] = obj
    return saida


def gravar_faturas(faturas: list[dict]) -> None:
    CARTAO_NORMALIZADO.parent.mkdir(parents=True, exist_ok=True)
    with CARTAO_NORMALIZADO.open("w", encoding="utf-8") as fh:
        for fatura in sorted(faturas, key=lambda f: f["periodo"]):
            enxuta = {k: v for k, v in fatura.items() if k != "lancamentos"}
            fh.write(json.dumps(enxuta, ensure_ascii=False, sort_keys=True) + "\n")


def faturas_em_raw() -> dict[str, Path]:
    indice: dict[str, Path] = {}
    for caminho in sorted(CARTAO_RAW.glob("*.ofx")):
        achado = re.match(r"^(\d{4}-\d{2})(?P<sufixo>-[0-9a-f]{8})?$", caminho.stem)
        if not achado:
            continue
        if achado.group(1) in indice and achado.group("sufixo"):
            continue
        indice[achado.group(1)] = caminho
    return indice


def montar_fatura(periodo: str, caminho: Path, extra: dict) -> dict:
    fatura = parse_ofx_cartao(caminho)
    fatura.update(extra)
    fatura["periodo"] = periodo
    fatura["arquivo"] = rel(caminho)
    fatura.setdefault("vencimento", f"{periodo}-13")
    return conferir_fatura(fatura)


def cmd_cartao_sync(args) -> int:
    import gmail
    import ingest

    existentes = faturas_em_raw()
    print(f"faturas já em _raw/: {len(existentes)}")

    mensagens = com_retentativa(
        gmail.search, f'from:{REMETENTE} subject:"{CARTAO_ASSUNTO}"', 0)
    print(f"e-mails de fatura: {len(mensagens)}")

    vencimentos: dict[str, str] = {}
    emails: dict[str, str] = {}
    baixados = pulados = falhos = 0
    for mensagem in mensagens:
        try:
            listagem = com_retentativa(gmail.attachments, mensagem["id"])
        except Exception as erro:  # noqa: BLE001
            print(f"  ! {mensagem['id']}: {erro}")
            falhos += 1
            continue

        for anexo in listagem["anexos"]:
            achado = CARTAO_ANEXO.match(anexo["nome"].strip())
            if not achado:
                continue
            vencimento = "-".join(achado.groups())
            periodo = vencimento[:7]
            vencimentos.setdefault(periodo, vencimento)
            emails.setdefault(periodo, mensagem["id"])
            if periodo in existentes and not args.reingerir:
                pulados += 1
                continue

            temporario = ROOT / "_raw" / "_inbox" / anexo["nome"]
            try:
                com_retentativa(gmail.download_attachment, mensagem["id"],
                                str(temporario), attachment_id=anexo["attachment_id"],
                                nome=anexo["nome"])
            except Exception as erro:  # noqa: BLE001
                print(f"  ! {periodo}: {erro}")
                falhos += 1
                continue

            codigo = ingest.cmd_add(ingest_args(
                arquivo=str(temporario), tipo="fatura-cartao", fonte=CARTAO_FONTE,
                periodo=periodo, slug=f"{CARTAO_FONTE}-ofx"))
            temporario.unlink(missing_ok=True)
            if codigo == 3:
                pulados += 1
            elif codigo != 0:
                falhos += 1
            else:
                baixados += 1

    print(f"\nbaixadas {baixados} · já existiam {pulados} · falhas {falhos}")
    return _renormalizar_cartao(vencimentos, emails)


def _renormalizar_cartao(vencimentos: dict[str, str], emails: dict[str, str]) -> int:
    import ingest

    por_arquivo = {doc["arquivo"]: ident for ident, doc in ingest.estado().items()}
    anteriores = carregar_faturas()
    faturas = []
    for periodo, caminho in sorted(faturas_em_raw().items()):
        anterior = anteriores.get(periodo, {})
        faturas.append(montar_fatura(periodo, caminho, {
            "vencimento": vencimentos.get(periodo) or anterior.get("vencimento")
                          or f"{periodo}-13",
            "email_id": emails.get(periodo) or anterior.get("email_id"),
            "fonte_id": por_arquivo.get(rel(caminho))}))

    gravar_faturas(faturas)
    print(f"{len(faturas)} fatura(s) em {CARTAO_NORMALIZADO.relative_to(ROOT)}")
    return relatorio_cartao(faturas)


def cmd_cartao_reparse(args) -> int:
    import ingest

    anteriores = carregar_faturas()
    por_arquivo = {doc["arquivo"]: ident for ident, doc in ingest.estado().items()}
    faturas = []
    for periodo, caminho in sorted(faturas_em_raw().items()):
        anterior = anteriores.get(periodo, {})
        faturas.append(montar_fatura(periodo, caminho, {
            "vencimento": anterior.get("vencimento") or f"{periodo}-13",
            "email_id": anterior.get("email_id"),
            "fonte_id": por_arquivo.get(rel(caminho))}))
    gravar_faturas(faturas)
    print(f"{len(faturas)} fatura(s) reprocessada(s)")
    return relatorio_cartao(faturas)


def relatorio_cartao(faturas: list[dict]) -> int:
    if not faturas:
        print("nenhuma fatura normalizada — rode 'nubank.py cartao sync'")
        return 1

    ordenadas = sorted(faturas, key=lambda f: f["periodo"])
    ruins = [f for f in ordenadas if not f["confere"]]
    buracos = encadear_faturas(ordenadas)

    print(f"\nciclos cobertos: {ordenadas[0]['inicio']} … {ordenadas[-1]['fim']}"
          f"  ({len(ordenadas)} fatura(s))")
    print(f"lançamentos: {sum(f['n'] for f in ordenadas)}")
    print(f"compras no período: R$ {moeda(sum(f['debitos'] for f in ordenadas))}")

    contas = {f.get("conta") for f in ordenadas if f.get("conta")}
    if len(contas) > 1:
        print(f"  ✘ {len(contas)} cartões diferentes no mesmo conjunto")

    for fatura in ruins:
        print(f"  ✘ {fatura['periodo']}: LEDGERBAL {fatura.get('ledgerbal')} não bate "
              f"nem com {round(fatura['debitos'] + fatura['estornos'], 2)} "
              f"(sem pagamento) nem com {fatura['movimento']} (com pagamento)")
    for problema in buracos:
        print(f"  ! {problema}")

    if ruins:
        return 1
    if buracos:
        # Fatura faltando não é erro de parse: é série incompleta, e o dono é
        # quem resolve. Sai 0 para não travar o que já está bom.
        print(f"\n✔ as {len(ordenadas)} faturas presentes fecham · "
              f"{len(buracos)} buraco(s) na série — peça as que faltam no app")
        return 0
    print(f"\n✔ as {len(ordenadas)} faturas fecham e a série é contínua")
    return 0


def cmd_cartao_verificar(args) -> int:
    return relatorio_cartao(list(carregar_faturas().values()))


def csv_de_fatura(fatura: dict) -> Path:
    """O OFX vira CSV para entrar no ledger pelo mesmo caminho de todo mundo.

    Sem CSV do banco, este arquivo é o que documenta exatamente o que subiu — e
    fica em `_normalized/`, versionado, ao lado do OFX intocado em `_raw/`.
    """
    caminho = ROOT / fatura["arquivo"]
    destino = CARTAO_NORMALIZADO.parent / f"{fatura['periodo']}.csv"
    destino.parent.mkdir(parents=True, exist_ok=True)
    with destino.open("w", newline="", encoding="utf-8") as fh:
        escritor = csv.DictWriter(
            fh, fieldnames=["Data", "Valor", "Identificador", "Descrição"])
        escritor.writeheader()
        for lancamento in parse_ofx_cartao(caminho)["lancamentos"]:
            escritor.writerow({
                "Data": datetime.strptime(lancamento["data"], "%Y-%m-%d").strftime("%d/%m/%Y"),
                "Valor": f"{lancamento['valor']:.2f}",
                "Identificador": lancamento["id"],
                "Descrição": lancamento["descricao"]})
    return destino


def cmd_cartao_ledger(args) -> int:
    import ledger

    faturas = sorted(carregar_faturas().values(), key=lambda f: f["periodo"])
    if not faturas:
        return falhar("nada normalizado — rode 'nubank.py cartao sync' antes")
    ruins = [f for f in faturas if not f["confere"]]
    if ruins and not args.ignorar_divergencia:
        return falhar(f"{len(ruins)} fatura(s) não fecham contra o LEDGERBAL. "
                      "Use --ignorar-divergencia se for deliberado.", 3)

    regras = ledger.carregar_regras()
    existentes = {str(linha["hash"]) for linha in ledger.linhas_de("transacoes")}
    agora = datetime.now().astimezone().isoformat(timespec="seconds")

    novas, repetidas = [], 0
    for fatura in faturas:
        caminho = csv_de_fatura(fatura)
        with caminho.open(newline="", encoding="utf-8") as fh:
            linhas = list(csv.DictReader(fh))

        ocorrencias: dict[tuple, int] = {}
        novas_ciclo = 0
        for linha in linhas:
            data_linha = datetime.strptime(linha["Data"].strip(), "%d/%m/%Y").date().isoformat()
            valor = round(float(str(linha["Valor"]).strip()), 2)
            descricao = " ".join((linha.get("Descrição") or "").split())
            norm = ledger.normalizar_descricao(descricao)
            base = (data_linha, valor, norm)
            ocorrencias[base] = ocorrencias.get(base, 0) + 1
            chave = ledger.hash_transacao(CARTAO_CONTA, data_linha, valor, norm,
                                          ocorrencias[base])
            if chave in existentes:
                repetidas += 1
                continue
            existentes.add(chave)
            categoria, subcategoria = ledger.categorizar(norm, regras)
            # `periodo` é o mês de **vencimento**, não o da data: o ciclo cruza o
            # virar do mês, e agrupar pela data partiria a fatura em dois — a
            # soma de controle nunca fecharia, e o gasto de uma compra apareceria
            # num mês em que a fatura nem tinha fechado.
            novas.append([ledger.hash_como_texto(chave), data_linha, fatura["periodo"],
                          CARTAO_CONTA,
                          descricao, norm, valor, fatura.get("moeda") or MOEDA,
                          categoria, subcategoria, "cartao-credito",
                          fatura.get("fonte_id") or "", agora])
            novas_ciclo += 1

        print(f"{fatura['periodo']}  ciclo {fatura['inicio']} → {fatura['fim']}"
              f"  {len(linhas):>3} lançamento(s) · {novas_ciclo} nova(s)")

    sem_categoria = sum(1 for linha in novas if not linha[8])
    if args.simular:
        print(f"\nSIMULAÇÃO — {len(novas)} nova(s), {repetidas} já no ledger, "
              f"{sem_categoria} sem categoria. Saldos não gravados.")
        return 0

    if novas:
        for inicio in range(0, len(novas), 500):
            ledger.sheets().append(ledger.LEDGER_ID, "transacoes!A:M",
                                   novas[inicio:inicio + 500])
        print(f"\n{len(novas)} transação(ões) inseridas · {repetidas} repetida(s)")
    else:
        print(f"\nnada novo — {repetidas} lançamento(s) já estavam no ledger")
    return escrever_saldos_cartao(faturas)


def escrever_saldos_cartao(faturas: list[dict]) -> int:
    """Uma linha por ciclo. Sem `ACUM` — cartão não acumula saldo.

    O declarado é o **movimento do ciclo** (tudo que entrou no ledger naquele
    período), não o total da fatura: é isso que o `SUMIFS` da aba calcula. O
    total da fatura vive no normalizado e no resumo, que é onde ele responde a
    pergunta que se faz de uma fatura.
    """
    import ledger

    faturas = sorted(faturas, key=lambda f: f["periodo"])
    preservadas = [l for l in ledger.linhas_de("saldos") if l["conta"] != CARTAO_CONTA]
    novas = [{"conta": CARTAO_CONTA, "periodo": f["periodo"],
              "saldo_declarado": f["movimento"], "fonte_id": f.get("fonte_id") or ""}
             for f in faturas]

    linhas = []
    for indice, item in enumerate(preservadas + novas):
        numero = indice + 2
        formula = (ledger.FORMULA_SALDO_ACUM if item["periodo"] == ledger.PERIODO_ACUM
                   else ledger.FORMULA_SALDO)
        linhas.append([item["conta"], item["periodo"], item["saldo_declarado"],
                       formula.format(l=numero), ledger.FORMULA_DELTA.format(l=numero),
                       item["fonte_id"]])

    gs = ledger.sheets()
    gs.clear(ledger.LEDGER_ID, "saldos!A2:F10000")
    gs.write(ledger.LEDGER_ID, f"saldos!A2:F{len(linhas) + 1}", linhas)
    print(f"\n{len(novas)} linha(s) de saldo do {CARTAO_CONTA} "
          f"({len(preservadas)} de outras contas preservada(s))")

    if ledger.saldos_pendentes(CARTAO_CONTA):
        return 0
    ruins = [l for l in ledger.linhas_de("saldos")
             if l["conta"] == CARTAO_CONTA and abs(float(l["delta"] or 0)) >= TOLERANCIA]
    for linha in ruins:
        print(f"  ✘ {linha['periodo']}: delta {linha['delta']}")
    if ruins:
        return 1
    print(f"  ✔ soma de controle bate nos {len(novas)} ciclo(s)")
    return 0


def cmd_cartao_resumo(args) -> int:
    faturas = sorted(carregar_faturas().values(), key=lambda f: f["periodo"])
    if not faturas:
        return falhar("nada normalizado — rode 'nubank.py cartao sync' antes")

    buracos = encadear_faturas(faturas)
    linhas = [
        "# Nubank — fatura do cartão",
        "",
        f"_Gerado por `nubank.py cartao resumo` em "
        f"{datetime.now().astimezone():%Y-%m-%d %H:%M}._",
        "",
        f"Cartão de crédito brasileiro. **{len(faturas)} faturas** entre "
        f"{faturas[0]['inicio']} e {faturas[-1]['fim']}, "
        f"{sum(f['n'] for f in faturas)} lançamentos. Valores em R$.",
        "",
        "**A série está incompleta** — ver *Buracos* no fim. O detalhe vive na "
        "planilha-ledger sob a conta `nubank-cartao`; a prova em "
        "`_raw/financas/nubank-cartao/`.",
        "",
        "| Vencimento | Ciclo | Lançamentos | Compras | Estornos | Pagamento recebido |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for fatura in faturas:
        linhas.append(
            f"| {fatura['vencimento']} | {fatura['inicio']} → {fatura['fim']} "
            f"| {fatura['n']} | {moeda(fatura['debitos'])} "
            f"| {moeda(fatura['estornos'])} | {moeda(fatura['pagamentos'])} |")
    linhas += [
        f"| **total** | | **{sum(f['n'] for f in faturas)}** "
        f"| **{moeda(sum(f['debitos'] for f in faturas))}** "
        f"| **{moeda(sum(f['estornos'] for f in faturas))}** "
        f"| **{moeda(sum(f['pagamentos'] for f in faturas))}** |",
        "",
        "## A fatura não é o extrato da conta",
        "",
        "São registros distintos e **somá-los conta a mesma compra duas vezes**: o "
        "`Pagamento recebido` da fatura é o mesmo dinheiro que sai da conta "
        "corrente como `Pagamento de fatura`. O gasto real é a coluna *Compras*; "
        "o pagamento é transferência interna, e é a aba `categorias` que precisa "
        "dizer isso.",
        "",
        "## Buracos",
        "",
    ]
    if buracos:
        linhas.append(f"Faltam faturas — os ciclos não se encostam em "
                      f"{len(buracos)} ponto(s):")
        linhas += [f"- {b}" for b in buracos]
        linhas += ["", "Pedidas no app, em Cartão de crédito → Faturas."]
    else:
        linhas.append("Nenhum — os ciclos cobrem o período inteiro, sem falha.")
    linhas.append("")

    texto = "\n".join(linhas)
    if args.saida:
        destino = Path(args.saida)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(texto, encoding="utf-8")
        print(f"escrito: {destino}")
    else:
        print(texto)
    return 0


def cmd_cartao_destilado(args) -> int:
    import ingest

    if not (ROOT / args.nota).exists():
        return falhar(f"a nota não existe: {args.nota}")
    marcados = 0
    for ident, doc in sorted(ingest.estado().items()):
        if doc.get("fonte") != CARTAO_FONTE or doc["destilado"]:
            continue
        ingest.registrar({"evento": "destilacao", "id": ident,
                          "nota": args.nota, "em": ingest.agora_iso()})
        marcados += 1
    print(f"{marcados} fatura(s) marcada(s) como destilada(s) em {args.nota}")
    return 0


# --- plumbing ------------------------------------------------------------------


# --- caminho da cloud: o agente busca, o script persiste (F5) -------------------


def cmd_colher(args) -> int:
    """Os anexos que o agente baixou pelo MCP → `_raw/` + `_normalized/`.

    Conta e cartão juntos: o nome do anexo diz qual é (`NU_<conta>_<ini>_<fim>.csv`
    é extrato, `Nubank_<vencimento>.ofx` é fatura), e diz o período — o assunto
    do e-mail não é preciso. O arquivo vem do disco do harness, nunca da janela
    do modelo, e só entra se o tamanho bater com o que o Gmail declarou.
    """
    import shutil

    import anexos_mcp
    import ingest

    existentes = arquivos_em_raw()
    faturas = faturas_em_raw()
    emails_conta: dict[str, str] = {}
    emails_cartao: dict[str, str] = {}
    vencimentos: dict[str, str] = {}
    contagem = {"conta": 0, "cartao": 0, "repetido": 0, "falha": 0, "ja_existia": 0}

    for anexo in anexos_mcp.anexos(args.transcript):
        info = periodo_de_anexo(anexo.nome)
        cartao = CARTAO_ANEXO.match(anexo.nome.strip()) if not info else None
        if not info and not cartao:
            continue
        if info:
            periodo, tipo, fonte, slug = (info["periodo"], "extrato-conta", FONTE,
                                          f"{FONTE}-{info['ext']}")
            ja = info["ext"] in existentes.get(periodo, {})
            emails_conta.setdefault(periodo, anexo.message_id)
        else:
            vencimento = "-".join(cartao.groups())
            periodo, tipo, fonte, slug = (vencimento[:7], "fatura-cartao", CARTAO_FONTE,
                                          f"{CARTAO_FONTE}-ofx")
            ja = periodo in faturas
            vencimentos.setdefault(periodo, vencimento)
            emails_cartao.setdefault(periodo, anexo.message_id)
        if ja and not args.reingerir:
            contagem["ja_existia"] += 1
            continue
        if not anexo.integro:
            print(f"  ✘ {anexo.nome}: arquivo ausente ou com tamanho diferente do declarado "
                  f"({anexo.bytes_declarados} bytes) — baixe de novo")
            contagem["falha"] += 1
            continue
        temporario = ROOT / "_raw" / "_inbox" / anexo.nome
        temporario.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(anexo.caminho, temporario)
        codigo = ingest.cmd_add(ingest_args(arquivo=str(temporario), tipo=tipo, fonte=fonte,
                                            periodo=periodo, slug=slug))
        temporario.unlink(missing_ok=True)
        if codigo == 3:
            contagem["repetido"] += 1
        elif codigo != 0:
            contagem["falha"] += 1
        else:
            contagem["conta" if info else "cartao"] += 1

    print(f"colhidos: {contagem['conta']} anexo(s) de conta, {contagem['cartao']} fatura(s) · "
          f"{contagem['repetido']} repetido(s) (mesmo sha256) · {contagem['ja_existia']} já em _raw/"
          f" · {contagem['falha']} falha(s)")
    if not (emails_conta or emails_cartao):
        print("nenhum anexo do Nubank no transcript — baixe com Gmail__download_gmail_attachment")
        return 2
    codigo = 0
    if emails_conta:
        print("\n— conta")
        codigo |= _renormalizar_conta(emails_conta)
    if emails_cartao:
        print("\n— cartão")
        codigo |= _renormalizar_cartao(vencimentos, emails_cartao)
    return 1 if contagem["falha"] else codigo


def cmd_pendentes(args) -> int:
    """Os e-mails do Nubank na busca MCP que ainda não viraram extrato. Sem rede.

    O agente busca antes (`from:todomundo@nubank.com.br subject:Extrato`, com
    `after:` do último mês coberto). Sai 1 se há o que baixar.
    """
    import anexos_mcp

    conhecidos = {e.get("email_id") for e in carregar().values()}
    conhecidos |= {f.get("email_id") for f in carregar_faturas().values()}
    vistos = [m for m in anexos_mcp.buscas(args.transcript, contem=REMETENTE)
              if "Extrato" in (m.get("assunto") or "Extrato")]
    if not vistos:
        return falhar(f"nenhuma busca por {REMETENTE} no transcript. Chame antes "
                      f"Gmail__search_threads com query \"from:{REMETENTE} subject:Extrato "
                      "after:<AAAA/MM/DD>\"", 2)
    faltam = [m for m in vistos
              if m["id"] not in conhecidos and m.get("thread_id") not in conhecidos]
    if not faltam:
        if not args.quieto:
            print("nenhum e-mail de extrato novo")
        return 0
    print(f"{len(faltam)} e-mail(s) a baixar — extrato traz 3 anexos (índices 0, 1, 2), "
          "fatura traz 1 (índice 0). Depois, `colher`:")
    for m in faltam:
        print(f"  Gmail__download_gmail_attachment messageId={m['id']} attachmentIndex=<n>"
              f"   # {m.get('assunto', '?')}")
    return 1


def falhar(mensagem: str, codigo: int = 2) -> int:
    print(f"erro: {mensagem}", file=sys.stderr)
    return codigo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="nubank.py", description="Extratos mensais da conta Nubank")
    sub = parser.add_subparsers(dest="comando", required=True)

    p = sub.add_parser("sync", help="baixa, ingere e normaliza todo extrato novo")
    p.add_argument("--se-pendente", action="store_true",
                   help="sai sem tocar no Gmail quando nenhum mês está faltando")
    p.add_argument("--reingerir", action="store_true",
                   help="rebaixa anexo já presente em _raw/ (o dedup por sha256 protege)")
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("colher", help="cloud: anexos baixados pelo MCP (conta e cartão) → _raw/")
    p.add_argument("--transcript", help="um transcript só (padrão: todos)")
    p.add_argument("--reingerir", action="store_true",
                   help="passa pelo ingest mesmo período que já existe (o sha256 deduplica)")
    p.set_defaults(func=cmd_colher)

    p = sub.add_parser("pendentes", help="cloud: e-mails da busca MCP ainda não ingeridos")
    p.add_argument("--transcript")
    p.add_argument("--quieto", action="store_true")
    p.set_defaults(func=cmd_pendentes)

    p = sub.add_parser("pendente",
                       help="que mês falta coletar (sem rede) — sai 1 se faltar algum")
    p.add_argument("--desde-dia", type=int, default=5,
                   help="a partir de que dia do mês o mês anterior já é cobrado (5)")
    p.add_argument("--quieto", action="store_true", help="só fala quando falta algo")
    p.set_defaults(func=cmd_pendente)

    p = sub.add_parser("reparse", help="reprocessa _raw/ sem tocar no Gmail")
    p.set_defaults(func=cmd_reparse)

    p = sub.add_parser("verificar", help="as quatro conferências, sem rede")
    p.set_defaults(func=cmd_verificar)

    p = sub.add_parser("ledger", help="importa as transações e grava os saldos")
    p.add_argument("--simular", action="store_true")
    p.add_argument("--ignorar-divergencia", action="store_true")
    p.set_defaults(func=cmd_ledger)

    p = sub.add_parser("destilado", help="fecha a proveniência dos anexos no manifest")
    p.add_argument("--nota", required=True, help="caminho da nota que os destila")
    p.set_defaults(func=cmd_destilado)

    p = sub.add_parser("resumo", help="agregado mensal para o cofre")
    p.add_argument("--saida", help="caminho do markdown; sem isto, imprime")
    p.set_defaults(func=cmd_resumo)

    cartao = sub.add_parser(
        "cartao", help="fatura do cartão de crédito — outra fonte, outro ciclo")
    sub_cartao = cartao.add_subparsers(dest="subcomando", required=True)

    c = sub_cartao.add_parser("sync", help="baixa, ingere e normaliza toda fatura nova")
    c.add_argument("--reingerir", action="store_true")
    c.set_defaults(func=cmd_cartao_sync)

    c = sub_cartao.add_parser("reparse", help="reprocessa _raw/ sem tocar no Gmail")
    c.set_defaults(func=cmd_cartao_reparse)

    c = sub_cartao.add_parser("verificar", help="LEDGERBAL e continuidade dos ciclos")
    c.set_defaults(func=cmd_cartao_verificar)

    c = sub_cartao.add_parser("ledger", help="importa os lançamentos da fatura")
    c.add_argument("--simular", action="store_true")
    c.add_argument("--ignorar-divergencia", action="store_true")
    c.set_defaults(func=cmd_cartao_ledger)

    c = sub_cartao.add_parser("resumo", help="agregado por fatura")
    c.add_argument("--saida", help="caminho do markdown; sem isto, imprime")
    c.set_defaults(func=cmd_cartao_resumo)

    c = sub_cartao.add_parser("destilado", help="fecha a proveniência das faturas")
    c.add_argument("--nota", required=True)
    c.set_defaults(func=cmd_cartao_destilado)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
