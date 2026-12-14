#!/usr/bin/env python3
"""Suíte do backend MCP da planilha (F4) — sem rede, sem credencial, sem Sheets.

Monta xlsx sintéticos com zipfile e exercita: leitura (data, texto compartilhado,
booleano, fórmula em cache), intervalo A1, USER_ENTERED simulado, a leitura que
enxerga a fila, e a conferência pós-escrita nos dois sentidos — o que passa e o
que precisa ser pego.

    uv run --project .claude/scripts python .claude/scripts/test_planilha_mcp.py
"""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="planilha-mcp-"))
os.environ["SECOND_BRAIN_PLANILHA_DIR"] = str(TMP / "dados")
os.environ["SECOND_BRAIN_LEDGER_BACKEND"] = "mcp"
sys.path.insert(0, str(Path(__file__).resolve().parent))

import planilha_mcp as pm  # noqa: E402

ID = "planilha-teste"
FALHAS: list[str] = []
CASOS = 0


def caso(nome: str, cond: bool, detalhe: str = "") -> None:
    global CASOS
    CASOS += 1
    if cond:
        print(f"  ✔ {nome}")
    else:
        FALHAS.append(nome)
        print(f"  ✘ {nome} {detalhe}")


# --- xlsx sintético -----------------------------------------------------------

M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def celula(ref: str, valor) -> str:
    """valor: ('s', idx) texto compartilhado · ('n', num, estilo) · ('b', 0|1) · ('f', cache) · ('i', texto)."""
    tipo = valor[0]
    if tipo == "s":
        return f'<c r="{ref}" t="s"><v>{valor[1]}</v></c>'
    if tipo == "b":
        return f'<c r="{ref}" t="b"><v>{valor[1]}</v></c>'
    if tipo == "f":
        return f'<c r="{ref}"><f>SUM(A1)</f><v>{valor[1]}</v></c>'
    if tipo == "i":
        return f'<c r="{ref}" t="inlineStr"><is><t>{valor[1]}</t></is></c>'
    estilo = f' s="{valor[2]}"' if len(valor) > 2 else ""
    return f'<c r="{ref}"{estilo}><v>{valor[1]}</v></c>'


def montar_xlsx(abas: dict[str, dict[str, tuple]], textos: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        folhas = "".join(f'<sheet name="{n}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
                         for i, n in enumerate(abas))
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{M}" xmlns:r="{R}"><sheets>{folhas}</sheets></workbook>')
        rels = "".join(f'<Relationship Id="rId{i + 1}" Target="worksheets/sheet{i + 1}.xml" Type="x"/>'
                       for i in range(len(abas)))
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f"{rels}</Relationships>")
        z.writestr("xl/sharedStrings.xml",
                   f'<sst xmlns="{M}">' + "".join(f"<si><t>{t}</t></si>" for t in textos) + "</sst>")
        # estilo 0 geral · 1 yyyy-mm-dd · 2 yyyy-m (o export real) · 3 embutido 14
        z.writestr("xl/styles.xml",
                   f'<styleSheet xmlns="{M}"><numFmts>'
                   '<numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>'
                   '<numFmt numFmtId="165" formatCode="yyyy-m"/>'
                   '<numFmt numFmtId="166" formatCode="#,##0.00"/></numFmts><cellXfs>'
                   '<xf numFmtId="0"/><xf numFmtId="164"/><xf numFmtId="165"/><xf numFmtId="14"/>'
                   '<xf numFmtId="166"/></cellXfs></styleSheet>')
        for i, (nome, cels) in enumerate(abas.items()):
            linhas: dict[int, list[str]] = {}
            for ref, v in cels.items():
                n = int("".join(ch for ch in ref if ch.isdigit()))
                linhas.setdefault(n, []).append(celula(ref, v))
            corpo = "".join(f'<row r="{n}">{"".join(c)}</row>' for n, c in sorted(linhas.items()))
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml",
                       f'<worksheet xmlns="{M}"><sheetData>{corpo}</sheetData></worksheet>')
    return buf.getvalue()


