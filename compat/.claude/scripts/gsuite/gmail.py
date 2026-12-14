"""Gmail da conta pessoal — ler, buscar, rotular e rascunhar.

**Não existe subcomando de envio, e isso é deliberado.** A regra do projeto é
"rascunho sim, envio não": o agente prepara, o Aurelio manda. O escopo OAuth
`gmail.modify` *permitiria* enviar — o Google não oferece escopo que separe as
duas coisas —, então a garantia mora aqui e no hook da Fase 7, não no consent
screen. Não adicione um `send` sem revisar essa decisão.
"""

from __future__ import annotations

import base64
from email.message import EmailMessage

from common import dual_datetime, truncate


def _service():
    import auth

    return auth.service("gmail", "v1")


def _header(payload: dict, name: str) -> str:
    for item in payload.get("headers", []):
        if item.get("name", "").lower() == name.lower():
            return item.get("value", "")
    return ""


def _body_text(payload: dict) -> str:
    """Extrai o texto de uma mensagem MIME, preferindo text/plain."""
    mime = payload.get("mimeType", "")
    data = payload.get("body", {}).get("data")
    if mime == "text/plain" and data:
        return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")

    parts = payload.get("parts") or []
    # Uma passada por text/plain, e só depois o fallback para HTML — o
    # multipart/alternative lista o HTML por último de propósito.
    for part in parts:
        if part.get("mimeType") == "text/plain":
            found = _body_text(part)
            if found.strip():
                return found
    for part in parts:
        found = _body_text(part)
        if found.strip():
            return found
    if mime == "text/html" and data:
        html = base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
        return _strip_html(html)
    return ""


def _strip_html(html: str) -> str:
    import re

    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    text = re.sub(r"(?i)<br\s*/?>|</p>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    import html as html_mod

    text = html_mod.unescape(text)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]{2,}", " ", text)).strip()


def _summarize(message: dict) -> dict:
    payload = message.get("payload", {})
    return {
        "id": message.get("id"),
        "thread_id": message.get("threadId"),
        "de": _header(payload, "From"),
        "para": _header(payload, "To"),
        "assunto": _header(payload, "Subject"),
        "data": dual_datetime(_header(payload, "Date")) if _header(payload, "Date") else None,
        "labels": message.get("labelIds", []),
        "resumo": message.get("snippet", ""),
    }


def search(query: str, limit: int = 20, *, include_body: bool = False) -> list[dict]:
    """Busca no Gmail. `limit=0` traz tudo, paginando.

    A API devolve no máximo 100 ids por página; sem seguir `nextPageToken` a
    busca cortava em 100 **sem avisar** — o pior tipo de falha, porque o
    resultado parece completo. Varredura histórica ("todos os tickets, sem
    limite de data") depende disto.
    """
    api = _service()
    refs: list[dict] = []
    token = None
    while True:
        pedido = min(100, limit - len(refs)) if limit else 100
        listing = (
            api.users()
            .messages()
            .list(userId="me", q=query, maxResults=pedido, pageToken=token)
            .execute()
        )
        refs.extend(listing.get("messages", []) or [])
        token = listing.get("nextPageToken")
        if not token or (limit and len(refs) >= limit):
            break
    if limit:
        refs = refs[:limit]

    out = []
    for ref in refs:
        message = (
            api.users()
            .messages()
            .get(userId="me", id=ref["id"], format="full" if include_body else "metadata")
            .execute()
        )
        item = _summarize(message)
        if include_body:
            item["corpo"] = _body_text(message.get("payload", {}))
        out.append(item)
    return out


def _walk_parts(payload: dict):
    """Percorre a árvore MIME inteira — anexo pode estar aninhado."""
    yield payload
    for part in payload.get("parts") or []:
        yield from _walk_parts(part)


