#!/usr/bin/env python3
"""Notificação por Telegram — o canal de aviso do segundo cérebro, **só de saída**.

O bot (`SecondbrainAurelioBot`) fala com uma pessoa só: o Aurelio. O destino é o
`chat_id` vinculado em `state/telegram.json` (ou `TELEGRAM_CHAT_ID`, que vence), e
**não existe parâmetro de destinatário**: mandar para outra conversa exigiria
mudar este arquivo, e o diff mostraria. É a mesma forma do `gmail send` que não
existe no `gsuite/` (Fase 4) e da exceção de envio do self-DM no Slack (Fase 11):
a regra "rascunho sim, envio não" vale para terceiros; aviso para ele mesmo é
notificação, não envio.

Uso:
    python3 .claude/scripts/telegram.py status
    python3 .claude/scripts/telegram.py vincular [--chat-id N]
    python3 .claude/scripts/telegram.py enviar "texto" [--titulo T] [--silencioso]
    python3 .claude/scripts/telegram.py enviar --arquivo msg.txt [--titulo T]
    python3 .claude/scripts/telegram.py previa --arquivo msg.txt [--titulo T]

Formato (2026-11-24): o texto é markdown leve, convertido para o HTML do Telegram —
`## Seção` vira negrito, `- item` vira `•`, `**negrito**`, `` `código` ``,
`[texto](url)` e bloco ``` viram a marcação nativa. Os modelos de cada mensagem
(fechamento, briefing, item *agora*, reuniões, falha) estão em
`.claude/prompts/telegram.md`. Se o Telegram recusar a marcação, a mensagem sai
em texto puro: formatação nunca impede o aviso de chegar.

Saída:
    0  enviado (ou status/vincular ok)
    1  falha de envio (rede, API)
    3  não configurado — sem token ou sem chat vinculado. Quem chama trata como
       "sem canal", registra e segue: notificação nunca derruba um ciclo.

O token vem de `TELEGRAM_BOT`, variável do environment. Nunca é impresso: toda
mensagem de erro passa por `_limpo()`, porque a URL da Bot API carrega o token
no caminho e um traceback cru o vazaria no log.

Só biblioteca padrão de propósito: roda como `python3` puro, sem `uv`, e por isso
casa a regra `Bash(python3 *)` da allow — sessão agendada não pode parar num
pedido de aprovação que ninguém responde.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from sb_paths import vault_root  # noqa: E402

RAIZ = vault_root()
VINCULO = RAIZ / "state" / "telegram.json"
API = "https://api.telegram.org"
LIMITE = 4096          # teto da Bot API por mensagem
# A conversão para HTML acrescenta tags; partir o markdown com folga garante que cada
# pedaço convertido ainda caiba, e partir ANTES de converter nunca corta uma tag ao meio.
LIMITE_FONTE = 3500
NAO_CONFIGURADO = 3


def _token() -> str | None:
    t = (os.environ.get("TELEGRAM_BOT") or "").strip()
    return t or None


def _limpo(texto: str) -> str:
    """Tira o token de qualquer texto antes de ele sair do processo."""
    t = _token()
    return texto.replace(t, "<token>") if t else texto


def _chamar(metodo: str, dados: dict | None = None) -> dict:
    t = _token()
    if not t:
        raise RuntimeError("TELEGRAM_BOT ausente do ambiente")
    url = f"{API}/bot{t}/{metodo}"
    corpo = urllib.parse.urlencode(dados).encode() if dados else None
    try:
        with urllib.request.urlopen(url, data=corpo, timeout=20) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            desc = json.load(e).get("description", "")
        except Exception:
            desc = ""
        raise RuntimeError(_limpo(f"HTTP {e.code} em {metodo}: {desc}")) from None
    except urllib.error.URLError as e:
        raise RuntimeError(_limpo(f"rede em {metodo}: {e.reason}")) from None
    if not resp.get("ok"):
        raise RuntimeError(_limpo(f"{metodo}: {resp.get('description')}"))
    return resp["result"]


def _rel(p: Path) -> str:
    return str(p.relative_to(RAIZ)) if p.is_relative_to(RAIZ) else str(p)


def _chat_id() -> str | None:
    env = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if env:
        return env
    if VINCULO.exists():
        try:
            return str(json.loads(VINCULO.read_text())["chat_id"])
        except Exception:
            return None
    return None


def partir(texto: str, limite: int = LIMITE) -> list[str]:
    """Corta em pedaços que cabem na API, preferindo quebra de linha."""
    if len(texto) <= limite:
        return [texto]
    partes, resto = [], texto
    while len(resto) > limite:
        corte = resto.rfind("\n", 0, limite)
        if corte < limite // 2:
            corte = limite
        partes.append(resto[:corte].rstrip())
        resto = resto[corte:].lstrip("\n")
    if resto:
        partes.append(resto)
    return partes


def montar(texto: str, titulo: str | None) -> str:
    texto = texto.strip()
    return f"{titulo.strip()}\n\n{texto}" if titulo else texto


_CODIGO = re.compile(r"`([^`\n]+)`")
_NEGRITO = re.compile(r"\*\*(.+?)\*\*")
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")
_TITULO_MD = re.compile(r"^#{1,6}\s+(.*)$")
_ITEM = re.compile(r"^(\s*)[-*]\s+(.*)$")


def _esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _inline(linha: str) -> str:
    """Escapa e aplica código, link e negrito. Código primeiro: dentro dele nada vira tag."""
    guardados: list[str] = []

    def guardar(html: str) -> str:
        guardados.append(html)
        return f"\x00{len(guardados) - 1}\x00"

    linha = _CODIGO.sub(lambda m: guardar(f"<code>{_esc(m.group(1))}</code>"), linha)
    linha = _LINK.sub(lambda m: guardar(
        f'<a href="{_esc(m.group(2))}">{_esc(m.group(1))}</a>'), linha)
    linha = _esc(linha)
    linha = _NEGRITO.sub(lambda m: f"<b>{m.group(1)}</b>", linha)
    return re.sub(r"\x00(\d+)\x00", lambda m: guardados[int(m.group(1))], linha)


def formatar(texto: str, titulo: str | None = None) -> str:
    """Markdown leve → HTML do Telegram (o subconjunto que a Bot API aceita)."""
    saida: list[str] = []
    if titulo:
        saida += [f"<b>{_esc(titulo.strip())}</b>", ""]
    em_bloco, bloco = False, []
    for linha in texto.strip().splitlines():
        if linha.strip().startswith("```"):
            if em_bloco:
                saida.append("<pre>" + _esc("\n".join(bloco)) + "</pre>")
                bloco = []
            em_bloco = not em_bloco
            continue
        if em_bloco:
            bloco.append(linha)
            continue
        m = _TITULO_MD.match(linha)
        if m:
            if saida and saida[-1] != "":
                saida.append("")
            saida.append(f"<b>{_inline(m.group(1))}</b>")
            continue
        m = _ITEM.match(linha)
        if m:
            recuo = "   " if m.group(1) else ""
            # Linha em branco entre itens de primeiro nível: no celular, bullet
            # colado em bullet vira um bloco só (pedido dele em 2026-11-24).
            if not recuo and saida and saida[-1].startswith("• "):
                saida.append("")
            elif not recuo and saida and saida[-1].startswith("   • "):
                saida.append("")
            saida.append(f"{recuo}• {_inline(m.group(2))}")
            continue
        saida.append(_inline(linha))
    if em_bloco and bloco:
        saida.append("<pre>" + _esc("\n".join(bloco)) + "</pre>")
    return "\n".join(saida).strip()


def cmd_status(_a) -> int:
    if not _token():
        print("✘ TELEGRAM_BOT ausente do ambiente")
        return NAO_CONFIGURADO
    try:
        me = _chamar("getMe")
    except RuntimeError as e:
        print(f"✘ {e}")
        return 1
    print(f"✔ bot @{me.get('username')}")
    cid = _chat_id()
    if cid:
        origem = "TELEGRAM_CHAT_ID" if os.environ.get("TELEGRAM_CHAT_ID") else _rel(VINCULO)
        print(f"✔ chat vinculado ({origem})")
        return 0
    print("! nenhum chat vinculado — mande /start para o bot e rode `telegram.py vincular`")
    return NAO_CONFIGURADO


def cmd_vincular(a) -> int:
    if a.chat_id:
        cid, quem = str(a.chat_id), None
    else:
        try:
            updates = _chamar("getUpdates")
        except RuntimeError as e:
            print(f"✘ {e}")
            return 1
        privados = {}
        for u in updates:
            msg = u.get("message") or u.get("edited_message") or {}
            c = msg.get("chat") or {}
            if c.get("type") == "private":
                privados[c["id"]] = c.get("username") or c.get("first_name")
        if not privados:
            print("✘ nenhuma conversa privada com o bot. Abra o Telegram, procure "
                  "@SecondbrainAurelioBot, mande /start e rode de novo.")
            return NAO_CONFIGURADO
        if len(privados) > 1:
            # Mais de uma pessoa falou com o bot: escolher uma seria adivinhar
            # para quem vão os avisos dele. Quem decide é ele, com --chat-id.
            print(f"✘ {len(privados)} conversas privadas — ambíguo. Rode com --chat-id.")
            for cid_, nome in privados.items():
                print(f"   {cid_}  {nome}")
            return 1
        (cid, quem), = privados.items()
        cid = str(cid)
    VINCULO.parent.mkdir(parents=True, exist_ok=True)
    VINCULO.write_text(json.dumps({
        "chat_id": cid,
        "usuario": quem,
        "vinculado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=2) + "\n")
    print(f"✔ vinculado: {_rel(VINCULO)}")
    return 0


def cmd_enviar(a) -> int:
    texto = Path(a.arquivo).read_text() if a.arquivo else (a.texto or "")
    if not texto.strip():
        print("✘ mensagem vazia")
        return 2
    if not _token():
        print("! sem canal: TELEGRAM_BOT ausente — nada enviado")
        return NAO_CONFIGURADO
    cid = _chat_id()
    if not cid:
        print("! sem canal: nenhum chat vinculado — nada enviado")
        return NAO_CONFIGURADO
    partes = partir(texto.strip(), LIMITE_FONTE)
    try:
        for i, parte in enumerate(partes):
            base = {
                "chat_id": cid,
                "disable_web_page_preview": "true",
                "disable_notification": "true" if a.silencioso else "false",
            }
            titulo = a.titulo if i == 0 else None
            try:
                _chamar("sendMessage", {**base, "parse_mode": "HTML",
                                        "text": formatar(parte, titulo)})
            except RuntimeError as e:
                # Marcação recusada ("can't parse entities"): o aviso sai mesmo assim,
                # em texto puro. Rede e token não caem aqui — esses repetiriam o erro.
                if "parse" not in str(e).lower():
                    raise
                _chamar("sendMessage", {**base, "text": montar(parte, titulo)})
    except RuntimeError as e:
        print(f"✘ {e}")
        return 1
    print("✔ enviado" + (f" ({len(partes)} partes)" if len(partes) > 1 else ""))
    return 0


def cmd_previa(a) -> int:
    """Imprime o HTML que iria para o Telegram, sem enviar nada."""
    texto = Path(a.arquivo).read_text() if a.arquivo else (a.texto or "")
    for i, parte in enumerate(partir(texto.strip(), LIMITE_FONTE)):
        print(formatar(parte, a.titulo if i == 0 else None))
        print("\n" + "─" * 20)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="telegram.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").set_defaults(f=cmd_status)
    v = sub.add_parser("vincular")
    v.add_argument("--chat-id")
    v.set_defaults(f=cmd_vincular)
    e = sub.add_parser("enviar")
    e.add_argument("texto", nargs="?")
    e.add_argument("--arquivo")
    e.add_argument("--titulo")
    e.add_argument("--silencioso", action="store_true",
                   help="chega sem som — para o que é informativo, não urgente")
    e.set_defaults(f=cmd_enviar)
    pv = sub.add_parser("previa", help="mostra o HTML que seria enviado, sem enviar")
    pv.add_argument("texto", nargs="?")
    pv.add_argument("--arquivo")
    pv.add_argument("--titulo")
    pv.set_defaults(f=cmd_previa)
    a = p.parse_args(argv)
    return a.f(a)


if __name__ == "__main__":
    sys.exit(main())