TEXTOS = ["hash", "data", "periodo", "valor", "abc123", "0995", "conta", "delta", "n26"]
BASE = {
    "transacoes": {
        "A1": ("s", 0), "B1": ("s", 1), "C1": ("s", 2), "D1": ("s", 3),
        "A2": ("s", 4), "B2": ("n", 46138, 1), "C2": ("n", 46113, 2), "D2": ("n", "-12.5"),
        "A3": ("i", "def456"), "B3": ("n", 46139, 3), "C3": ("n", 46113, 2), "D3": ("n", "1234.5", 4),
    },
    "saldos": {
        "A1": ("s", 6), "B1": ("s", 7), "A2": ("s", 8), "B2": ("f", "0"),
        "C2": ("b", 1), "D2": ("s", 5),
    },
}


def gravar(nome: str, conteudo: bytes, harness: str | None = None) -> Path:
    arq = TMP / nome
    if harness == "json":
        arq.write_text(json.dumps({"content": base64.b64encode(conteudo).decode(), "id": ID,
                                   "mimeType": pm.XLSX_MIME, "title": "Teste"}))
    elif harness == "lista":
        corpo = json.dumps({"content": base64.b64encode(conteudo).decode(), "title": "Teste"})
        arq.write_text(json.dumps([{"type": "text", "text": corpo}]))
    else:
        arq.write_bytes(conteudo)
    return arq


def exportar(abas_py: dict[str, list[list]]) -> bytes:
    """Grade Python → xlsx, para simular a planilha depois de gravada."""
    textos: list[str] = []
    abas: dict[str, dict] = {}
    for nome, grade in abas_py.items():
        cels = {}
        for r, linha in enumerate(grade):
            for c, v in enumerate(linha):
                if v is None or v == "":
                    continue
                ref = f"{pm._col_letras(c)}{r + 1}"
                if isinstance(v, bool):
                    cels[ref] = ("b", int(v))
                elif isinstance(v, (int, float)):
                    cels[ref] = ("n", v)
                else:
                    textos.append(v)
                    cels[ref] = ("s", len(textos) - 1)
        abas[nome] = cels
    return montar_xlsx(abas, textos)


# --- casos ----------------------------------------------------------------------

print("leitura do xlsx")
xlsx = gravar("base.xlsx", montar_xlsx(BASE, TEXTOS))
g = pm.ler_xlsx(xlsx)
t = g["abas"]["transacoes"]
caso("ordem das abas preservada", g["ordem"] == ["transacoes", "saldos"])
caso("texto compartilhado", t[1][0] == "abc123")
caso("texto inline", t[2][0] == "def456")
caso("yyyy-mm-dd vira texto ISO", t[1][1] == "2026-04-26", repr(t[1][1]))
caso("yyyy-m sai com mês de dois dígitos (export real)", t[1][2] == "2026-04", repr(t[1][2]))
caso("formato embutido 14 é data", t[2][1] == "2026-04-27", repr(t[2][1]))
caso("número negativo continua número", t[1][3] == -12.5)
caso("formato numérico não-data não vira data", t[2][3] == 1234.5)
s = g["abas"]["saldos"]
caso("fórmula lida pelo valor em cache, inteiro como int", s[1][1] == 0 and isinstance(s[1][1], int))
caso("booleano", s[1][2] is True)
caso("zero à esquerda em texto sobrevive", s[1][3] == "0995")

print("\nintervalo A1")
caso("aba!A:M", pm.intervalo("transacoes!A:M") == ("transacoes", 0, 0, None, 12))
caso("aba!A2:F10000", pm.intervalo("saldos!A2:F10000") == ("saldos", 1, 0, 9999, 5))
caso("aba!A1:O1", pm.intervalo("tickets!A1:O1") == ("tickets", 0, 0, 0, 14))
caso("célula única", pm.intervalo("x!C7") == ("x", 6, 2, 6, 2))
caso("aba sozinha", pm.intervalo("x") == ("x", 0, 0, None, None))
caso("coluna de duas letras", pm._col_indice("AA") == 26 and pm._col_letras(26) == "AA")