def attachments(message_id: str) -> list[dict]:
    """Lista os anexos de uma mensagem, sem baixar."""
    api = _service()
    message = api.users().messages().get(
        userId="me", id=message_id, format="full").execute()
    itens = []
    for part in _walk_parts(message.get("payload", {})):
        corpo = part.get("body", {})
        if not corpo.get("attachmentId"):
            continue
        itens.append({
            "attachment_id": corpo["attachmentId"],
            "nome": part.get("filename") or "(sem nome)",
            "mime": part.get("mimeType"),
            "bytes": corpo.get("size"),
        })
    return {
        "id": message_id,
        "assunto": _header(message.get("payload", {}), "Subject"),
        "anexos": itens,
    }


def download_attachment(message_id: str, destino: str,
                        *, attachment_id: str | None = None,
                        nome: str | None = None) -> dict:
    """Baixa um anexo para o disco.

    Sem `attachment_id` nem `nome`, baixa o único anexo — e recusa se houver
    mais de um, em vez de escolher por conta própria.

    **O `attachmentId` do Gmail é efêmero.** Medido em 2026-09-14: dois
    `messages.get` seguidos na mesma mensagem devolvem ids diferentes para o
    mesmo anexo. Então, com `attachment_id` em mãos, o download vai direto — se
    relistasse, o id recém-obtido não constaria da lista nova e a falha seria
    "anexo não encontrado", que aponta para o lugar errado. De quebra, quem já
    listou não paga o `format=full` duas vezes.
    """
    import os

    if attachment_id:
        api = _service()
        dado = api.users().messages().attachments().get(
            userId="me", messageId=message_id, id=attachment_id).execute()
        conteudo = base64.urlsafe_b64decode(dado["data"])
        caminho = destino
        if os.path.isdir(destino):
            caminho = os.path.join(destino, nome or f"{message_id}.bin")
        os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
        with open(caminho, "wb") as fh:
            fh.write(conteudo)
        return {"id": message_id, "arquivo": caminho, "nome": nome,
                "bytes": len(conteudo), "mime": None}

    listagem = attachments(message_id)
    itens = listagem["anexos"]
    if not itens:
        raise ValueError(f"mensagem {message_id} não tem anexo")

    if nome:
        alvo = next((i for i in itens if i["nome"] == nome), None)
    elif len(itens) == 1:
        alvo = itens[0]
    else:
        nomes = ", ".join(i["nome"] for i in itens)
        raise ValueError(f"{len(itens)} anexos ({nomes}) — escolha com --nome")
    if not alvo:
        raise ValueError(f"anexo não encontrado em {message_id}")

    api = _service()
    dado = api.users().messages().attachments().get(
        userId="me", messageId=message_id, id=alvo["attachment_id"]).execute()
    conteudo = base64.urlsafe_b64decode(dado["data"])

    caminho = destino
    if os.path.isdir(destino):
        caminho = os.path.join(destino, alvo["nome"])
    os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
    with open(caminho, "wb") as fh:
        fh.write(conteudo)
    return {"id": message_id, "arquivo": caminho, "nome": alvo["nome"],
            "bytes": len(conteudo), "mime": alvo["mime"]}


def read(message_id: str) -> dict:
    api = _service()
    message = api.users().messages().get(userId="me", id=message_id, format="full").execute()
    item = _summarize(message)
    item["corpo"] = _body_text(message.get("payload", {}))
    return item


def thread(thread_id: str) -> dict:
    api = _service()
    data = api.users().threads().get(userId="me", id=thread_id, format="full").execute()
    mensagens = []
    for message in data.get("messages", []):
        item = _summarize(message)
        item["corpo"] = _body_text(message.get("payload", {}))
        mensagens.append(item)
    return {"thread_id": thread_id, "total": len(mensagens), "mensagens": mensagens}


def labels() -> list[dict]:
    api = _service()
    return [
        {"id": item["id"], "nome": item["name"], "tipo": item.get("type")}
        for item in api.users().labels().list(userId="me").execute().get("labels", [])
    ]


