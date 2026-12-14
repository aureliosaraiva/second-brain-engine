#!/usr/bin/env python3
"""Suíte de sb_paths: raiz do vault, configuração e perfil do workspace.

Sem rede e sem tocar em vault real: tudo em diretório temporário.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sb_paths  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self._cwd = os.getcwd()
        self._env = dict(os.environ)
        for k in list(os.environ):
            if k.startswith("SECOND_BRAIN_"):
                del os.environ[k]

    def tearDown(self):
        os.chdir(self._cwd)
        os.environ.clear()
        os.environ.update(self._env)
        self._tmp.cleanup()

    def vault(self, nome: str, config: str = "") -> Path:
        v = self.tmp / nome
        (v / "workspace").mkdir(parents=True)
        (v / "workspace" / "config.env").write_text(config, encoding="utf-8")
        return v


class Raiz(Base):
    def test_sem_nada_e_a_arvore_do_codigo(self):
        os.chdir(self.tmp)
        self.assertEqual(sb_paths.vault_root(), sb_paths.CODE_ROOT)

    def test_variavel_vence(self):
        v = self.vault("a")
        outro = self.vault("b")
        os.chdir(outro)
        os.environ["SECOND_BRAIN_ROOT"] = str(v)
        self.assertEqual(sb_paths.vault_root(), v)

    def test_variavel_para_diretorio_inexistente_aborta(self):
        os.environ["SECOND_BRAIN_ROOT"] = str(self.tmp / "nao-existe")
        with self.assertRaises(SystemExit):
            sb_paths.vault_root()

    def test_vault_que_contem_o_diretorio_atual(self):
        v = self.vault("a")
        dentro = v / "memory" / "x"
        dentro.mkdir(parents=True)
        os.chdir(dentro)
        self.assertEqual(sb_paths.vault_root(), v)


class Config(Base):
    def test_arquivo_do_workspace(self):
        v = self.vault("a", "# comentario\nSECOND_BRAIN_LEDGER_ID = 'abc'\n")
        os.chdir(v)
        self.assertEqual(sb_paths.setting("LEDGER_ID"), "abc")

    def test_variavel_vence_o_arquivo(self):
        v = self.vault("a", "SECOND_BRAIN_LEDGER_ID=abc\n")
        os.chdir(v)
        os.environ["SECOND_BRAIN_LEDGER_ID"] = "xyz"
        self.assertEqual(sb_paths.setting("LEDGER_ID"), "xyz")

    def test_ausente_devolve_o_padrao(self):
        os.chdir(self.vault("a"))
        self.assertEqual(sb_paths.setting("LEDGER_ID"), "")
        self.assertEqual(sb_paths.setting("TASKS_PROJECT_NUMBER", "1"), "1")


class Perfil(Base):
    def test_arquivo_vence_a_variavel(self):
        os.chdir(self.vault("p", "SECOND_BRAIN_PROFILE=pessoal\n"))
        os.environ["SECOND_BRAIN_PROFILE"] = "trabalho"
        self.assertEqual(sb_paths.profile(), "pessoal")

    def test_sem_arquivo_vale_a_variavel(self):
        os.chdir(self.tmp)
        os.environ["SECOND_BRAIN_ROOT"] = str(self.tmp)
        os.environ["SECOND_BRAIN_PROFILE"] = "pessoal"
        self.assertEqual(sb_paths.profile(), "pessoal")

    def test_padrao_e_valor_invalido(self):
        os.chdir(self.vault("a", "SECOND_BRAIN_PROFILE=qualquer\n"))
        self.assertEqual(sb_paths.profile(), "trabalho")


if __name__ == "__main__":
    unittest.main(verbosity=2)