print("\nUSER_ENTERED simulado")
caso("apóstrofo preserva texto", pm.como_digitado("'0995") == "0995")
caso("dígitos sem apóstrofo viram número", pm.como_digitado("0995") == 995)
caso("hash só de dígitos sem apóstrofo perde o zero", pm.como_digitado("0085103674676451") == 85103674676451)
caso("fórmula fica PENDENTE", pm.como_digitado("=1+1") == pm.PENDENTE)
caso("data ISO continua o mesmo texto", pm.como_digitado("2026-04-28") == "2026-04-28")
caso("número passa direto", pm.como_digitado(12.5) == 12.5)
caso("aviso de zero à esquerda", len(pm.avisos_de_valor([["0995", "'0995", "abc"]])) == 1)

print("\ncarregar")
try:
    pm.read(ID, "transacoes!A:D")
    caso("sem snapshot, leitura recusa com a instrução de export", False)
except pm.ErroPlanilha as exc:
    caso("sem snapshot, leitura recusa com a instrução de export", "download_file_content" in str(exc))
r = pm.carregar(ID, gravar("h.json", montar_xlsx(BASE, TEXTOS), harness="json"))
caso("aceita o JSON do harness", r["abas"] == {"transacoes": 3, "saldos": 2})
caso("título vem do retorno do conector", pm.info(ID)["titulo"] == "Teste")
r = pm.carregar(ID, gravar("h2.json", montar_xlsx(BASE, TEXTOS), harness="lista"))
caso("aceita o retorno embrulhado em lista de blocos", r["abas"]["transacoes"] == 3)
caso("read recorta e devolve como a API", pm.read(ID, "transacoes!A2:B3")["valores"]
     == [["abc123", "2026-04-26"], ["def456", "2026-04-27"]])

print("\na fila")
pm.append(ID, "transacoes!A:D", [["'0ff1ce", "2026-10-01", "2026-10", "-3.20"]])
v = pm.read(ID, "transacoes!A:D")["valores"]
caso("leitura enxerga o append pendente (dedup do próximo import)", v[-1] == ["0ff1ce", "2026-10-01", "2026-10", -3.2], repr(v[-1]))
pm.write(ID, "saldos!A2:D2", [["n26", "=ROUND(C2-D2, 2)", True, "'0995"]])
caso("fórmula pendente lê como PENDENTE, nunca zero", pm.read(ID, "saldos!B2")["valores"] == [[pm.PENDENTE]])
try:
    float(pm.PENDENTE)
    caso("PENDENTE não converte para número", False)
except ValueError:
    caso("PENDENTE não converte para número", True)
grande = [[f"'h{i}", "2026-10-02", "2026-10", "1"] for i in range(250)]
pm.append(ID, "transacoes!A:D", grande)
fila = pm.operacoes(ID)
caso("append grande partido em operações de 100", [len(o["values"]) for o in fila if o["op"] == "append"][1:] == [100, 100, 50])
ch = pm.chamada_mcp(ID, fila[0])
caso("chamada MCP com o nome da ferramenta e os argumentos", ch["tool"] == "mcp__Google_Sheets__append_values"
     and ch["args"]["range"] == "transacoes!A:D")
try:
    pm.carregar(ID, xlsx)
    caso("com fila pendente, carregar sem --apos-escrita recusa", False)
except pm.ErroPlanilha:
    caso("com fila pendente, carregar sem --apos-escrita recusa", True)

print("\nconferência pós-escrita")
base = json.loads((TMP / "dados" / ID / "base.json").read_text())


def planilha_depois(mexer=None) -> dict:
    """O que a planilha devolveria se a fila tivesse sido executada direito."""
    abas = json.loads(json.dumps(base["abas"]))
    for op in pm.operacoes(ID):
        pm.aplicar(abas, op)
    abas["saldos"][1][1] = 0  # a fórmula calculou
    if mexer:
        mexer(abas)
    return {"abas": abas}


fila = pm.operacoes(ID)
caso("fila executada direito confere sem problema", pm.conferir(base, fila, planilha_depois()) == [])