def label_message(message_id: str, add: list[str], remove: list[str]) -> dict:
    api = _service()
    body = {"addLabelIds": add or [], "removeLabelIds": remove or []}
    result = api.users().messages().modify(userId="me", id=message_id, body=body).execute()
    return {"id": result.get("id"), "labels": result.get("labelIds", [])}


def draft(
    to: str,
    subject: str,
    body: str,
    *,
    cc: str = "",
    bcc: str = "",
    reply_to_message: str | None = None,
) -> dict:
    """Cria um rascunho. Nunca envia.

    Com `reply_to_message`, o rascunho entra na thread original: sem os
    cabeçalhos `In-Reply-To`/`References` o Gmail cria uma conversa nova e o
    destinatário perde o contexto.
    """
    api = _service()
    message = EmailMessage()
    message["To"] = to
    message["Subject"] = subject
    if cc:
        message["Cc"] = cc
    if bcc:
        message["Bcc"] = bcc
    message.set_content(body)

    thread_id = None
    if reply_to_message:
        original = (
            api.users()
            .messages()
            .get(userId="me", id=reply_to_message, format="metadata")
            .execute()
        )
        head = original.get("payload", {})
        thread_id = original.get("threadId")
        message_id_header = _header(head, "Message-ID")
        if message_id_header:
            message["In-Reply-To"] = message_id_header
            references = _header(head, "References")
            message["References"] = (
                f"{references} {message_id_header}".strip() if references else message_id_header
            )

    draft_message = {"raw": base64.urlsafe_b64encode(message.as_bytes()).decode()}
    if thread_id:
        draft_message["threadId"] = thread_id
    created = api.users().drafts().create(userId="me", body={"message": draft_message}).execute()
    return {
        "draft_id": created.get("id"),
        "message_id": created.get("message", {}).get("id"),
        "thread_id": created.get("message", {}).get("threadId"),
        "para": to,
        "assunto": subject,
        "aviso": "rascunho criado e NÃO enviado — revise no Gmail antes de mandar",
    }


def drafts(limit: int = 20) -> list[dict]:
    api = _service()
    listing = api.users().drafts().list(userId="me", maxResults=limit).execute()
    out = []
    for ref in listing.get("drafts", []) or []:
        detail = api.users().drafts().get(userId="me", id=ref["id"], format="metadata").execute()
        payload = detail.get("message", {}).get("payload", {})
        out.append(
            {
                "draft_id": ref["id"],
                "para": _header(payload, "To"),
                "assunto": _header(payload, "Subject"),
            }
        )
    return out


# --- Renderização em texto ---------------------------------------------------


def render_list(items: list[dict]) -> str:
    if not items:
        return "nenhuma mensagem"
    lines = []
    for index, item in enumerate(items, start=1):
        lines.append(f"{index:2}. {truncate(item.get('assunto') or '(sem assunto)', 90)}")
        lines.append(f"    de {truncate(item.get('de', ''), 60)} · {item.get('data') or '—'}")
        lines.append(f"    id {item['id']} · thread {item['thread_id']}")
        if item.get("resumo"):
            lines.append(f"    {truncate(item['resumo'], 160)}")
        lines.append("")
    return "\n".join(lines).rstrip()


def render_message(item: dict) -> str:
    return "\n".join(
        [
            f"assunto: {item.get('assunto') or '(sem assunto)'}",
            f"de:      {item.get('de', '')}",
            f"para:    {item.get('para', '')}",
            f"data:    {item.get('data') or '—'}",
            f"id:      {item.get('id')} · thread {item.get('thread_id')}",
            "",
            (item.get("corpo") or "").strip() or "(corpo vazio)",
        ]
    )


def render_thread(data: dict) -> str:
    blocks = [f"thread {data['thread_id']} — {data['total']} mensagem(ns)", ""]
    for index, item in enumerate(data["mensagens"], start=1):
        blocks.append(f"--- [{index}] {item.get('data') or '—'} · {item.get('de','')}")
        blocks.append(truncate(item.get("corpo") or "", 1200))
        blocks.append("")
    return "\n".join(blocks).rstrip()
