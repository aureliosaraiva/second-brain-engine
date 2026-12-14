#!/usr/bin/env python3
"""Suíte do detector de execuções perdidas — sem rede, sobre runs.ndjson sintético.

    python3 .claude/scripts/test_execucoes.py
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import execucoes as ex  # noqa: E402

HB, FE, RE = "heartbeat-trabalho", "fechamento", "reunioes"


def linha(tarefa: str, inicio_madrid: str, resultado: str = "ok") -> str:
    """`inicio_madrid` como '2026-11-27 14:38'; grava em UTC, como o sync.sh."""
    dt = datetime.fromisoformat(inicio_madrid).replace(tzinfo=ex.MADRID)
    ini = dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.dumps({"tarefa": tarefa, "perfil": "trabalho", "inicio": ini,
                       "fim": ini, "resultado": resultado})


def semana_cheia(dia: str, menos: set[str] = frozenset()) -> list[str]:
    """Todas as execuções de um dia útil, menos as marcadas ('hb:14', 'fe', 're')."""
    out = [] if "fe" in menos else [linha(FE, f"{dia} 05:08")]
    out += [linha(HB, f"{dia} {h:02d}:38") for h in range(10, 20) if f"hb:{h}" not in menos]
    if "re" not in menos:
        out.append(linha(RE, f"{dia} 20:53"))
    return out


class Detector(unittest.TestCase):
    def rodar(self, linhas: list[str], agora_madrid: str, **kw) -> tuple[int, dict]:
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "runs.ndjson"
            arq.write_text("\n".join(linhas) + "\n", encoding="utf-8")
            ns = argparse.Namespace(dias=kw.get("dias", 1), desde=kw.get("desde"),
                                    ate=kw.get("ate"), perfil="trabalho",
                                    arquivo=arq, json=True)
            agora = datetime.fromisoformat(agora_madrid).replace(tzinfo=ex.MADRID)
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = ex.cmd_faltas(ns, agora=agora)
            return code, json.loads(buf.getvalue())

    def pares(self, saida: dict) -> list[tuple[str, str]]:
        return [(f["tarefa"], f["horario"][5:16]) for f in saida["faltas"]]

    def test_dia_completo_nao_acusa(self):
        code, out = self.rodar(semana_cheia("2026-12-03") + semana_cheia("2026-12-04"),
                               "2026-12-05 04:00")
        self.assertEqual(code, 0)
        self.assertEqual(out["faltas"], [])

    def test_sexta_27_11_com_duas_execucoes(self):
        """O caso real: só 14:38 e 15:38 Madrid."""
        menos = {f"hb:{h}" for h in range(10, 20) if h not in (14, 15)}
        code, out = self.rodar(semana_cheia("2026-11-27", menos), "2026-11-27 23:59",
                               dias=0)
        self.assertEqual(code, 1)
        horas = [h for t, h in self.pares(out) if t == HB]
        self.assertEqual(len(horas), 8)
        self.assertNotIn("11-27T14:37", horas)

    def test_fechamento_de_sabado_ausente(self):
        """28/11 é sábado: o fechamento roda todo dia, heartbeat e reuniões não."""
        code, out = self.rodar([], "2026-11-28 23:00", dias=0)
        self.assertEqual(self.pares(out), [(FE, "11-28T05:07")])
        self.assertEqual(code, 1)

    def test_segunda_30_11_reunioes_ausente(self):
        linhas = semana_cheia("2026-11-30", {"re", "fe"})
        code, out = self.rodar(linhas, "2026-12-01 04:00", dias=1)
        self.assertIn((RE, "11-30T20:52"), self.pares(out))
        self.assertIn((FE, "11-30T05:07"), self.pares(out))

    def test_horario_ainda_em_curso_nao_e_falta(self):
        """Às 10:50 o ciclo das 10:37 ainda pode estar rodando."""
        code, out = self.rodar([linha(FE, "2026-12-04 05:08")], "2026-12-04 10:50",
                               dias=0)
        self.assertEqual(code, 0, out)

    def test_execucao_atrasada_dentro_da_tolerancia_conta(self):
        linhas = semana_cheia("2026-12-04", {"hb:12"}) + [linha(HB, "2026-12-04 13:20")]
        # 13:20 cai na janela das 12:37 (até 13:32) — e também na das 13:37? Não:
        # 13:37 − 5 min = 13:32. Então 12:37 fica coberto e 13:37 tem o seu 13:38.
        code, out = self.rodar(linhas, "2026-12-05 04:00", dias=1)
        self.assertEqual(out["faltas"], [])

    def test_execucao_de_outra_hora_nao_cobre_vizinha(self):
        """Duas execuções às 11:38 não cobrem o 10:37."""
        linhas = semana_cheia("2026-12-04", {"hb:10"}) + [linha(HB, "2026-12-04 11:39")]
        code, out = self.rodar(linhas, "2026-12-05 04:00", dias=1)
        self.assertEqual(self.pares(out), [(HB, "12-04T10:37")])

    def test_resultado_vazio_ou_falha_conta_como_execucao(self):
        """Falta é ausência de linha; 'falha' é outro alarme (o doctor já dá)."""
        linhas = [linha(FE, "2026-12-06 05:07", "vazio")]
        code, out = self.rodar(linhas, "2026-12-06 23:00", dias=0)
        self.assertEqual(code, 0)

    def test_fim_de_semana_nao_espera_heartbeat(self):
        code, out = self.rodar([linha(FE, "2026-12-05 05:07"), linha(FE, "2026-12-06 05:07")],
                               "2026-12-07 04:00", dias=2)
        self.assertEqual(code, 0, out)

    def test_antes_do_desde_nao_e_falta(self):
        code, out = self.rodar([], "2026-11-22 23:00", dias=3)
        self.assertEqual(out["faltas"], [])

    def test_linha_quebrada_e_ignorada(self):
        linhas = ["{quebrada", ""] + semana_cheia("2026-12-04")
        code, out = self.rodar(linhas, "2026-12-05 04:00", dias=1)
        self.assertEqual(code, 0)

    def test_dst_madrid_e_respeitado(self):
        """Em março, 10:37 Madrid muda de 09:37 para 08:37 UTC."""
        antes = ex.Agenda("x", (10,), 37, ex.TODOS, ex.date(2027, 3, 1), ex.timedelta(minutes=55))
        h1 = antes.horarios(ex.date(2027, 3, 26))[0].astimezone(timezone.utc).hour
        h2 = antes.horarios(ex.date(2027, 3, 29))[0].astimezone(timezone.utc).hour
        self.assertEqual((h1, h2), (9, 8))

    def test_tolerancia_do_heartbeat_abaixo_de_uma_hora(self):
        for ag in ex.AGENDAS["trabalho"]:
            if len(ag.horas) > 1:
                passo = min(b - a for a, b in zip(ag.horas, ag.horas[1:]))
                self.assertLessEqual(ag.tolerancia + ex.ANTES, ex.timedelta(hours=passo), ag.tarefa)

    def test_saida_texto_tem_fuso_duplo(self):
        h = datetime(2026, 11, 28, 5, 7, tzinfo=ex.MADRID)
        self.assertEqual(ex.fuso_duplo(h), "28/11 05:07 Madrid / 01:07 BRT")


if __name__ == "__main__":
    unittest.main(verbosity=1)
