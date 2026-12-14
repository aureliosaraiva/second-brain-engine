"""Google Docs da conta pessoal — ler, criar e acrescentar texto.

A API do Docs é um modelo de documento estruturado, não markdown: ler exige
caminhar a árvore de `body.content`, e escrever exige `batchUpdate` com
índices. Só o mínimo útil está exposto aqui — formatação rica não é o que este
sistema precisa.
"""

from __future__ import annotations

from common import truncate


def _service():
    import auth

    return auth.service("docs", "v1")


def _walk(elements: list[dict]) -> str:
    """Achata a árvore do documento em texto."""
    partes: list[str] = []
    for element in elements or []:
        if "paragraph" in element:
            for run in element["paragraph"].get("elements", []):
                texto = run.get("textRun", {}).get("content")
                if texto:
                    partes.append(texto)
        elif "table" in element:
            for row in element["table"].get("tableRows", []):
                celulas = [
                    _walk(cell.get("content", [])).strip()
                    for cell in row.get("tableCells", [])
                ]
                partes.append(" | ".join(celulas) + "\n")
        elif "tableOfContents" in element:
            partes.append(_walk(element["tableOfContents"].get("content", [])))
    return "".join(partes)


def _limpar(texto: str) -> str:
    """Troca os caracteres de controle do Docs por quebra de linha.

    Quebra de página e de coluna vêm como `\\x0b` dentro do próprio textRun, e
    quebra de seção como `\\x0c`. Sair com esses bytes crus suja tudo que
    consome o texto depois — LLM, índice de busca, arquivo do cofre.
    """
    import re

    texto = texto.replace("\x0b", "\n").replace("\x0c", "\n")
    # Referência de nota de rodapé e caractere de objeto embutido não têm
    # representação textual útil.
    texto = texto.replace("\x02", "").replace("￼", "")
    return re.sub(r"\n{3,}", "\n\n", texto)


def read(document_id: str, *, max_chars: int = 20000) -> dict:
    api = _service()
    doc = api.documents().get(documentId=document_id).execute()
    texto = _limpar(_walk(doc.get("body", {}).get("content", [])))
    return {
        "id": document_id,
        "titulo": doc.get("title"),
        "truncado": len(texto) > max_chars,
        "conteudo": texto[:max_chars],
    }


def create(title: str, body: str = "") -> dict:
    api = _service()
    doc = api.documents().create(body={"title": title}).execute()
    document_id = doc.get("documentId")
    if body:
        api.documents().batchUpdate(
            documentId=document_id,
            # índice 1 é o começo do corpo; 0 é o início do documento e a API
            # recusa escrita lá.
            body={"requests": [{"insertText": {"location": {"index": 1}, "text": body}}]},
        ).execute()
    return {
        "id": document_id,
        "titulo": doc.get("title"),
        "link": f"https://docs.google.com/document/d/{document_id}/edit",
    }


def append(document_id: str, text: str) -> dict:
    """Acrescenta ao fim. `endOfSegmentLocation` evita calcular índice na mão."""
    api = _service()
    api.documents().batchUpdate(
        documentId=document_id,
        body={"requests": [{"insertText": {"endOfSegmentLocation": {}, "text": text}}]},
    ).execute()
    return {"id": document_id, "acrescentado": len(text)}


def render_read(data: dict) -> str:
    head = data["titulo"] or "(sem título)"
    if data.get("truncado"):
        head += "  [truncado]"
    return f"{head}\n\n{data['conteudo']}"


def render_created(data: dict) -> str:
    return f"criado: {data['titulo']}\nid {data['id']}\n{data['link']}"
