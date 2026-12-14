#!/usr/bin/env python3
"""Resposta automática em DM do Slack — registro do modo sombra e relatório.

Quem decide se uma mensagem merece resposta automática é o ciclo de heartbeat
(regras em memory/trabalho/HEARTBEAT.md, seção "Resposta automática"). Quem
decide se ela PODE sair é o hook `guard-mcp-action.sh`, que lê a config, confere
as travas e grava cada envio liberado em `state/trabalho/autoresposta.ndjson`.

Este script cuida do resto:

    python3 .claude/scripts/autoresposta.py status
    python3 .claude/scripts/autoresposta.py sombra --canal D0… --classe agenda \
        --motivo "pediu horário; agenda livre 15h" --arquivo resposta.txt
    python3 .claude/scripts/autoresposta.py relatorio [--dias 7]

`sombra` é o que o ciclo chama enquanto o modo for "sombra": registra a
classificação e o texto que TERIA sido enviado, e o ciclo segue criando o
rascunho normal. **A mensagem recebida não é gravada** — é texto de terceiro;
fica só o que o assistente escreveria, para ele julgar a calibração.

Só biblioteca padrão, chamado como `python3 …`: casa a allow sem pedir aprovação.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sb_paths import vault_root  # noqa: E402

RAIZ = vault_root()
DIR = RAIZ / "state" / "trabalho"
CFG = DIR / "autoresposta.json"
ENVIOS = DIR / "autoresposta.ndjson"
SOMBRA = DIR / "autoresposta-sombra.ndjson"
MADRID = ZoneInfo("Europe/Madrid")
ASSINATURA = "— resposta automática do assistente do Aurelio"
CLASSES = ("agenda", "factual", "agradecimento", "rascunho")


def _ler(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for linha in p.read_text().splitlines():
        try:
            out.append(json.loads(linha))
        except json.JSONDecodeError:
            pass
    return out


def cmd_status(_a) -> int:
    cfg = json.loads(CFG.read_text()) if CFG.exists() else {"modo": "desligado (sem config)"}
    hoje = datetime.now(MADRID).date().isoformat()
    enviados = [e for e in _ler(ENVIOS) if e.get("dia") == hoje]
    print(f"modo: {cfg.get('modo')}  ·  limites: {cfg.get('limite_dia')}/dia, "
          f"{cfg.get('limite_pessoa_dia')}/pessoa, {cfg.get('max_chars')} caracteres")
    print(f"enviados hoje: {len(enviados)}  ·  registros de sombra: {len(_ler(SOMBRA))}")
    return 0


def cmd_sombra(a) -> int:
    if a.classe not in CLASSES:
        print(f"✘ classe deve ser uma de {CLASSES}")
        return 2
    texto = Path(a.arquivo).read_text().strip() if a.arquivo else (a.texto or "").strip()
    if a.classe != "rascunho" and not texto.endswith(ASSINATURA):
        print("✘ resposta automática sem a assinatura no fim — o hook a negaria")
        return 2
    agora = datetime.now(MADRID)
    SOMBRA.parent.mkdir(parents=True, exist_ok=True)
    with SOMBRA.open("a") as f:
        f.write(json.dumps({
            "dia": agora.date().isoformat(),
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "canal": a.canal, "classe": a.classe, "motivo": a.motivo,
            "texto": texto if a.classe != "rascunho" else None,
        }, ensure_ascii=False) + "\n")
    print("✔ registrado")
    return 0


def cmd_relatorio(a) -> int:
    corte = (datetime.now(MADRID).date() - timedelta(days=a.dias)).isoformat()
    regs = [r for r in _ler(SOMBRA) if r.get("dia", "") >= corte]
    if not regs:
        print(f"Nenhum registro de sombra nos últimos {a.dias} dias.")
        return 0
    c = Counter(r["classe"] for r in regs)
    auto = sum(v for k, v in c.items() if k != "rascunho")
    print(f"Últimos {a.dias} dias: {len(regs)} DMs classificadas — "
          f"{auto} teriam saído automáticas, {c['rascunho']} ficariam em rascunho.")
    print("  " + " · ".join(f"{k}: {c[k]}" for k in CLASSES if c[k]))
    print()
    for r in regs:
        if r["classe"] == "rascunho":
            continue
        print(f"[{r['dia']}] {r['classe']} · {r['canal']} — {r['motivo']}")
        print(f"    {r['texto']}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="autoresposta.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").set_defaults(f=cmd_status)
    s = sub.add_parser("sombra")
    s.add_argument("--canal", required=True)
    s.add_argument("--classe", required=True)
    s.add_argument("--motivo", required=True)
    s.add_argument("--arquivo")
    s.add_argument("--texto")
    s.set_defaults(f=cmd_sombra)
    r = sub.add_parser("relatorio")
    r.add_argument("--dias", type=int, default=7)
    r.set_defaults(f=cmd_relatorio)
    a = p.parse_args(argv)
    return a.f(a)


if __name__ == "__main__":
    sys.exit(main())
