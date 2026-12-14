#!/usr/bin/env python3
"""As reuniões de um dia BRT, das duas fontes, para o fechamento do dia.

Pedido dele em 2026-12-02: o fechamento passa a trazer um resumo curto de cada
reunião do dia, **inclusive das que ele não esteve** — a nota do Gemini é
compartilhada com todo convidado, presente ou não, e é por ela que ele fica
sabendo do que perdeu.

Só lê `_normalized/reunioes/`, sem rede e só com a biblioteca padrão (roda como
`python3 …`, para casar a allow numa sessão agendada). Não resume nada: entrega o
bloco `## Resumo` de cada reunião, e quem escreve a linha é o agente.

Uso:
    python3 .claude/scripts/reunioes_dia.py <YYYY-MM-DD> [--json] [--max-resumo N]

O dia é o **dia BRT** (`datetime_brt` do frontmatter), o mesmo que o fechamento fecha.
O `date` do arquivo é o de Madrid, e uma reunião das 20:00 BRT cai no dia seguinte
por ele.

A hora é a de criação da nota: o Notion a cria no começo da reunião, o Gemini
no fim. Com as duas fontes, vale a mais cedo.

Presença, do mais forte para o mais fraco:
    presente      — ele fala na transcrição, ou a nota é do notetaker do Notion dele
    ausente       — o Gemini o riscou da lista de convidados
    convidado     — está na lista, e não há transcrição para confirmar
    compartilhada — nota que chegou a ele sem que ele estivesse na lista

Gemini e Notion registram a mesma reunião em paralelo: o par é casado por título
normalizado + horário BRT a até 2 h, e sai como uma reunião só, com as duas
fontes. A cobertura (checkpoint de cada fonte no state) vai junto: reunião
posterior ao checkpoint ainda não foi ingerida, e ausência dela não é prova de
que não existiu.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sb_paths import vault_root  # noqa: E402

RAIZ = vault_root()
NORMALIZADO = RAIZ / "_normalized" / "reunioes"
STATE = RAIZ / "state" / "trabalho" / "ciclo.json"
ELE = "aurelio saraiva"
BRT = ZoneInfo("America/Sao_Paulo")
MADRID = ZoneInfo("Europe/Madrid")
# O Notion cria a nota no começo da reunião; o Gemini, no fim. Duas horas cobrem
# reunião longa sem casar duas ocorrências do mesmo título no mesmo dia.
JANELA_PAR = timedelta(hours=2)
PRESENCA_ORDEM = ["presente", "ausente", "convidado", "compartilhada"]


def _sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))


def _sem_marca(t: str) -> str:
    return re.sub(r"\s*‣\s*$", "", t or "").strip()


def titulo_norm(t: str) -> str:
    t = _sem_marca(t)
    t = re.sub(r"\s+—\s+\d{2}/\d{2}/\d{4}\s*$", "", t)
    t = _sem_acento(t).lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _lista(v: str) -> list[str]:
    miolo = v.strip()[1:-1].strip()
    return [p.strip().strip('"') for p in miolo.split(",") if p.strip()] if miolo else []


def ler(caminho: Path) -> dict | None:
    texto = caminho.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n", texto, re.S)
    if not m:
        return None
    meta: dict = {}
    for linha in m.group(1).splitlines():
        if ":" not in linha or linha.startswith(" "):
            continue
        k, v = linha.split(":", 1)
        v = v.strip()
        if v.startswith("[") and v.endswith("]"):
            meta[k] = _lista(v)
        else:
            meta[k] = None if v in ("null", "") else v.strip('"')
    corpo = texto[m.end():]
    r = re.search(r"^## Resumo[ \t]*\n(.*?)(?=^## |\Z)", corpo, re.S | re.M)
    meta["_resumo"] = r.group(1).strip() if r else ""
    meta["_arquivo"] = str(caminho.relative_to(RAIZ))
    return meta


def _quem(nomes: list[str]) -> set[str]:
    return {_sem_acento(n).lower().strip() for n in nomes}


def presenca(meta: dict) -> str:
    if meta.get("source") == "notion-meeting-notes":
        return "presente"
    if ELE in _quem(meta.get("speakers") or []):
        return "presente"
    if ELE in _quem(meta.get("absent") or []):
        return "ausente"
    if ELE in _quem(meta.get("guests") or []):
        return "convidado"
    return "compartilhada"


def _quando(meta: dict) -> datetime | None:
    v = meta.get("datetime_brt")
    try:
        return datetime.strptime(v, "%Y-%m-%d %H:%M").replace(tzinfo=BRT) if v else None
    except ValueError:
        return None


def candidatos(dia: date) -> list[dict]:
    seguinte = dia + timedelta(days=1)
    meses = {dia.strftime("%Y-%m"), seguinte.strftime("%Y-%m")}
    prefixos = (dia.isoformat(), seguinte.isoformat())
    saida = []
    for fonte in ("gemini", "notion"):
        for mes in sorted(meses):
            pasta = NORMALIZADO / fonte / mes
            if not pasta.is_dir():
                continue
            for arq in sorted(pasta.glob("*.md")):
                # o nome leva a data de Madrid: só o dia e o seguinte podem ser do dia BRT
                if not arq.name.startswith(prefixos):
                    continue
                meta = ler(arq)
                q = _quando(meta) if meta else None
                if q is None or q.date() != dia:
                    continue
                meta["_quando"], meta["_fonte"] = q, fonte
                saida.append(meta)
    return saida


def agrupar(metas: list[dict]) -> list[dict]:
    gemini = [m for m in metas if m["_fonte"] == "gemini"]
    notion = [m for m in metas if m["_fonte"] == "notion"]
    usados: set[int] = set()
    grupos = []
    for g in gemini:
        grupo = [g]
        for i, n in enumerate(notion):
            if i in usados:
                continue
            if (titulo_norm(n.get("title", "")) == titulo_norm(g.get("title", ""))
                    and abs(n["_quando"] - g["_quando"]) <= JANELA_PAR):
                usados.add(i)
                grupo.append(n)
                break
        grupos.append(grupo)
    grupos += [[n] for i, n in enumerate(notion) if i not in usados]

    saida = []
    for grupo in grupos:
        q = min(m["_quando"] for m in grupo)
        saida.append({
            "titulo": _sem_marca(grupo[0].get("title") or ""),
            "hora_brt": q.strftime("%H:%M"),
            "hora_madrid": q.astimezone(MADRID).strftime("%H:%M"),
            "presenca": min((presenca(m) for m in grupo), key=PRESENCA_ORDEM.index),
            "fontes": [m["_fonte"] for m in grupo],
            "resumos": {m["_fonte"]: m["_resumo"] for m in grupo if m["_resumo"]},
            "arquivos": [m["_arquivo"] for m in grupo],
        })
    saida.sort(key=lambda r: r["hora_brt"])
    return saida


def cobertura(dia: date) -> dict:
    fim = datetime.combine(dia + timedelta(days=1), datetime.min.time(), BRT)
    try:
        lc = json.loads(STATE.read_text(encoding="utf-8")).get("last_checked", {})
    except (OSError, ValueError):
        lc = {}
    out = {}
    for fonte in ("gemini", "notion"):
        v = lc.get(f"reunioes_{fonte}")
        try:
            cp = datetime.fromisoformat(v.replace("Z", "+00:00")) if v else None
        except ValueError:
            cp = None
        out[fonte] = {"checkpoint": v, "cobre_o_dia": bool(cp and cp >= fim)}
    return out


def _cortar(t: str, n: int) -> str:
    return t if len(t) <= n else t[:n].rstrip() + " […]"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("dia", help="dia BRT, YYYY-MM-DD")
    p.add_argument("--json", action="store_true")
    p.add_argument("--max-resumo", type=int, default=1500,
                   help="corta cada resumo em N caracteres (0 = inteiro)")
    a = p.parse_args(argv)
    try:
        dia = date.fromisoformat(a.dia)
    except ValueError:
        print(f"dia inválido: {a.dia}", file=sys.stderr)
        return 2

    reunioes = agrupar(candidatos(dia))
    if a.max_resumo:
        for r in reunioes:
            r["resumos"] = {k: _cortar(v, a.max_resumo) for k, v in r["resumos"].items()}
    cob = cobertura(dia)
    if a.json:
        json.dump({"dia": dia.isoformat(), "cobertura": cob, "reunioes": reunioes},
                  sys.stdout, ensure_ascii=False, indent=1)
        print()
        return 0

    print(f"# Reuniões de {dia.isoformat()} (dia BRT) — {len(reunioes)}")
    for fonte, c in cob.items():
        marca = "cobre o dia" if c["cobre_o_dia"] else "NÃO cobre o dia inteiro"
        print(f"- checkpoint {fonte}: {c['checkpoint']} — {marca}")
    for r in reunioes:
        print(f"\n## {r['hora_madrid']} Madrid / {r['hora_brt']} BRT — {r['titulo']}"
              f" [{r['presenca']}; {'+'.join(r['fontes'])}]")
        for fonte, texto in r["resumos"].items():
            print(f"\n({fonte})\n{texto}")
        if not r["resumos"]:
            print("\n(sem resumo na origem)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
