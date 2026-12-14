#!/usr/bin/env python3
"""Task formats, computed by the legacy task module without touching GitHub.

Reads one JSON request on stdin and prints one JSON answer. The legacy module
(compat/.claude/scripts/tarefas.py) owns the taxonomy, the field block kept in
the issue body and the board layout; this runner only calls its pure functions.

    {"op": "draft", ...}   -> {"title", "body", "labels"}
    {"op": "update", "body": ..., "changes": {...}} -> {"body", "fields"}
    {"op": "board", "issues": [...]} -> {"text", "open"}
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"))
import tarefas as t  # noqa: E402

FIELDS = {"status": "Status", "priority": "Prioridade", "effort": "Esforço", "due": "Prazo", "document": "Documento", "origin": "Origem"}


def draft(r: dict) -> dict:
    area, kind = r.get("area") or "", r.get("kind") or "tarefa"
    if area not in t.AREAS:
        raise t.Erro(f"'{area}' is not an area. Use: {', '.join(t.AREAS)}")
    if kind not in t.TIPOS:
        raise t.Erro(f"'{kind}' is not a kind. Use: {', '.join(t.TIPOS)}")
    title = " ".join((r.get("title") or "").split())
    if not title:
        raise t.Erro("'title' is required.")
    origin = (r.get("origin") or "").strip()
    if origin and kind != t.TIPO_SEM_DOC and not ((r.get("context") or "").strip() and (r.get("expected") or "").strip()):
        raise t.Erro("a task with 'origin' needs 'context' (what happened, who asked, when) and 'expected' "
                     "(the concrete action and what done means). For a raw capture use kind 'ideia'.")
    piece = area == t.AREA_COM_DOC and kind != t.TIPO_SEM_DOC
    if piece and not (r.get("format") or r.get("document")):
        raise t.Erro("a content task needs 'format' (post or artigo) or 'document' (the URL of the document it is written in).")
    if r.get("format") and (area != t.AREA_COM_DOC or r["format"] not in t.FORMATOS):
        raise t.Erro(f"'format' is one of {', '.join(t.FORMATOS)} and only applies to area '{t.AREA_COM_DOC}'.")
    labels = [f"area:{area}", f"tipo:{kind}"] + ([f"formato:{r['format']}"] if r.get("format") else [])
    for marker in r.get("markers") or []:
        if marker not in t.MARCADORES:
            raise t.Erro(f"'{marker}' is not a marker. Use: {', '.join(t.MARCADORES)}")
        labels.append(marker)
    fields = {"Área": t.AREAS[area][0], "Status": t.validar_valor("Status", r.get("status") or "Inbox")}
    for key in ("priority", "effort", "due"):
        if r.get(key):
            fields[FIELDS[key]] = t.validar_valor(FIELDS[key], r[key])
    for key in ("origin", "document"):
        if r.get(key):
            fields[FIELDS[key]] = str(r[key]).strip()
    body = t.montar_corpo(contexto=r.get("context"), esperado=r.get("expected"), sugestao=r.get("suggestion"),
                          links=r.get("links") or [], livre=r.get("body"), origem=origin or None)
    return {"repository": t.REPO, "title": title, "body": t.com_bloco(body, fields), "labels": labels, "fields": fields}


def update(r: dict) -> dict:
    block = t.ler_bloco(r.get("body"))
    changes = r.get("changes") or {}
    for key, value in changes.items():
        if key not in FIELDS:
            raise t.Erro(f"'{key}' is not a field. Use: {', '.join(FIELDS)}")
        if value in (None, ""):
            block.pop(FIELDS[key], None)
        else:
            block[FIELDS[key]] = t.validar_valor(FIELDS[key], str(value))
    return {"body": t.com_bloco(r.get("body"), block), "fields": block, "close_issue": block.get("Status") == t.STATUS_FEITO}


def board(r: dict) -> dict:
    items = []
    for issue in r.get("issues") or []:
        labels = [l if isinstance(l, dict) else {"name": str(l)} for l in issue.get("labels") or []]
        items.append(t._item_de_issue({**issue, "number": int(issue["number"]), "labels": labels}))
    return {"text": t.montar_board(items, datetime.now(t.TZ_CASA)), "open": len(t.abertas(items))}


def main() -> int:
    request = json.loads(sys.stdin.read())
    try:
        print(json.dumps({"ok": {"draft": draft, "update": update, "board": board}[request["op"]](request)}, ensure_ascii=False))
    except (t.Erro, KeyError, ValueError, TypeError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
