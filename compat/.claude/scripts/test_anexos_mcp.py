#!/usr/bin/env python3
"""Suíte do anexos_mcp.py — transcript sintético nos formatos medidos em 2026-11-22.

Sem rede, sem MCP. Rode: `python3 .claude/scripts/test_anexos_mcp.py`
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import anexos_mcp as am  # noqa: E402

FALHAS: list[str] = []
CASOS = 0


def caso(nome: str, cond: bool, detalhe: str = "") -> None:
    global CASOS
    CASOS += 1
    print(f"  {'✔' if cond else '✘'} {nome}" + (f" — {detalhe}" if detalhe and not cond else ""))
    if not cond:
        FALHAS.append(nome)


def uso(ident: str, nome: str, entrada: dict) -> dict:
    return {"message": {"content": [{"type": "tool_use", "id": ident, "name": nome,
                                     "input": entrada}]}}


def resultado(ident: str, *textos: str) -> dict:
    return {"message": {"content": [{"type": "tool_result", "tool_use_id": ident,
                                     "content": [{"type": "text", "text": t} for t in textos]}]}}


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    pdf = tmp / "blob-1.pdf"
    pdf.write_bytes(b"x" * 1234)
    curto = tmp / "blob-2.bin"
    curto.write_bytes(b"x" * 10)
    xlsx = tmp / "blob-3.xlsx"
    xlsx.write_bytes(b"PK")

    eventos = [
        uso("t1", "mcp__Gmail__download_gmail_attachment", {"messageId": "abc123"}),
        resultado("t1",
                  'Downloaded from Gmail by Anthropic\'s download_gmail_attachment tool: '
                  '"20261019 Mercadona 86,10 €.pdf" (application/pdf, 1,234 bytes).',
                  f"[Resource from Gmail at gmail-attachment://abc123/0] Binary content "
                  f"(application/pdf, 1.2KB) saved to {pdf}"),
        uso("t2", "mcp__Gmail__download_gmail_attachment", {"messageId": "def456"}),
        resultado("t2",
                  'Downloaded from Gmail by Anthropic\'s download_gmail_attachment tool: '
                  '"NU_1_01JUN2024_30JUN2024.ofx" (application/ofx, 9,806 bytes).',
                  f"[Resource from Gmail at gmail-attachment://def456/1] Binary content "
                  f"(application/ofx, 9.6KB) saved to {curto}"),
        # Uma saída de Bash que CITA a linha do harness: não pode virar anexo.
        uso("t3", "Bash", {"command": "grep gmail-attachment transcript"}),
        resultado("t3", f"gmail-attachment://abc123/0] Binary content (x) saved to {curto}"),
        uso("t4", "mcp__Gmail__search_threads", {"query": "from:ticket_digital@x.com"}),
        resultado("t4", json.dumps({"threads": [
            {"id": "th1", "messages": [{"id": "m1", "threadId": "th1", "subject": "S1"}]},
            {"id": "th2"}]})),
        uso("t5", "mcp__Gmail__search_threads", {"query": "from:outro@y.com"}),
        resultado("t5", json.dumps({"threads": [{"id": "zz"}]})),
        uso("t6", "mcp__Google_Drive__download_file_content", {"fileId": "F1"}),
        resultado("t6", f"[Resource from Google_Drive at googledrive://file/F1] Binary content "
                        f"(text/csv, 1KB) saved to {xlsx}"
                        '{"id":"F1","title":"Histórico de Transações.csv"}'),
    ]
    transcript = tmp / "s.jsonl"
    transcript.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in eventos))

    print("anexos do Gmail")
    anexos = {a.message_id: a for a in am.anexos(str(transcript))}
    caso("dois anexos, um por chamada da ferramenta", set(anexos) == {"abc123", "def456"},
         repr(set(anexos)))
    a = anexos.get("abc123")
    caso("nome com espaço, vírgula e € preservado",
         a is not None and a.nome == "20261019 Mercadona 86,10 €.pdf", repr(a and a.nome))
    caso("tamanho declarado com vírgula de milhar", a is not None and a.bytes_declarados == 1234)
    caso("citação da linha numa saída de Bash não sobrescreve o anexo",
         a is not None and a.caminho == pdf, repr(a and a.caminho))
    caso("arquivo do tamanho declarado é íntegro", a is not None and a.integro)
    caso("arquivo menor que o declarado não é íntegro",
         "def456" in anexos and not anexos["def456"].integro)
    caso("índice do anexo lido", "def456" in anexos and anexos["def456"].indice == 1)

    print("buscas")
    b = {m["id"]: m for m in am.buscas(str(transcript), contem="ticket_digital")}
    caso("filtro pela query da chamada", set(b) == {"m1", "th2"}, repr(set(b)))
    caso("assunto vem da mensagem", b.get("m1", {}).get("assunto") == "S1")
    caso("THREAD_VIEW_IDS_ONLY vira id de thread marcado",
         b.get("th2", {}).get("so_thread") is True)

    print("downloads do Drive")
    d = am.downloads_drive(str(transcript))
    caso("JSON colado no caminho não entra no caminho",
         len(d) == 1 and d[0].caminho == xlsx, repr(d and d[0].caminho))
    caso("título lido do JSON", len(d) == 1 and d[0].nome == "Histórico de Transações.csv")

print(f"\n{CASOS - len(FALHAS)}/{CASOS} casos passaram")
sys.exit(1 if FALHAS else 0)
