"""Google Sheets da conta pessoal — ler e escrever intervalos.

Isto é a resposta ao **D7** do PRD. O MCP conectado é o do Drive, que devolve
a planilha exportada como CSV inteiro: serve para "somar a coluna de gastos do
mês", mas não para aba específica, intervalo nomeado ou escrita. Aqui a
granularidade é de célula.
"""

from __future__ import annotations

import json

from common import truncate


def _service():
    import auth

    return auth.service("sheets", "v4")


def info(spreadsheet_id: str) -> dict:
    api = _service()
    data = api.spreadsheets().get(
        spreadsheetId=spreadsheet_id,
        fields="properties.title,sheets.properties",
    ).execute()
    return {
        "id": spreadsheet_id,
        "titulo": data.get("properties", {}).get("title"),
        "abas": [
            {
                "nome": sheet["properties"]["title"],
                "id": sheet["properties"]["sheetId"],
                "linhas": sheet["properties"].get("gridProperties", {}).get("rowCount"),
                "colunas": sheet["properties"].get("gridProperties", {}).get("columnCount"),
            }
            for sheet in data.get("sheets", [])
        ],
    }


def read(spreadsheet_id: str, range_a1: str | None = None) -> dict:
    """Lê um intervalo A1. Sem intervalo, lê a primeira aba inteira."""
    api = _service()
    if not range_a1:
        detalhe = info(spreadsheet_id)
        if not detalhe["abas"]:
            return {"id": spreadsheet_id, "intervalo": None, "valores": []}
        range_a1 = detalhe["abas"][0]["nome"]
    data = api.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id,
        range=range_a1,
        valueRenderOption="UNFORMATTED_VALUE",
        dateTimeRenderOption="FORMATTED_STRING",
    ).execute()
    valores = data.get("values", [])
    return {
        "id": spreadsheet_id,
        "intervalo": data.get("range"),
        "linhas": len(valores),
        "valores": valores,
    }


def write(spreadsheet_id: str, range_a1: str, values: list[list]) -> dict:
    """Sobrescreve um intervalo. `USER_ENTERED` faz o Sheets interpretar
    fórmula e formato de data como se você tivesse digitado."""
    api = _service()
    result = api.spreadsheets().values().update(
        spreadsheetId=spreadsheet_id,
        range=range_a1,
        valueInputOption="USER_ENTERED",
        body={"values": values},
    ).execute()
    return {
        "id": spreadsheet_id,
        "intervalo": result.get("updatedRange"),
        "celulas_atualizadas": result.get("updatedCells"),
    }


def append(spreadsheet_id: str, range_a1: str, values: list[list]) -> dict:
    """Acrescenta linhas ao fim da tabela que contém o intervalo."""
    api = _service()
    result = api.spreadsheets().values().append(
        spreadsheetId=spreadsheet_id,
        range=range_a1,
        valueInputOption="USER_ENTERED",
        insertDataOption="INSERT_ROWS",
        body={"values": values},
    ).execute()
    updates = result.get("updates", {})
    return {
        "id": spreadsheet_id,
        "intervalo": updates.get("updatedRange"),
        "linhas_adicionadas": updates.get("updatedRows"),
    }


def clear(spreadsheet_id: str, range_a1: str) -> dict:
    api = _service()
    result = api.spreadsheets().values().clear(
        spreadsheetId=spreadsheet_id, range=range_a1, body={}
    ).execute()
    return {"id": spreadsheet_id, "intervalo_limpo": result.get("clearedRange")}


def create(title: str, sheet_names: list[str] | None = None) -> dict:
    api = _service()
    body: dict = {"properties": {"title": title}}
    if sheet_names:
        body["sheets"] = [{"properties": {"title": name}} for name in sheet_names]
    created = api.spreadsheets().create(
        body=body, fields="spreadsheetId,properties.title,spreadsheetUrl"
    ).execute()
    return {
        "id": created.get("spreadsheetId"),
        "titulo": created.get("properties", {}).get("title"),
        "link": created.get("spreadsheetUrl"),
    }


def add_sheet(spreadsheet_id: str, names: list[str]) -> dict:
    """Acrescenta abas a uma planilha que já existe.

    `create` só monta abas no nascimento da planilha; evolução de schema
    (uma aba nova seis meses depois) não tinha caminho. Aba já existente é
    pulada em vez de virar erro — assim o comando é idempotente e serve para
    reparar uma planilha parcialmente montada.
    """
    api = _service()
    existentes = {aba["nome"] for aba in info(spreadsheet_id)["abas"]}
    faltando = [nome for nome in names if nome not in existentes]
    if not faltando:
        return {"id": spreadsheet_id, "criadas": [], "ja_existiam": list(names)}
    api.spreadsheets().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={"requests": [{"addSheet": {"properties": {"title": nome}}} for nome in faltando]},
    ).execute()
    return {
        "id": spreadsheet_id,
        "criadas": faltando,
        "ja_existiam": [nome for nome in names if nome in existentes],
    }


def parse_values(raw: str) -> list[list]:
    """Aceita JSON (`[[1,2],[3,4]]`) ou CSV simples separado por `;` e `,`."""
    text = raw.strip()
    if text.startswith("["):
        data = json.loads(text)
        if data and not isinstance(data[0], list):
            data = [data]
        return data
    return [[cell.strip() for cell in row.split(",")] for row in text.split(";")]


def render_read(data: dict) -> str:
    valores = data.get("valores") or []
    if not valores:
        return f"{data.get('intervalo') or '?'}: vazio"
    largura = max(len(row) for row in valores)
    colunas = [
        max((len(str(row[index])) if index < len(row) else 0) for row in valores)
        for index in range(largura)
    ]
    colunas = [min(largura_col, 28) for largura_col in colunas]
    linhas = [f"{data['intervalo']} — {data['linhas']} linha(s)", ""]
    for row in valores:
        celulas = [
            truncate(str(row[index]) if index < len(row) else "", colunas[index]).ljust(
                colunas[index]
            )
            for index in range(largura)
        ]
        linhas.append(" | ".join(celulas).rstrip())
    return "\n".join(linhas)


def render_info(data: dict) -> str:
    linhas = [f"{data['titulo']}  ({data['id']})", ""]
    for aba in data["abas"]:
        linhas.append(f"  {aba['nome']}  — {aba['linhas']}x{aba['colunas']}  (id {aba['id']})")
    return "\n".join(linhas)
