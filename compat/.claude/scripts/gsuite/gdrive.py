"""Google Drive da conta pessoal — buscar, ler, exportar, enviar.

O escopo é o `drive` completo. `drive.file` só enxerga o que o próprio app
criou, o que não serve para ler uma planilha de finanças que já existe.
"""

from __future__ import annotations

import io
from pathlib import Path

from common import dual_datetime, truncate

# Arquivo nativo do Google não tem bytes para baixar — tem de ser exportado.
EXPORT_AS = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
    "application/vnd.google-apps.script": "application/vnd.google-apps.script+json",
}

TIPO_CURTO = {
    "application/vnd.google-apps.document": "doc",
    "application/vnd.google-apps.spreadsheet": "sheet",
    "application/vnd.google-apps.presentation": "slides",
    "application/vnd.google-apps.folder": "pasta",
    "application/pdf": "pdf",
    # Os MIME do Office têm 70+ caracteres e destroem o alinhamento da lista.
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/msword": "doc(w)",
    "application/zip": "zip",
}


def _service():
    import auth

    return auth.service("drive", "v3")


def _summarize(item: dict) -> dict:
    mime = item.get("mimeType", "")
    return {
        "id": item.get("id"),
        "nome": item.get("name"),
        "tipo": TIPO_CURTO.get(mime, (mime.split("/")[-1][:12] if mime else "?")),
        "mime": mime,
        "modificado": dual_datetime(item.get("modifiedTime")),
        "tamanho": int(item["size"]) if item.get("size") else None,
        "link": item.get("webViewLink"),
    }


FIELDS = "files(id,name,mimeType,modifiedTime,size,webViewLink)"


def search(query: str, limit: int = 20, *, full_query: bool = False) -> list[dict]:
    """Busca por nome, ou por expressão crua do Drive com `--query-crua`.

    A sintaxe do Drive é própria (`name contains 'x' and trashed = false`);
    escapar aspas simples no termo é obrigatório ou a expressão quebra.
    """
    api = _service()
    if full_query:
        expression = query
    else:
        safe = query.replace("\\", "\\\\").replace("'", "\\'")
        expression = f"name contains '{safe}' and trashed = false"
    found = (
        api.files()
        .list(q=expression, pageSize=min(limit, 100), fields=FIELDS, orderBy="modifiedTime desc")
        .execute()
        .get("files", [])
    )
    return [_summarize(item) for item in found]


def recent(limit: int = 20) -> list[dict]:
    api = _service()
    found = (
        api.files()
        .list(q="trashed = false", pageSize=min(limit, 100), fields=FIELDS,
              orderBy="modifiedTime desc")
        .execute()
        .get("files", [])
    )
    return [_summarize(item) for item in found]


def metadata(file_id: str) -> dict:
    api = _service()
    item = api.files().get(
        fileId=file_id, fields="id,name,mimeType,modifiedTime,size,webViewLink,parents,owners"
    ).execute()
    return _summarize(item)


def read(file_id: str, *, max_chars: int = 20000) -> dict:
    """Conteúdo como texto. Exporta nativo do Google, baixa o resto."""
    from googleapiclient.http import MediaIoBaseDownload

    api = _service()
    info = api.files().get(fileId=file_id, fields="id,name,mimeType").execute()
    mime = info.get("mimeType", "")

    if mime in EXPORT_AS:
        request = api.files().export_media(fileId=file_id, mimeType=EXPORT_AS[mime])
    elif mime.startswith("application/vnd.google-apps."):
        return {
            "id": file_id,
            "nome": info.get("name"),
            "mime": mime,
            "erro": f"tipo nativo do Google sem exportação de texto: {mime}",
        }
    else:
        request = api.files().get_media(fileId=file_id)

    buffer = io.BytesIO()
    downloader = MediaIoBaseDownload(buffer, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    raw = buffer.getvalue()
    text = raw.decode("utf-8", errors="replace")
    truncado = len(text) > max_chars
    return {
        "id": file_id,
        "nome": info.get("name"),
        "mime": mime,
        "truncado": truncado,
        "conteudo": text[:max_chars],
    }


def download(file_id: str, destination: str) -> dict:
    from googleapiclient.http import MediaIoBaseDownload

    api = _service()
    info = api.files().get(fileId=file_id, fields="id,name,mimeType").execute()
    mime = info.get("mimeType", "")
    request = (
        api.files().export_media(fileId=file_id, mimeType=EXPORT_AS[mime])
        if mime in EXPORT_AS
        else api.files().get_media(fileId=file_id)
    )
    target = Path(destination).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as handle:
        downloader = MediaIoBaseDownload(handle, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    return {"id": file_id, "nome": info.get("name"), "salvo_em": str(target),
            "bytes": target.stat().st_size}


def upload(path: str, *, folder_id: str | None = None, name: str | None = None) -> dict:
    from googleapiclient.http import MediaFileUpload

    api = _service()
    source = Path(path).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"arquivo não encontrado: {source}")
    body = {"name": name or source.name}
    if folder_id:
        body["parents"] = [folder_id]
    media = MediaFileUpload(str(source), resumable=True)
    created = api.files().create(
        body=body, media_body=media, fields="id,name,mimeType,modifiedTime,size,webViewLink"
    ).execute()
    return _summarize(created)


def render_list(items: list[dict]) -> str:
    if not items:
        return "nenhum arquivo"
    lines = []
    for item in items:
        lines.append(f"[{item['tipo']:6}] {truncate(item['nome'] or '', 70)}")
        lines.append(f"           id {item['id']} · {item['modificado']}")
    return "\n".join(lines)


def render_read(data: dict) -> str:
    if data.get("erro"):
        return f"{data['nome']}: {data['erro']}"
    head = f"{data['nome']}  ({data['mime']})"
    if data.get("truncado"):
        head += "  [truncado]"
    return f"{head}\n\n{data['conteudo']}"
