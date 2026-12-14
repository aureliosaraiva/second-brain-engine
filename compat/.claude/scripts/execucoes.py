#!/usr/bin/env python3
"""As execuções agendadas que deveriam ter acontecido e não deixaram rastro.

Toda execução que chega ao fim grava uma linha em `state/<perfil>/runs.ndjson`
pelo `sync.sh finish --tarefa`, inclusive quando o resultado é `vazio`. Então a
ausência de linha num horário esperado quer dizer uma de duas coisas: a tarefa
agendada não disparou, ou morreu antes do `finish`. As duas são silenciosas por
construção — nada avisa, porque quem avisaria é a própria sessão que não rodou.

Medido em 2026-12-07: na sexta 27/11 o heartbeat rodou 2 das 10 vezes, e o
fechamento de 28/11 e de 30/11 nunca rodou na cloud. Ninguém percebeu por dias.

Este script compara os horários do cron de cada tarefa com o `inicio` das linhas
do `runs.ndjson` e lista o que faltou. Só biblioteca padrão, para casar a `allow`
de `python3 .claude/scripts/*` numa sessão agendada sem pedir aprovação.

    python3 .claude/scripts/execucoes.py faltas [--dias N] [--desde D] [--ate D]
                                                [--perfil P] [--json]

Sai 1 quando falta alguma execução, 0 quando não falta, 2 em erro de uso.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")
BRT = ZoneInfo("America/Sao_Paulo")
from sb_paths import vault_root  # noqa: E402

RAIZ = vault_root()

# Antes do horário: a sessão às vezes começa um minuto antes do cron declarado.
ANTES = timedelta(minutes=5)


@dataclass(frozen=True)
class Agenda:
    """O cron de uma tarefa, em hora de Madrid, como está na tarefa agendada."""

    tarefa: str
    horas: tuple[int, ...]
    minuto: int
    dias_semana: tuple[int, ...]  # 0 = segunda, como `date.weekday()`
    desde: date  # o primeiro dia em que este cron valia
    tolerancia: timedelta  # quanto depois do horário a execução ainda conta

    def horarios(self, dia: date) -> list[datetime]:
        if dia < self.desde or dia.weekday() not in self.dias_semana:
            return []
        return [datetime.combine(dia, time(h, self.minuto), MADRID) for h in self.horas]


UTEIS = (0, 1, 2, 3, 4)
TODOS = (0, 1, 2, 3, 4, 5, 6)

# Espelho do CLAUDE.md (tabela das tarefas agendadas da conta T). Mudou o cron
# na tarefa, mude aqui — e mude o `desde`, senão o histórico anterior vira falta.
# A tolerância do heartbeat tem de ficar abaixo de uma hora: com mais, a execução
# das 11:37 seria contada para o horário das 10:37 e esconderia a falta.
AGENDAS: dict[str, tuple[Agenda, ...]] = {
    "trabalho": (
        # A janela 10–20 entrou no meio do dia 23/11: o cron conta a partir do 24.
        Agenda("heartbeat-trabalho", tuple(range(10, 20)), 37, UTEIS,
               date(2026, 11, 24), timedelta(minutes=55)),
        Agenda("fechamento", (5,), 7, TODOS, date(2026, 11, 23), timedelta(hours=3)),
        Agenda("reunioes", (20,), 52, UTEIS, date(2026, 11, 23), timedelta(hours=3)),
    ),
    # As tarefas da conta P existem e estão desligadas (CLAUDE.md, F5). Entram
    # aqui no dia em que forem ligadas, com esse dia no `desde`.
    "pessoal": (),
}


def _instante(texto: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def carregar_execucoes(caminho: Path) -> dict[str, list[datetime]]:
    """`inicio` de cada linha, por tarefa. Linha quebrada é ignorada, não fatal."""
    por_tarefa: dict[str, list[datetime]] = {}
    if not caminho.exists():
        return por_tarefa
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        try:
            reg = json.loads(linha)
        except json.JSONDecodeError:
            continue
        inicio = _instante(reg.get("inicio", ""))
        tarefa = reg.get("tarefa")
        if inicio and tarefa:
            por_tarefa.setdefault(tarefa, []).append(inicio)
    for lista in por_tarefa.values():
        lista.sort()
    return por_tarefa


def faltas(agendas: tuple[Agenda, ...], execucoes: dict[str, list[datetime]],
           inicio: datetime, fim: datetime) -> list[tuple[str, datetime]]:
    """Horários esperados em [inicio, fim) sem nenhuma execução na janela deles.

    `fim` deve ficar uma tolerância atrás de agora: o horário que ainda pode
    estar rodando não é falta.
    """
    achadas: list[tuple[str, datetime]] = []
    dia = inicio.astimezone(MADRID).date()
    ultimo = fim.astimezone(MADRID).date()
    while dia <= ultimo:
        for ag in agendas:
            rodadas = execucoes.get(ag.tarefa, [])
            for h in ag.horarios(dia):
                if not (inicio <= h < fim) or h + ag.tolerancia > fim:
                    continue
                if not any(h - ANTES <= r < h + ag.tolerancia for r in rodadas):
                    achadas.append((ag.tarefa, h))
        dia += timedelta(days=1)
    achadas.sort(key=lambda par: par[1])
    return achadas


def fuso_duplo(h: datetime) -> str:
    m, b = h.astimezone(MADRID), h.astimezone(BRT)
    return f"{m:%d/%m %H:%M} Madrid / {b:%H:%M} BRT"


def _data(texto: str) -> date:
    try:
        return date.fromisoformat(texto)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"data inválida: {texto} (use YYYY-MM-DD)") from e


def cmd_faltas(args: argparse.Namespace, agora: datetime | None = None) -> int:
    agora = agora or datetime.now(timezone.utc)
    agendas = AGENDAS.get(args.perfil)
    if agendas is None:
        print(f"perfil desconhecido: {args.perfil}", file=sys.stderr)
        return 2

    hoje = agora.astimezone(MADRID).date()
    desde = args.desde or hoje - timedelta(days=args.dias)
    inicio = datetime.combine(desde, time(0), MADRID)
    fim = agora
    if args.ate:
        fim = min(fim, datetime.combine(args.ate + timedelta(days=1), time(0), MADRID))

    caminho = args.arquivo or RAIZ / "state" / args.perfil / "runs.ndjson"
    achadas = faltas(agendas, carregar_execucoes(caminho), inicio, fim)

    if args.json:
        print(json.dumps({
            "perfil": args.perfil,
            "desde": inicio.isoformat(),
            "ate": fim.isoformat(),
            "faltas": [{"tarefa": t, "horario": h.isoformat(), "legivel": fuso_duplo(h)}
                       for t, h in achadas],
        }, ensure_ascii=False, indent=2))
    elif not achadas:
        print(f"nenhuma execução perdida ({args.perfil}, desde {desde:%d/%m})")
    else:
        print(f"{len(achadas)} execução(ões) perdida(s) ({args.perfil}, desde {desde:%d/%m}):")
        for t, h in achadas:
            print(f"- {t} — {fuso_duplo(h)}")
    return 1 if achadas else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("faltas", help="horários esperados sem execução registrada")
    f.add_argument("--dias", type=int, default=1,
                   help="quantos dias para trás, além de hoje (padrão 1: ontem e hoje)")
    f.add_argument("--desde", type=_data, help="primeiro dia (Madrid), vence --dias")
    f.add_argument("--ate", type=_data, help="último dia (Madrid), inclusive")
    f.add_argument("--perfil", default="trabalho", choices=sorted(AGENDAS))
    f.add_argument("--arquivo", type=Path, help="outro runs.ndjson (para teste)")
    f.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    return cmd_faltas(args)


if __name__ == "__main__":
    sys.exit(main())