def perde_linha(abas):
    abas["transacoes"].pop()


caso("append que não chegou é pego", any("não encontrada" in p for p in
                                          pm.conferir(base, fila, planilha_depois(perde_linha))))


def come_zero(abas):
    abas["saldos"][1][3] = 995


caso("zero à esquerda comido na gravação é pego", any("saldos!D2" in p for p in
                                                      pm.conferir(base, fila, planilha_depois(come_zero))))


def formula_erro(abas):
    abas["saldos"][1][1] = "#REF!"


caso("fórmula que deu erro é pega", any("saldos!B2" in p for p in
                                        pm.conferir(base, fila, planilha_depois(formula_erro))))


def linha_no_meio(abas):
    ultima = abas["transacoes"].pop()
    abas["transacoes"].insert(4, ultima)


caso("append em outra posição não é falso alarme", pm.conferir(base, fila, planilha_depois(linha_no_meio)) == [])

clear_base = {"abas": {"saldos": [["conta"], ["a", 1], ["b", 2], ["c", 3]]}}
fila_clear = [{"op": "clear", "ranges": ["saldos!A2:F10000"]},
              {"op": "write", "range": "saldos!A2:B3", "values": [["x", "1"], ["y", "2"]]}]
caso("clear + write que deixa sobra limpa confere",
     pm.conferir(clear_base, fila_clear, {"abas": {"saldos": [["conta"], ["x", 1], ["y", 2]]}}) == [])
caso("clear que não limpou a sobra é pego",
     any("saldos!A4" in p for p in pm.conferir(
         clear_base, fila_clear, {"abas": {"saldos": [["conta"], ["x", 1], ["y", 2], ["c", 3]]}})))

itens_base = {"abas": {"ticket_itens": [["ticket", "total"]]}}
fila_inteiro = [{"op": "append", "range": "ticket_itens!A:B", "values": [["'t1", 5.0]]}]
caso("append de float inteiro (5.0) confere contra o 5 que o xlsx devolve",
     pm.conferir(itens_base, fila_inteiro,
                 {"abas": {"ticket_itens": [["ticket", "total"], ["t1", 5]]}}) == [])
caso("append de float inteiro ainda pega valor errado",
     pm.conferir(itens_base, fila_inteiro,
                 {"abas": {"ticket_itens": [["ticket", "total"], ["t1", 6]]}}) != [])

print("\ncarregar --apos-escrita")
depois = planilha_depois()
r = pm.carregar(ID, gravar("depois.xlsx", exportar(depois["abas"])), apos_escrita=True)
caso("export de depois confere e arquiva a fila", r["problemas"] == [] and r["conferidas"] == len(fila)
     and "conferida" in r["arquivo_fila"], repr(r["problemas"][:3]))
caso("fila vazia depois de conferida", pm.operacoes(ID) == [])
caso("snapshot novo já sem PENDENTE", pm.read(ID, "saldos!B2")["valores"] == [[0]])

pm.write(ID, "saldos!D2", [["'0995"]])
estragada = json.loads(json.dumps(depois["abas"]))
estragada["saldos"][1][3] = 995
r = pm.carregar(ID, gravar("ruim.xlsx", exportar(estragada)), apos_escrita=True)
caso("divergência sai com problema e a fila arquivada como divergente",
     r["problemas"] and "divergente" in r["arquivo_fila"] and pm.operacoes(ID) == [])

pm.write(ID, "saldos!D2", [["x"]])
caso("descartar esvazia a fila", pm.descartar(ID) == 1 and pm.operacoes(ID) == [])

print("\nbackend do ledger")
import ledger  # noqa: E402

caso("padrão é mcp", ledger.backend() == "mcp" and ledger.sheets() is pm)
os.environ["SECOND_BRAIN_LEDGER_BACKEND"] = "gsuite"
caso("gsuite continua selecionável", ledger.backend() == "gsuite")
os.environ["SECOND_BRAIN_LEDGER_BACKEND"] = "mcp"

print(f"\n{CASOS - len(FALHAS)}/{CASOS} casos passaram")
sys.exit(1 if FALHAS else 0)
