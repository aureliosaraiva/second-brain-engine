#!/usr/bin/env python3
"""A planilha do ledger pelos conectores MCP — snapshot para ler, outbox para gravar.

Por que existe (F4 do plano cloud): na cloud não há OAuth próprio da conta
pessoal. O Sheets só existe pelo conector MCP, que vive na sessão do agente e
não em disco — nenhum script consegue chamá-lo. O ciclo fica de duas mãos, no
mesmo desenho das Fases 10.9 e 10.10:

1. **Ler**: o agente exporta a planilha inteira como xlsx
   (`Google_Drive__download_file_content`), o harness grava o retorno em disco,
   e `ledger.py snapshot <arquivo>` converte em JSON. Os bytes nunca passam pela
   janela do modelo. Uma chamada traz as nove abas; o `get_values` traria uma
   por vez, com data como serial e número como string.
2. **Gravar**: `write`/`append`/`clear` não tocam a rede. Viram operações numa
   fila (`outbox.ndjson`), que `ledger.py outbox` imprime já no formato da
   chamada MCP. O agente executa na ordem.
3. **Conferir**: o agente exporta de novo e carrega com
   `ledger.py snapshot <arquivo> --apos-escrita`. O estado esperado é o snapshot
   de antes com a fila aplicada por cima; toda célula que a fila tocou é
   comparada com o que a planilha devolveu. Só então a fila é arquivada.

**A interface é a do `gsuite/gsheets.py`** (`read`, `write`, `append`, `clear`,
`info`, `add_sheet`), para que `ledger.py`, `nubank.py`, `mercadona.py` e
`wise.py` não precisem saber qual backend está por baixo.

**Leitura enxerga a fila.** Entre gravar e conferir, toda leitura devolve o
snapshot com as operações pendentes aplicadas — senão o dedup por hash de um
segundo `import` não veria o primeiro e duplicaria tudo. Fórmula pendente não
tem valor calculado: lê-se como `PENDENTE`, que não converte para número, para
que nenhuma soma de controle passe por zero sem ter sido calculada.

Só biblioteca padrão: o xlsx é um zip de XML, e uma dependência a mais pede
aprovação e baixa coisa em todo container novo.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import sys
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
DADOS = Path(os.environ.get("SECOND_BRAIN_PLANILHA_DIR", ROOT / ".claude" / "data" / "planilha"))

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PENDENTE = "PENDENTE"
# Operação grande demais vira argumento de ferramenta que o modelo tem de copiar.
# 100 linhas é o que cabe sem virar o gargalo — e a conferência pega o que errar.
LINHAS_POR_OPERACAO = 100
SNAPSHOT_VELHO = timedelta(hours=6)

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "pr": "http://schemas.openxmlformats.org/package/2006/relationships"}
# Formatos de data embutidos do Excel (numFmtId), os que não vêm em <numFmts>.
DATAS_EMBUTIDAS = set(range(14, 23)) | {45, 46, 47}


class ErroPlanilha(RuntimeError):
    pass


# --- xlsx → grade -------------------------------------------------------------


def _formato_de_data(codigo: str) -> str | None:
    """`yyyy-mm-dd` → `%Y-%m-%d`; mês sem dia → `%Y-%m`; o resto não é data.

    Medido em 2026-10-31: o export grava `yyyy-m` onde o Sheets mostra
    `2024-10`, então o mês sai sempre com dois dígitos — é o que a leitura
    `FORMATTED_STRING` do caminho antigo devolvia.
    """
    limpo = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", codigo.lower())
    if "y" not in limpo and "d" not in limpo:
        return None
    return "%Y-%m-%d" if "d" in limpo else "%Y-%m"


def _serial_para_texto(serial: float, formato: str) -> str:
    return (datetime(1899, 12, 30) + timedelta(days=float(serial))).strftime(formato)


def _numero(texto: str):
    valor = float(texto)
    return int(valor) if valor.is_integer() and "e" not in texto.lower() else valor


def _col_indice(letras: str) -> int:
    n = 0
    for ch in letras:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _col_letras(indice: int) -> str:
    s, n = "", indice + 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def ler_xlsx(caminho: Path) -> dict:
    """Devolve {"abas": {nome: [[valor, …], …]}, "ordem": [nomes]}.

    Valores como o `UNFORMATTED_VALUE` + `FORMATTED_STRING` do caminho antigo:
    número como número, texto como texto, data como texto formatado, fórmula
    pelo valor em cache.
    """
    with zipfile.ZipFile(caminho) as z:
        nomes = set(z.namelist())
        compartilhadas: list[str] = []
        if "xl/sharedStrings.xml" in nomes:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
                compartilhadas.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))

        formatos_data: dict[int, str] = {}
        if "xl/styles.xml" in nomes:
            estilos = ET.fromstring(z.read("xl/styles.xml"))
            custom = {int(f.get("numFmtId")): f.get("formatCode", "")
                      for f in estilos.findall("m:numFmts/m:numFmt", NS)}
            for i, xf in enumerate(estilos.findall("m:cellXfs/m:xf", NS)):
                fid = int(xf.get("numFmtId", "0"))
                if fid in custom:
                    fmt = _formato_de_data(custom[fid])
                elif fid in DATAS_EMBUTIDAS:
                    fmt = "%Y-%m-%d"
                else:
                    fmt = None
                if fmt:
                    formatos_data[i] = fmt

        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        alvo = {r.get("Id"): r.get("Target") for r in rels.findall("pr:Relationship", NS)}
        abas, ordem = {}, []
        for sheet in wb.findall("m:sheets/m:sheet", NS):
            nome = sheet.get("name")
            caminho_aba = alvo[sheet.get(f"{{{NS['r']}}}id")].lstrip("/")
            if not caminho_aba.startswith("xl/"):
                caminho_aba = "xl/" + caminho_aba
            abas[nome] = _ler_aba(z.read(caminho_aba), compartilhadas, formatos_data)
            ordem.append(nome)
    return {"abas": abas, "ordem": ordem}


def _ler_aba(xml: bytes, compartilhadas: list[str], formatos_data: dict[int, str]) -> list[list]:
    grade: list[list] = []
    for row in ET.fromstring(xml).iter(f"{{{NS['m']}}}row"):
        r = int(row.get("r")) - 1
        for c in row.findall("m:c", NS):
            ref = c.get("r")
            col = _col_indice(re.match(r"[A-Z]+", ref).group(0))
            tipo = c.get("t", "n")
            v = c.find("m:v", NS)
            if tipo == "inlineStr":
                valor = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
            elif v is None or v.text is None:
                continue
            elif tipo == "s":
                valor = compartilhadas[int(v.text)]
            elif tipo == "b":
                valor = v.text == "1"
            elif tipo in ("str", "e"):
                valor = v.text
            else:
                fmt = formatos_data.get(int(c.get("s", "0")))
                valor = _serial_para_texto(float(v.text), fmt) if fmt else _numero(v.text)
            _pôr(grade, r, col, valor)
    return _aparar(grade)


def _pôr(grade: list[list], r: int, c: int, valor) -> None:
    while len(grade) <= r:
        grade.append([])
    linha = grade[r]
    while len(linha) <= c:
        linha.append(None)
    linha[c] = valor


def _vazio(v) -> bool:
    return v is None or v == ""


def _aparar(grade: list[list]) -> list[list]:
    for linha in grade:
        while linha and _vazio(linha[-1]):
            linha.pop()
    while grade and not grade[-1]:
        grade.pop()
    return grade


# --- intervalo A1 -------------------------------------------------------------


def intervalo(a1: str) -> tuple[str, int, int, int | None, int | None]:
    """`aba!A2:F10` → (aba, linha0, col0, linha1|None, col1|None), índices base 0.

    `aba!A:M` deixa a linha final aberta; `aba` sozinha é a aba inteira.
    """
    if "!" in a1:
        aba, ref = a1.rsplit("!", 1)
    else:
        aba, ref = a1, ""
    aba = aba.strip("'")
    if not ref:
        return aba, 0, 0, None, None
    partes = ref.split(":")
    m0 = re.fullmatch(r"([A-Z]*)(\d*)", partes[0])
    m1 = re.fullmatch(r"([A-Z]*)(\d*)", partes[-1])
    if not m0 or not m1:
        raise ErroPlanilha(f"intervalo A1 não reconhecido: {a1!r}")
    l0 = int(m0.group(2)) - 1 if m0.group(2) else 0
    c0 = _col_indice(m0.group(1)) if m0.group(1) else 0
    l1 = int(m1.group(2)) - 1 if m1.group(2) else None
    c1 = _col_indice(m1.group(1)) if m1.group(1) else None
    if len(partes) == 1 and m0.group(2):
        l1 = l0
    return aba, l0, c0, l1, c1


def recortar(grade: list[list], a1: str) -> list[list]:
    _, l0, c0, l1, c1 = intervalo(a1)
    fim = len(grade) - 1 if l1 is None else min(l1, len(grade) - 1)
    saida = []
    for r in range(l0, fim + 1):
        linha = grade[r] if r < len(grade) else []
        corte = linha[c0:] if c1 is None else linha[c0:c1 + 1]
        saida.append(["" if v is None else v for v in corte])
    # Como a API: linha vazia no meio continua, as do fim somem.
    for linha in saida:
        while linha and linha[-1] == "":
            linha.pop()
    while saida and not saida[-1]:
        saida.pop()
    return saida


# --- USER_ENTERED, simulado ---------------------------------------------------

_NUMERO = re.compile(r"-?\d+(\.\d+)?([eE][-+]?\d+)?")


def como_digitado(valor):
    """O que o Sheets guarda quando a API grava `valor` com `USER_ENTERED`.

    Medido em 2026-10-31 contra uma planilha de teste: `'0995` → texto `0995`;
    `0995` → número `995`; `=1+1` → fórmula; `2026-04-28` e `2026-04` → data,
    que a leitura devolve com o mesmo texto.
    """
    if not isinstance(valor, str):
        return valor
    if valor.startswith("'"):
        return valor[1:]
    if valor.startswith("="):
        return PENDENTE
    if _NUMERO.fullmatch(valor.strip()):
        return _numero(valor.strip())
    return valor


def avisos_de_valor(valores: list[list]) -> list[str]:
    """Zero à esquerda sem apóstrofo — o gotcha que custou três superfícies."""
    avisos = []
    for linha in valores:
        for v in linha:
            if isinstance(v, str) and re.fullmatch(r"0\d+", v):
                avisos.append(f"{v!r} sem apóstrofo vira o número {int(v)}")
    return avisos


# --- armazenamento ------------------------------------------------------------


def _dir(spreadsheet_id: str) -> Path:
    return DADOS / spreadsheet_id


def _arq(spreadsheet_id: str, nome: str) -> Path:
    return _dir(spreadsheet_id) / nome


def instrucao_export(spreadsheet_id: str) -> str:
    return ("exporte a planilha com mcp__Google_Drive__download_file_content "
            f'{{"fileId": "{spreadsheet_id}", "exportMimeType": "{XLSX_MIME}"}} '
            "e carregue o arquivo que o harness gravou com "
            "`ledger.py snapshot <arquivo>`")


def carregar_snapshot_json(spreadsheet_id: str) -> dict:
    arq = _arq(spreadsheet_id, "snapshot.json")
    if not arq.exists():
        raise ErroPlanilha(f"sem snapshot de {spreadsheet_id}: {instrucao_export(spreadsheet_id)}")
    dados = json.loads(arq.read_text())
    idade = datetime.now(timezone.utc) - datetime.fromisoformat(dados["carregado_em"])
    if idade > SNAPSHOT_VELHO:
        print(f"! snapshot de {spreadsheet_id} tem {idade.total_seconds() / 3600:.1f} h — "
              "se alguém editou a planilha desde então, a leitura está velha", file=sys.stderr)
    return dados


def operacoes(spreadsheet_id: str) -> list[dict]:
    arq = _arq(spreadsheet_id, "outbox.ndjson")
    if not arq.exists():
        return []
    return [json.loads(l) for l in arq.read_text().splitlines() if l.strip()]


def _enfileirar(spreadsheet_id: str, op: dict) -> dict:
    snap = _arq(spreadsheet_id, "snapshot.json")
    if not snap.exists():
        raise ErroPlanilha(f"gravar exige snapshot: {instrucao_export(spreadsheet_id)}")
    base = _arq(spreadsheet_id, "base.json")
    if not operacoes(spreadsheet_id):
        shutil.copyfile(snap, base)  # o "antes", contra o qual a conferência mede
    fila = operacoes(spreadsheet_id)
    op = {"n": len(fila) + 1, "criado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
          "origem": " ".join(Path(a).name if i == 0 else a for i, a in enumerate(sys.argv))[:200],
          **op}
    with _arq(spreadsheet_id, "outbox.ndjson").open("a") as fh:
        fh.write(json.dumps(op, ensure_ascii=False) + "\n")
    for aviso in avisos_de_valor(op.get("values", [])):
        print(f"! {aviso}", file=sys.stderr)
    return op


# --- aplicar a fila sobre a grade --------------------------------------------


def _ultima_linha_cheia(grade: list[list]) -> int:
    for r in range(len(grade) - 1, -1, -1):
        if any(not _vazio(v) for v in grade[r]):
            return r
    return -1


def aplicar(abas: dict, op: dict, tocadas: dict | None = None) -> None:
    """Aplica uma operação da fila. `tocadas` coleta (aba → {(r, c): tipo})."""
    def marcar(aba, r, c, tipo):
        if tocadas is not None:
            tocadas.setdefault(aba, {})[(r, c)] = tipo

    tipo = op["op"]
    if tipo == "add_sheet":
        for nome in op["abas"]:
            abas.setdefault(nome, [])
        return
    if tipo == "clear":
        for a1 in op["ranges"]:
            aba, l0, c0, l1, c1 = intervalo(a1)
            grade = abas.setdefault(aba, [])
            fim = len(grade) - 1 if l1 is None else min(l1, len(grade) - 1)
            for r in range(l0, fim + 1):
                linha = grade[r]
                ultima = len(linha) - 1 if c1 is None else min(c1, len(linha) - 1)
                for c in range(c0, ultima + 1):
                    linha[c] = None
                    marcar(aba, r, c, "clear")
            _aparar(grade)
        return
    aba, l0, c0, _, _ = intervalo(op["range"])
    grade = abas.setdefault(aba, [])
    if tipo == "append":
        l0 = _ultima_linha_cheia(grade) + 1
    for i, linha in enumerate(op["values"]):
        for j, v in enumerate(linha):
            if v is None:
                continue
            _pôr(grade, l0 + i, c0 + j, como_digitado(v))
            marcar(aba, l0 + i, c0 + j, tipo)
    _aparar(grade)


def visao(spreadsheet_id: str) -> dict:
    """Snapshot + fila pendente: o que a planilha vai ser depois de gravada."""
    dados = carregar_snapshot_json(spreadsheet_id)
    for op in operacoes(spreadsheet_id):
        aplicar(dados["abas"], op)
    return dados


# --- a interface do gsheets ---------------------------------------------------


def info(spreadsheet_id: str) -> dict:
    dados = visao(spreadsheet_id)
    return {"id": spreadsheet_id, "titulo": dados.get("titulo"),
            "abas": [{"nome": nome, "id": None, "linhas": len(dados["abas"][nome]),
                      "colunas": max((len(l) for l in dados["abas"][nome]), default=0)}
                     for nome in dados["ordem"] + [n for n in dados["abas"] if n not in dados["ordem"]]]}


def read(spreadsheet_id: str, range_a1: str | None = None) -> dict:
    dados = visao(spreadsheet_id)
    if not range_a1:
        range_a1 = dados["ordem"][0]
    aba = intervalo(range_a1)[0]
    if aba not in dados["abas"]:
        raise ErroPlanilha(f"aba {aba!r} não existe no snapshot")
    valores = recortar(dados["abas"][aba], range_a1)
    return {"id": spreadsheet_id, "intervalo": range_a1, "linhas": len(valores), "valores": valores}


def write(spreadsheet_id: str, range_a1: str, values: list[list]) -> dict:
    _, l0, c0, _, _ = intervalo(range_a1)
    aba = intervalo(range_a1)[0]
    for inicio in range(0, len(values), LINHAS_POR_OPERACAO):
        bloco = values[inicio:inicio + LINHAS_POR_OPERACAO]
        largura = max((len(l) for l in bloco), default=1)
        a1 = (f"{aba}!{_col_letras(c0)}{l0 + inicio + 1}:"
              f"{_col_letras(c0 + largura - 1)}{l0 + inicio + len(bloco)}")
        _enfileirar(spreadsheet_id, {"op": "write", "range": a1, "values": bloco})
    return {"id": spreadsheet_id, "intervalo": range_a1, "celulas_atualizadas": None, "na_fila": True}


def append(spreadsheet_id: str, range_a1: str, values: list[list]) -> dict:
    for inicio in range(0, len(values), LINHAS_POR_OPERACAO):
        _enfileirar(spreadsheet_id, {"op": "append", "range": range_a1,
                                     "values": values[inicio:inicio + LINHAS_POR_OPERACAO]})
    return {"id": spreadsheet_id, "intervalo": range_a1, "linhas_adicionadas": len(values), "na_fila": True}


def clear(spreadsheet_id: str, range_a1: str) -> dict:
    _enfileirar(spreadsheet_id, {"op": "clear", "ranges": [range_a1]})
    return {"id": spreadsheet_id, "intervalo_limpo": range_a1, "na_fila": True}


def add_sheet(spreadsheet_id: str, names: list[str]) -> dict:
    existentes = set(visao(spreadsheet_id)["abas"])
    faltando = [n for n in names if n not in existentes]
    if faltando:
        _enfileirar(spreadsheet_id, {"op": "add_sheet", "abas": faltando})
    return {"id": spreadsheet_id, "criadas": faltando,
            "ja_existiam": [n for n in names if n in existentes]}


# --- a fila como chamadas MCP -------------------------------------------------


def chamada_mcp(spreadsheet_id: str, op: dict) -> dict:
    tipo = op["op"]
    if tipo == "write":
        return {"tool": "mcp__Google_Sheets__update_values",
                "args": {"spreadsheetId": spreadsheet_id, "range": op["range"], "values": op["values"]}}
    if tipo == "append":
        return {"tool": "mcp__Google_Sheets__append_values",
                "args": {"spreadsheetId": spreadsheet_id, "range": op["range"], "values": op["values"]}}
    if tipo == "clear":
        return {"tool": "mcp__Google_Sheets__batch_clear_values",
                "args": {"spreadsheetId": spreadsheet_id, "ranges": op["ranges"]}}
    if tipo == "add_sheet":
        return {"tool": "mcp__Google_Sheets__update_spreadsheet",
                "args": {"spreadsheetId": spreadsheet_id,
                         "requests": [{"addSheet": {"properties": {"title": n}}} for n in op["abas"]]}}
    raise ErroPlanilha(f"operação desconhecida: {tipo}")


def descartar(spreadsheet_id: str) -> int:
    fila = operacoes(spreadsheet_id)
    if fila:
        _arquivar(spreadsheet_id, "descartada")
    return len(fila)


def _arquivar(spreadsheet_id: str, rotulo: str) -> Path | None:
    arq = _arq(spreadsheet_id, "outbox.ndjson")
    if not arq.exists():
        return None
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destino = _arq(spreadsheet_id, f"outbox-{ts}-{rotulo}.ndjson")
    arq.rename(destino)
    base = _arq(spreadsheet_id, "base.json")
    if base.exists():
        base.unlink()
    return destino


# --- carregar e conferir ------------------------------------------------------


def extrair_xlsx(origem: Path, destino: Path) -> None:
    """Aceita o xlsx cru ou o retorno do harness (JSON com `content` em base64)."""
    bruto = origem.read_bytes()
    if bruto[:2] == b"PK":
        destino.write_bytes(bruto)
        return
    try:
        dados = json.loads(bruto)
    except json.JSONDecodeError as exc:
        raise ErroPlanilha(f"{origem} não é xlsx nem JSON do conector") from exc
    if isinstance(dados, list):  # [{"type": "text", "text": "{…}"}]
        textos = [b.get("text", "") for b in dados if isinstance(b, dict)]
        dados = json.loads("".join(textos))
    if not isinstance(dados, dict) or "content" not in dados:
        raise ErroPlanilha(f"{origem}: JSON sem o campo `content`")
    destino.write_bytes(base64.b64decode(dados["content"]))
    destino.with_suffix(".meta.json").write_text(json.dumps(
        {k: v for k, v in dados.items() if k != "content"}, ensure_ascii=False))


def _igual(esperado, obtido) -> bool:
    if _vazio(esperado) and _vazio(obtido):
        return True
    if esperado == PENDENTE:  # fórmula: basta ter calculado, sem erro
        return not _vazio(obtido) and not (isinstance(obtido, str) and obtido.startswith("#"))
    if isinstance(esperado, bool) or isinstance(obtido, bool):
        return esperado == obtido
    numeros = (int, float)
    if isinstance(esperado, numeros) and isinstance(obtido, numeros):
        return abs(float(esperado) - float(obtido)) < 1e-9 * max(1.0, abs(float(esperado)))
    # Tipo conta: texto "0995" contra número 995 é o zero à esquerda comido — o
    # defeito que esta conferência existe para pegar. `como_digitado` já tipou o
    # esperado como o Sheets tiparia.
    return type(esperado) is type(obtido) and esperado == obtido


def _celula(grade: list[list], r: int, c: int):
    return grade[r][c] if r < len(grade) and c < len(grade[r]) else None


def conferir(base: dict, fila: list[dict], nova: dict) -> list[str]:
    """Compara o que a fila deveria ter produzido com o que a planilha devolveu."""
    esperado = json.loads(json.dumps(base["abas"]))
    tocadas: dict = {}
    for op in fila:
        aplicar(esperado, op, tocadas)
    problemas = []

    # Append: o Sheets decide onde a tabela termina, e uma linha em branco no
    # meio muda a posição. Confere-se por presença — cada linha anexada tem de
    # aparecer na planilha nova tantas vezes a mais quanto foi anexada.
    for aba in {intervalo(op["range"])[0] for op in fila if op["op"] == "append"}:
        # O xlsx não distingue 5 de 5.0: o número volta como int se for inteiro.
        # Comparar a linha como string JSON acusava `5.0` anexado contra `5` lido
        # (medido na F5, item de 2,50 × 2). Número canônico nas duas pontas; texto
        # continua estrito, que é o que pega o zero à esquerda comido.
        def canon(v):
            if isinstance(v, float) and not isinstance(v, bool) and v.is_integer():
                return int(v)
            return v

        def chave(linha):
            return tuple(json.dumps(canon(como_digitado(v)) if v is not None else "",
                                    ensure_ascii=False) for v in linha)

        def normal(linha):
            return tuple(json.dumps(canon(v) if not _vazio(v) else "", ensure_ascii=False)
                         for v in linha)

        anexadas = Counter(chave(l) for op in fila
                           if op["op"] == "append" and intervalo(op["range"])[0] == aba
                           for l in op["values"])
        largura = max(len(k) for k in anexadas)
        antes = Counter(normal((l + [None] * largura)[:largura]) for l in base["abas"].get(aba, []))
        depois = Counter(normal((l + [None] * largura)[:largura]) for l in nova["abas"].get(aba, []))
        for linha, n in anexadas.items():
            legivel = [json.loads(k) for k in linha]
            if PENDENTE in legivel:
                continue  # linha com fórmula não tem valor previsível; a soma de controle cobre
            linha = (linha + (json.dumps(""),) * largura)[:largura]
            if depois[linha] - antes[linha] < n:
                problemas.append(f"{aba}: linha anexada não encontrada {n}×: {legivel[:5]}…")

    for aba, celulas in tocadas.items():
        grade_e, grade_n = esperado.get(aba, []), nova["abas"].get(aba, [])
        if aba not in nova["abas"]:
            problemas.append(f"{aba}: a aba não existe na planilha")
            continue
        for (r, c), tipo in sorted(celulas.items()):
            if tipo == "append":
                continue
            e, o = _celula(grade_e, r, c), _celula(grade_n, r, c)
            if tipo == "clear" and not _vazio(e):
                continue  # preenchida depois por um append, coberto acima
            if not _igual(e, o):
                problemas.append(f"{aba}!{_col_letras(c)}{r + 1}: esperado {e!r}, veio {o!r}")
    return problemas


def carregar(spreadsheet_id: str, origem: Path, apos_escrita: bool = False) -> dict:
    """Converte o export em snapshot. Com fila pendente, só com `apos_escrita`."""
    fila = operacoes(spreadsheet_id)
    if fila and not apos_escrita:
        raise ErroPlanilha(
            f"há {len(fila)} operação(ões) na fila sem conferência. Execute-as "
            "(`ledger.py outbox`) e carregue o export de depois com `--apos-escrita`; "
            "ou descarte com `ledger.py outbox --descartar`")
    pasta = _dir(spreadsheet_id)
    pasta.mkdir(parents=True, exist_ok=True)
    xlsx = pasta / "export.xlsx"
    extrair_xlsx(origem, xlsx)
    grade = ler_xlsx(xlsx)
    meta_arq = xlsx.with_suffix(".meta.json")
    titulo = json.loads(meta_arq.read_text()).get("title") if meta_arq.exists() else None
    dados = {"id": spreadsheet_id, "titulo": titulo,
             "carregado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), **grade}

    resultado = {"abas": {n: len(g) for n, g in grade["abas"].items()}, "conferidas": 0, "problemas": []}
    if fila:
        base = json.loads(_arq(spreadsheet_id, "base.json").read_text())
        resultado["problemas"] = conferir(base, fila, dados)
        resultado["conferidas"] = len(fila)
        resultado["arquivo_fila"] = str(_arquivar(
            spreadsheet_id, "conferida" if not resultado["problemas"] else "divergente"))
    _arq(spreadsheet_id, "snapshot.json").write_text(json.dumps(dados, ensure_ascii=False))
    return resultado
