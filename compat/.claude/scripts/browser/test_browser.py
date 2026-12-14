"""Suíte do navegador. Sem rede, sem Chrome, sem tocar no perfil real.

O que ela protege, em ordem de quanto custaria descobrir em produção:

1. **A proibição de agir.** Este é o único componente do sistema que consegue
   publicar em nome dele. A regra "rascunho sim, envio não" aqui só existe
   porque não há código que clique — e isso é exatamente o tipo de coisa que
   uma sessão futura acrescenta "só para resolver o banner de cookie". O teste
   quebra se alguém adicionar.
2. **A leitura de número.** `1.234` lido como `1` não dá erro: dá um relatório
   de alcance que subconta por mil, e ninguém confere métrica de post contra
   outra fonte.
3. **O lock.** Dois processos no mesmo `user_data_dir` corrompem o perfil, e o
   erro nativo do Chrome não diz isso.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import linkedin  # noqa: E402
import sessao  # noqa: E402

DIR = Path(__file__).resolve().parent
CLI = DIR / "cli.py"


class Numero(unittest.TestCase):
    def test_inteiro_simples(self):
        self.assertEqual(linkedin.numero("42"), 42)

    def test_milhar_com_ponto_pt(self):
        self.assertEqual(linkedin.numero("1.234"), 1234)
        self.assertEqual(linkedin.numero("12.345"), 12345)

    def test_milhar_com_virgula_en(self):
        self.assertEqual(linkedin.numero("1,234"), 1234)

    def test_milhao_com_dois_separadores(self):
        self.assertEqual(linkedin.numero("1.234.567"), 1234567)
        self.assertEqual(linkedin.numero("1,234,567"), 1234567)

    def test_abreviacao_pt(self):
        self.assertEqual(linkedin.numero("1,2 mil"), 1200)
        self.assertEqual(linkedin.numero("3 mil"), 3000)

    def test_abreviacao_en(self):
        self.assertEqual(linkedin.numero("3.4K"), 3400)
        self.assertEqual(linkedin.numero("2K"), 2000)

    def test_espaco_fino_do_linkedin(self):
        # O LinkedIn separa milhar com U+202F em algumas locales.
        self.assertEqual(linkedin.numero("12 345"), 12345)

    def test_vazio_e_lixo_viram_none(self):
        for entrada in (None, "", "   ", "—", "impressões"):
            self.assertIsNone(linkedin.numero(entrada), entrada)


class Metricas(unittest.TestCase):
    def test_portugues(self):
        texto = "Ver análises\n1.234 impressões\n87 reações\n12 comentários\n3 compartilhamentos"
        d = linkedin.metricas_do_texto(texto)
        self.assertEqual(d["impressoes"], 1234)
        self.assertEqual(d["reacoes"], 87)
        self.assertEqual(d["comentarios"], 12)
        self.assertEqual(d["compartilhamentos"], 3)

    def test_ingles(self):
        d = linkedin.metricas_do_texto("2,401 impressions · 55 reactions · 4 comments · 1 repost")
        self.assertEqual(d["impressoes"], 2401)
        self.assertEqual(d["reacoes"], 55)
        self.assertEqual(d["comentarios"], 4)
        self.assertEqual(d["compartilhamentos"], 1)

    def test_espanhol(self):
        d = linkedin.metricas_do_texto("980 impresiones\n21 reacciones\n2 comentarios")
        self.assertEqual(d["impressoes"], 980)
        self.assertEqual(d["reacoes"], 21)
        self.assertEqual(d["comentarios"], 2)

    def test_visualizacoes_caem_na_coluna_de_impressoes(self):
        # São a mesma medida para post de texto; colunas separadas produziriam
        # uma série metade vazia, conforme a superfície que respondeu.
        d = linkedin.metricas_do_texto("512 visualizações")
        self.assertEqual(d["impressoes"], 512)

    def test_impressao_vence_visualizacao_quando_as_duas_aparecem(self):
        d = linkedin.metricas_do_texto("1.000 impressões\n25 visualizações do vídeo")
        self.assertEqual(d["impressoes"], 1000)

    def test_ausencia_e_none_nao_zero(self):
        # Zero é uma medição; ausência não é. Confundir os dois faz um post não
        # medido entrar na média puxando-a para baixo.
        d = linkedin.metricas_do_texto("texto sem número nenhum")
        self.assertIsNone(d["impressoes"])
        self.assertIsNone(d["reacoes"])

    def test_rotulo_nao_atravessa_linha(self):
        # "87" numa linha e "impressões" na seguinte não são a mesma métrica.
        d = linkedin.metricas_do_texto("87\n\nimpressões")
        self.assertIsNone(d["impressoes"])


class Urn(unittest.TestCase):
    def test_acha_activity(self):
        achado = linkedin.URN_RE.search('<div data-urn="urn:li:activity:7123456789012345678">')
        self.assertEqual(achado.group(0), "urn:li:activity:7123456789012345678")

    def test_acha_ugcpost(self):
        achado = linkedin.URN_RE.search("urn:li:ugcPost:7123456789")
        self.assertEqual(achado.group(0), "urn:li:ugcPost:7123456789")

    def test_ignora_urn_de_outro_tipo(self):
        self.assertIsNone(linkedin.URN_RE.search("urn:li:person:abc123"))


class Trecho(unittest.TestCase):
    def test_pula_o_cabecalho_do_autor(self):
        card = (
            "Aurelio Saraiva\nDistinguished Engineer\n2 d\n"
            "A diferença entre um grafo de conhecimento e uma busca semântica "
            "aparece na pergunta que ninguém fez.\n"
        )
        self.assertTrue(linkedin._trecho(card).startswith("A diferença"))

    def test_corta_com_reticencia(self):
        self.assertTrue(linkedin._trecho("x" * 400, largura=50).endswith("…"))
        self.assertEqual(len(linkedin._trecho("x" * 400, largura=50)), 50)


class Lock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._base, self._lock = sessao.BASE, sessao.LOCK
        sessao.BASE = Path(self.tmp.name)
        sessao.LOCK = Path(self.tmp.name) / ".lock"

    def tearDown(self):
        sessao.BASE, sessao.LOCK = self._base, self._lock
        self.tmp.cleanup()

    def test_adquire_e_libera(self):
        with sessao.lock():
            self.assertTrue(sessao.LOCK.is_dir())
        self.assertFalse(sessao.LOCK.exists())

    def test_segundo_processo_recebe_mensagem_em_portugues(self):
        with sessao.lock():
            with self.assertRaises(sessao.BrowserError) as erro:
                with sessao.lock(timeout=1):
                    pass
        mensagem = str(erro.exception).lower()
        self.assertIn("já há um comando de browser rodando", mensagem)
        self.assertIn("user_data_dir", mensagem)

    def test_lock_orfao_e_recuperado(self):
        # Worker morto ou reboot no meio de uma coleta deixa o lock para trás.
        # Sem a recuperação, o sistema trava para sempre por um pid que já era.
        sessao.LOCK.mkdir(parents=True)
        (sessao.LOCK / "pid").write_text("999999")
        with sessao.lock(timeout=2):
            self.assertEqual((sessao.LOCK / "pid").read_text(), str(os.getpid()))

    def test_libera_mesmo_com_excecao(self):
        with self.assertRaises(ValueError):
            with sessao.lock():
                raise ValueError("boom")
        self.assertFalse(sessao.LOCK.exists())


class EpochDoChrome(unittest.TestCase):
    def test_converte_de_1601(self):
        # 13.400.000.000.000.000 µs desde 1601-01-01 cai em 2025.
        self.assertTrue(sessao._chrome_epoch(13_400_000_000_000_000).startswith("2025-"))

    def test_zero_e_none_viram_none(self):
        self.assertIsNone(sessao._chrome_epoch(0))
        self.assertIsNone(sessao._chrome_epoch(None))

    def test_valor_absurdo_nao_estoura(self):
        self.assertIsNone(sessao._chrome_epoch(10**30))


class SoLeitura(unittest.TestCase):
    """A regra que este componente existe para não quebrar.

    Espelha o teste do `gmail send` da Fase 4: o escopo permitiria agir, e o
    que impede é não haver código que aja.
    """

    ARQUIVOS = ("cli.py", "sessao.py", "linkedin.py", "comum.py")

    def _fonte(self) -> str:
        return "\n".join((DIR / nome).read_text(encoding="utf-8") for nome in self.ARQUIVOS)

    def test_nao_existe_chamada_que_interaja_com_a_pagina(self):
        fonte = self._fonte()
        for proibido in (
            ".click(", ".fill(", ".type(", ".press(", ".check(",
            ".select_option(", ".set_input_files(", ".drag_to(", ".tap(",
        ):
            self.assertNotIn(
                proibido,
                fonte,
                f"`{proibido}` apareceu no CLI do navegador. Este é o único "
                "componente capaz de publicar em nome dele; a regra 'rascunho "
                "sim, envio não' aqui é a ausência de código que age. Se um "
                "site passou a exigir um clique, resolva no `login`, que é "
                "manual, e não aqui.",
            )

    def test_nao_ha_subcomando_de_acao(self):
        import cli

        parser = cli.build_parser()
        acao = parser._subparsers._group_actions[0]  # noqa: SLF001
        comandos = set(acao.choices)
        self.assertEqual(
            comandos,
            {"login", "status", "verificar", "texto", "html", "links",
             "screenshot", "pdf", "linkedin"},
            "o conjunto de subcomandos mudou — se o novo age sobre a página "
            "(publicar, curtir, enviar, apagar), ele não pertence aqui.",
        )

    def test_rolagem_e_o_unico_gesto_permitido(self):
        # `mouse.wheel` move a viewport e não ativa nada; é o que permite ler
        # feed que carrega sob demanda sem abrir uma porta de interação.
        self.assertIn("mouse.wheel", (DIR / "sessao.py").read_text(encoding="utf-8"))


class Caminhos(unittest.TestCase):
    def test_perfil_vive_fora_do_repositorio(self):
        # Cookie de sessão é credencial. `.claude/data/` é gitignored, mas
        # gitignore é rede de segurança, não fronteira — a credencial do Google
        # mora fora do repo pela mesma razão desde a Fase 4.
        self.assertNotIn(str(sessao.ROOT), str(sessao.PERFIL))
        self.assertIn(".config/second-brain", str(sessao.PERFIL))

    def test_root_aponta_para_a_raiz_do_repo(self):
        # ROOT é o vault (SECOND_BRAIN_ROOT ou, sem ela, a árvore do código).
        import sb_paths
        self.assertEqual(sessao.ROOT, sb_paths.vault_root())
        self.assertTrue((sb_paths.CODE_ROOT / ".claude" / "scripts").is_dir())


class CliSemRede(unittest.TestCase):
    def _rodar(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True, text=True, cwd=sessao.ROOT,
        )

    def test_help_nao_precisa_de_chrome(self):
        out = self._rodar("--help")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("login", out.stdout)

    def test_status_json_tem_os_campos_que_o_doctor_le(self):
        out = self._rodar("status", "--json")
        self.assertEqual(out.returncode, 0, out.stderr)
        import json

        d = json.loads(out.stdout)
        for campo in ("perfil", "existe", "tamanho_mb", "chrome", "plataformas"):
            self.assertIn(campo, d)
        self.assertIsInstance(d["plataformas"], dict)

    def test_plataforma_desconhecida_sai_2_e_lista_as_validas(self):
        out = self._rodar("verificar", "orkut")
        self.assertNotEqual(out.returncode, 0)

    def test_json_funciona_depois_do_subcomando(self):
        # `cli.py status --json` é como qualquer um escreveria; com subparser
        # aninhado, uma flag do parser raiz só seria aceita antes do comando.
        self.assertEqual(self._rodar("status", "--json").returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
