#!/usr/bin/env python3
"""Anexos e buscas do Gmail pelo conector MCP, recolhidos do transcript da sessão.

Por que existe (F5 do plano cloud): na cloud não há OAuth próprio da conta
pessoal, e o conector do Gmail vive na sessão do agente, não em disco. Nenhum
script consegue ir buscar e-mail. O ciclo é o mesmo das Fases 10.9 e 10.10 —
**o agente busca, o script persiste** —, e os bytes nunca passam pela janela do
modelo:

1. o agente chama `Gmail__search_threads` (todas as páginas). O retorno fica no
   transcript da sessão como JSON; `buscas()` o recupera por `json.load`;
2. o agente chama `Gmail__download_gmail_attachment` para cada anexo que o
   script pediu. O harness **grava o binário em disco** e deixa no transcript
   uma linha com o nome declarado, o tamanho em bytes e o caminho. `anexos()`
   devolve essas três coisas, e confere o tamanho declarado contra o arquivo:
   download truncado não vira dado.

Medido em 2026-11-22, a linha que o harness deixa no resultado:

    Downloaded from Gmail by Anthropic's download_gmail_attachment tool:
    "20261019 Mercadona 86,10 €.pdf" (application/pdf, 157,011 bytes).
    [Resource from Gmail at gmail-attachment://1a1539045d77e86d/0] Binary
    content (application/pdf, 153.3KB) saved to /root/.claude/projects/…/
    tool-results/mcp-Gmail-blob-….pdf

Só biblioteca padrão.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

TRANSCRIPTS = Path.home() / ".claude" / "projects"

# O nome vem entre aspas e pode ter espaço, vírgula e `€`; o tamanho usa vírgula
# de milhar. Ancorado no texto fixo da ferramenta, não no formato do nome.
DECLARADO = re.compile(
    r'download_gmail_attachment tool: "(?P<nome>.+?)" \((?P<mime>[^,()]+), (?P<bytes>[\d,]+) bytes\)')
# O caminho termina na extensão: `\S+` solto engoliria pontuação de frase, o mesmo
# gotcha do `DESVIO` do gemini_notas.py.
GRAVADO = re.compile(
    r"gmail-attachment://(?P<msg>[0-9a-zA-Z]+)/(?P<idx>\d+)\].*?saved to (?P<caminho>\S+?\.[A-Za-z0-9]{2,5})(?=\s|$)")


@dataclass(frozen=True)
class Anexo:
    message_id: str
    indice: int
    nome: str
    mime: str
    bytes_declarados: int | None
    caminho: Path

    @property
    def integro(self) -> bool:
        """O arquivo existe e tem o tamanho que o Gmail declarou."""
        if not self.caminho.exists():
            return False
        if self.bytes_declarados is None:
            return True
        return self.caminho.stat().st_size == self.bytes_declarados


def origens(transcript: str | None = None) -> list[Path]:
    """Sem `transcript`, todos — inclusive `subagents/*.jsonl`.

    Ler só o mais recente perderia o que um coletor paralelo baixou, e perderia
    em silêncio.
    """
    if transcript:
        p = Path(transcript)
        return [p] if p.exists() else []
    return sorted(TRANSCRIPTS.rglob("*.jsonl"))


def _eventos(arquivos: list[Path]):
    for arquivo in arquivos:
        for linha in arquivo.read_text(encoding="utf-8", errors="replace").splitlines():
            if not linha.strip():
                continue
            try:
                evento = json.loads(linha)
            except json.JSONDecodeError:
                continue
            conteudo = (evento.get("message") or {}).get("content")
            if isinstance(conteudo, list):
                for bloco in conteudo:
                    if isinstance(bloco, dict):
                        yield bloco


def _texto(bloco: dict) -> str:
    bruto = bloco.get("content")
    if isinstance(bruto, list):
        return "\n".join(p.get("text", "") for p in bruto if isinstance(p, dict))
    return bruto if isinstance(bruto, str) else ""


def anexos(transcript: str | None = None) -> list[Anexo]:
    """Todo anexo baixado pelo MCP nos transcripts, o mais recente por (msg, idx)."""
    achados: dict[tuple[str, int], Anexo] = {}
    # Só o resultado da própria ferramenta. Qualquer saída que CITE a linha do
    # harness (um grep, um log) casaria o regex — medido no primeiro teste, em
    # que a saída de um `grep` sobre o transcript sobrescreveu o anexo real.
    chamadas: set[str] = set()
    for bloco in _eventos(origens(transcript)):
        if bloco.get("type") == "tool_use" and (bloco.get("name") or "").endswith(
                "download_gmail_attachment"):
            chamadas.add(bloco.get("id"))
            continue
        if bloco.get("type") != "tool_result" or bloco.get("tool_use_id") not in chamadas:
            continue
        texto = _texto(bloco)
        if "gmail-attachment://" not in texto:
            continue
        gravado = GRAVADO.search(texto)
        if not gravado:
            continue
        declarado = DECLARADO.search(texto)
        anexo = Anexo(
            message_id=gravado["msg"],
            indice=int(gravado["idx"]),
            nome=declarado["nome"] if declarado else "",
            mime=(declarado["mime"].strip() if declarado else ""),
            bytes_declarados=int(declarado["bytes"].replace(",", "")) if declarado else None,
            caminho=Path(gravado["caminho"]),
        )
        achados[(anexo.message_id, anexo.indice)] = anexo
    return list(achados.values())


# `[Resource from Google_Drive at googledrive://file/<id>] Binary content (<mime>, 467.2KB)
# saved to <caminho>{"id": …, "title": …}` — o JSON vem COLADO no caminho, sem espaço.
DRIVE = re.compile(
    r"googledrive://file/(?P<id>[\w-]+)\] Binary content \((?P<mime>[^,()]+),[^)]*\) "
    r"saved to (?P<caminho>\S+?\.[A-Za-z0-9]{2,5})(?=\s|$|\{)")


def downloads_drive(transcript: str | None = None) -> list[Anexo]:
    """Todo `Google_Drive__download_file_content` que o harness gravou em disco.

    `message_id` aqui é o id do arquivo no Drive, e `nome` o título que o retorno
    traz. O Drive não declara o tamanho em bytes, então `integro` só confere que
    o arquivo existe.
    """
    achados: dict[str, Anexo] = {}
    chamadas: set[str] = set()
    for bloco in _eventos(origens(transcript)):
        if bloco.get("type") == "tool_use" and (bloco.get("name") or "").endswith(
                "download_file_content"):
            chamadas.add(bloco.get("id"))
            continue
        if bloco.get("type") != "tool_result" or bloco.get("tool_use_id") not in chamadas:
            continue
        texto = _texto(bloco)
        achado = DRIVE.search(texto)
        if not achado:
            continue
        titulo = ""
        resto = texto[achado.end():]
        inicio = resto.find("{")
        if inicio >= 0:
            try:
                titulo = json.loads(resto[inicio:resto.rfind("}") + 1]).get("title") or ""
            except json.JSONDecodeError:
                pass
        achados[achado["id"]] = Anexo(message_id=achado["id"], indice=0, nome=titulo,
                                      mime=achado["mime"].strip(), bytes_declarados=None,
                                      caminho=Path(achado["caminho"]))
    return list(achados.values())


def buscas(transcript: str | None = None, contem: str | None = None) -> list[dict]:
    """Mensagens devolvidas por `search_threads`, uma por id.

    `contem` filtra pela query da chamada (ex.: o remetente). Cada item traz
    `id`, `thread_id`, `assunto`, `remetente` e `data` quando a busca os trouxe.
    """
    queries: dict[str, str] = {}
    mensagens: dict[str, dict] = {}
    for bloco in _eventos(origens(transcript)):
        tipo = bloco.get("type")
        if tipo == "tool_use" and (bloco.get("name") or "").endswith("search_threads"):
            queries[bloco.get("id")] = str((bloco.get("input") or {}).get("query") or "")
        elif tipo == "tool_result" and bloco.get("tool_use_id") in queries:
            if contem and contem not in queries[bloco["tool_use_id"]]:
                continue
            try:
                pacote = json.loads(_texto(bloco))
            except json.JSONDecodeError:
                continue
            for thread in pacote.get("threads") or []:
                # `THREAD_VIEW_IDS_ONLY` devolve só o id da thread. Em remetente que
                # manda uma mensagem por thread (ticket, extrato), é o id da mensagem.
                if not thread.get("messages") and thread.get("id"):
                    mensagens.setdefault(thread["id"], {"id": thread["id"],
                                                        "thread_id": thread["id"],
                                                        "so_thread": True})
                    continue
                for m in thread.get("messages") or []:
                    if not m.get("id"):
                        continue
                    atual = mensagens.setdefault(m["id"], {"id": m["id"]})
                    for origem, destino in (("threadId", "thread_id"), ("subject", "assunto"),
                                            ("sender", "remetente"), ("date", "data")):
                        if m.get(origem):
                            atual[destino] = m[origem]
    return list(mensagens.values())
