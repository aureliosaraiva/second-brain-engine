"""Suíte do grafo do cofre. Sem rede, sem credencial, sem tocar no vault real.

Cada caso aqui é um defeito que apareceu construindo o `graph.py`, não uma
hipótese. Os três que mais custaram:

- seis `README.md` no vault colapsavam num nó só, e `Home.md` — que linka por
  caminho — virava uma estrela de seis pontas que não existe;
- `title: [Trust] Daily` sem aspas é sequência YAML inválida, e o Obsidian perde
  as propriedades da nota **sem mensagem de erro**;
- o `crase --aplicar` reescreveu `SOUL.md`, que é intocável por design — o hook
  não pega, porque o comando não cita o arquivo.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import graph  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / "graph.py"


class Texto(unittest.TestCase):
    def test_slug_tira_acento_e_caixa(self):
        self.assertEqual(graph.slug("Eduardo Maçan"), "eduardo-macan")
        self.assertEqual(graph.slug("  André   Paz  "), "andre-paz")
        self.assertEqual(graph.slug("[Trust] Daily"), "trust-daily")

    def test_slug_nao_deixa_hifen_nas_pontas(self):
        self.assertEqual(graph.slug("--- oi ---"), "oi")

    def test_apelido_sai_do_nome(self):
        self.assertEqual(
            graph.apelido("Marcelo Rodrigues (Marcelinho)"),
            ("Marcelo Rodrigues", "Marcelinho"),
        )

    def test_nome_sem_parenteses_nao_tem_apelido(self):
        self.assertEqual(graph.apelido("Renan Santos"), ("Renan Santos", None))

    def test_wikilink_dentro_de_bloco_de_codigo_nao_e_aresta(self):
        # Senão a documentação do próprio vault passa a inventar relação: a
        # skill que *ensina* a escrever `[[eduardo-macan]]` viraria um link.
        texto = "antes [[real]]\n```\nexemplo [[falso]]\n```\ndepois `[[inline]]`"
        self.assertEqual(graph.extrair_links(texto), ["real"])

    def test_link_preserva_o_caminho_quando_ele_veio_escrito(self):
        self.assertEqual(
            graph.extrair_links("[[00-Inbox/README|Inbox]] e [[README]]"),
            ["00-Inbox/README", "README"],
        )

    def test_link_com_ancora_e_alias_resolve_para_a_nota(self):
        self.assertEqual(graph.extrair_links("[[nota#secao|rótulo]]"), ["nota"])

    def test_frontmatter_le_lista_em_bloco_e_em_linha(self):
        meta = graph.ler_frontmatter("---\naliases:\n  - Macan\n  - Edu\ntipo: pessoa\n---\ncorpo")
        self.assertEqual(meta["aliases"], ["Macan", "Edu"])
        self.assertEqual(meta["tipo"], "pessoa")
        meta2 = graph.ler_frontmatter('---\naliases: [Macan, "Edu"]\n---\n')
        self.assertEqual(meta2["aliases"], ["Macan", "Edu"])


class Yaml(unittest.TestCase):
    def test_colchete_inicial_e_citado(self):
        self.assertEqual(graph.yaml_valor("[Trust] Daily"), '"[Trust] Daily"')

    def test_dois_pontos_no_meio_e_citado(self):
        self.assertEqual(graph.yaml_valor("Entrevista: PagBank"), '"Entrevista: PagBank"')

    def test_nome_comum_nao_ganha_aspas(self):
        self.assertEqual(graph.yaml_valor("Ronaldo Dias"), "Ronaldo Dias")

    def test_aspas_internas_sao_escapadas(self):
        self.assertEqual(graph.yaml_valor('o "daily"'), '"o \\"daily\\""')

    def test_saida_sempre_reparseavel(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("pyyaml ausente")
        # Citado preserva o valor byte a byte — inclusive espaço nas pontas.
        for v in ["[Trust] Daily", "A: B", "*ref", "- item", "  espaço  ",
                  "#tag", "Ana", 'o "daily"', "true", "sim # não", "C:\\x"]:
            with self.subTest(v=v):
                lido = yaml.safe_load(f"title: {graph.yaml_valor(v)}\n")["title"]
                self.assertEqual(lido, v)


class Vault(unittest.TestCase):
    """Monta um vault de mentira e aponta o graph.py para ele."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # /var é symlink para /private/var no macOS; sem resolve() o
        # relative_to() de dentro do graph.py falha por um motivo que não é o
        # do teste.
        self.raiz = Path(self.tmp.name).resolve()
        self._raiz_real = graph.ROOT
        graph.ROOT = self.raiz
        (self.raiz / "memory").mkdir()

    def tearDown(self):
        graph.ROOT = self._raiz_real
        self.tmp.cleanup()

    def escreve(self, rel: str, conteudo: str):
        p = self.raiz / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(conteudo, encoding="utf-8")
        return p

    # -- identidade do nó ---------------------------------------------------

    def test_basenames_iguais_sao_nos_diferentes(self):
        self.escreve("00-Inbox/README.md", "a")
        self.escreve("01-Projetos/README.md", "b")
        notas, _ = graph.carregar()
        self.assertIn("00-Inbox/README", notas)
        self.assertIn("01-Projetos/README", notas)

    def test_basename_ambiguo_nao_resolve_sozinho(self):
        self.escreve("00-Inbox/README.md", "a")
        self.escreve("01-Projetos/README.md", "b")
        self.escreve("memory/x.md", "vou para [[README]]")
        notas, _ = graph.carregar()
        # Resolver para um dos dois seria pior que não resolver: inventaria
        # uma aresta que o Obsidian não desenha.
        self.assertEqual(notas["memory/x"].saida, set())
        self.assertIn("README", notas["memory/x"].quebrados)

    def test_basename_ambiguo_resolve_com_caminho(self):
        self.escreve("00-Inbox/README.md", "a")
        self.escreve("01-Projetos/README.md", "b")
        self.escreve("memory/x.md", "vou para [[00-Inbox/README]]")
        notas, _ = graph.carregar()
        self.assertEqual(notas["memory/x"].saida, {"00-Inbox/README"})

    def test_alias_do_frontmatter_resolve(self):
        self.escreve("memory/eduardo-macan.md", "---\naliases:\n  - Macan\n---\n")
        self.escreve("memory/x.md", "falei com [[Macan]]")
        notas, _ = graph.carregar()
        self.assertEqual(notas["memory/x"].saida, {"memory/eduardo-macan"})

    def test_aresta_tem_as_duas_pontas(self):
        self.escreve("memory/a.md", "vai para [[b]]")
        self.escreve("memory/b.md", "sou o destino")
        notas, _ = graph.carregar()
        self.assertEqual(notas["memory/a"].saida, {"memory/b"})
        self.assertEqual(notas["memory/b"].entrada, {"memory/a"})
        self.assertEqual(notas["memory/b"].grau, 1)

    def test_autolink_nao_conta_como_aresta(self):
        self.escreve("memory/a.md", "eu sou [[a]]")
        notas, _ = graph.carregar()
        self.assertEqual(notas["memory/a"].grau, 0)

    # -- métricas -----------------------------------------------------------

    def test_orfa_e_nota_sem_nenhuma_ponta(self):
        self.escreve("memory/a.md", "[[b]]")
        self.escreve("memory/b.md", "destino")
        self.escreve("memory/sozinha.md", "ninguém me cita")
        notas, _ = graph.carregar()
        m = graph.metricas(notas)
        self.assertEqual(m["orfaos"], 1)
        self.assertEqual(m["arestas"], 1)
        self.assertEqual(m["nos"], 3)

    def test_ilha_conta_componente_ignorando_direcao(self):
        self.escreve("memory/a.md", "[[b]]")
        self.escreve("memory/b.md", "x")
        self.escreve("memory/c.md", "[[d]]")
        self.escreve("memory/d.md", "y")
        notas, _ = graph.carregar()
        self.assertEqual(graph.metricas(notas)["componentes"], 2)

    def test_link_para_nota_inexistente_e_semente_nao_erro(self):
        # Regra do vault: link para o que não existe marca o que vale escrever.
        self.escreve("memory/a.md", "[[ainda-nao-escrita]]")
        notas, _ = graph.carregar()
        self.assertEqual(graph.metricas(notas)["sementes"], 1)
        self.assertEqual(graph.metricas(notas)["arestas"], 0)

    # -- crase --------------------------------------------------------------

    def _crase(self, **kw):
        args = type("A", (), {"aplicar": True, "incluir_daily": False, **kw})()
        return graph.cmd_crase(args)

    def test_crase_vira_wikilink_quando_a_nota_existe(self):
        self.escreve("memory/product-loan.md", "sou o projeto")
        alvo = self.escreve("memory/a.md", "detalhe em `memory/product-loan.md` ok")
        self._crase()
        self.assertIn("[[product-loan]]", alvo.read_text(encoding="utf-8"))

    def test_crase_nao_toca_caminho_que_nao_e_nota(self):
        alvo = self.escreve("memory/a.md", "veja `_raw/reunioes/x.md` e `docs/events.md`")
        self._crase()
        texto = alvo.read_text(encoding="utf-8")
        self.assertIn("`_raw/reunioes/x.md`", texto)
        self.assertIn("`docs/events.md`", texto)

    def test_crase_nao_cria_autolink(self):
        alvo = self.escreve("memory/a.md", "eu sou `memory/a.md`")
        self._crase()
        self.assertIn("`memory/a.md`", alvo.read_text(encoding="utf-8"))

    def test_crase_pula_daily_por_padrao(self):
        self.escreve("memory/x.md", "destino")
        alvo = self.escreve("memory/trabalho/daily/2026-09-15.md", "veja `memory/x.md`")
        self._crase()
        self.assertIn("`memory/x.md`", alvo.read_text(encoding="utf-8"))

    def test_crase_entra_no_daily_quando_pedido(self):
        self.escreve("memory/x.md", "destino")
        alvo = self.escreve("memory/trabalho/daily/2026-09-15.md", "veja `memory/x.md`")
        self._crase(incluir_daily=True)
        self.assertIn("[[x]]", alvo.read_text(encoding="utf-8"))

    def test_crase_nunca_escreve_em_soul(self):
        # O hook `protect-soul.sh` não alcança este caminho: o comando que roda
        # é `graph.py crase`, e não cita SOUL.md em lugar nenhum.
        self.escreve("memory/x.md", "destino")
        original = "regra em `memory/x.md`"
        alvo = self.escreve("memory/SOUL.md", original)
        self._crase()
        self.assertEqual(alvo.read_text(encoding="utf-8"), original)

    # -- bloco gerado -------------------------------------------------------

    def test_bloco_novo_nasce_com_frontmatter_e_titulo(self):
        p = self.raiz / "memory/nova.md"
        estado = graph._escrever_bloco(p, "---\ntipo: pessoa\n---", "# Nova", "corpo")
        self.assertEqual(estado, "criada")
        t = p.read_text(encoding="utf-8")
        self.assertIn("tipo: pessoa", t)
        self.assertIn(graph.MARCADOR_INICIO, t)

    def test_segunda_passada_identica_nao_reescreve(self):
        p = self.raiz / "memory/nova.md"
        graph._escrever_bloco(p, "---\ntipo: pessoa\n---", "# Nova", "corpo")
        self.assertEqual(
            graph._escrever_bloco(p, "---\ntipo: pessoa\n---", "# Nova", "corpo"), "igual"
        )

    def test_prosa_escrita_a_mao_sobrevive_a_atualizacao(self):
        p = self.escreve("memory/pessoa.md", "---\nname: X\n---\n\n# X\n\nProsa preciosa.\n")
        graph._escrever_bloco(p, "ignorado", "ignorado", "gerado v1")
        graph._escrever_bloco(p, "ignorado", "ignorado", "gerado v2")
        t = p.read_text(encoding="utf-8")
        self.assertIn("Prosa preciosa.", t)
        self.assertIn("gerado v2", t)
        self.assertNotIn("gerado v1", t)
        self.assertEqual(t.count(graph.MARCADOR_INICIO), 1)

    def test_bloco_recusa_escrever_em_protegido(self):
        p = self.raiz / "memory/SOUL.md"
        p.write_text("identidade", encoding="utf-8")
        self.assertEqual(graph._escrever_bloco(p, "x", "y", "z"), "protegida")
        self.assertEqual(p.read_text(encoding="utf-8"), "identidade")


class Ruido(unittest.TestCase):
    def test_squad_e_sala_nao_sao_pessoa(self):
        for nome in ["Financial Risk - Trust Squad", "User Account Squad",
                     "Foundation Tribe", "Core Components Contracts"]:
            with self.subTest(nome=nome):
                self.assertTrue(graph.PADRAO_TIME.search(nome))

    def test_nome_de_gente_nao_casa_com_time(self):
        for nome in ["Ronaldo Dias", "Erika Miwa Takahama", "André Paz"]:
            with self.subTest(nome=nome):
                self.assertIsNone(graph.PADRAO_TIME.search(nome))

    def test_o_dono_do_cofre_fica_de_fora(self):
        # Um nó ligado a todas as 1.376 reuniões não distingue nada.
        self.assertIn("aurelio saraiva", graph.DONO)


class CLI(unittest.TestCase):
    """O contrato de saída, do jeito que as rotinas o consomem."""

    def test_status_json_tem_os_campos_que_o_doctor_le(self):
        out = subprocess.run(
            [sys.executable, str(SCRIPT), "status", "--json", "--sem-historico"],
            capture_output=True, text=True, cwd=SCRIPT.parents[2],
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        d = json.loads(out.stdout)
        for campo in ("nos", "arestas", "densidade", "orfaos", "orfaos_pct", "componentes"):
            self.assertIn(campo, d)
            self.assertIsInstance(d[campo], (int, float))

    def test_vocabulario_compacto_so_emite_linha_linkavel(self):
        if not (graph.ROOT / "memory").is_dir():
            self.skipTest("sem vault: defina SECOND_BRAIN_ROOT para exercitar o vocabulário real")
        out = subprocess.run(
            [sys.executable, str(SCRIPT), "vocabulario", "--compacto"],
            capture_output=True, text=True, cwd=SCRIPT.parents[2],
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        linhas = [l for l in out.stdout.splitlines() if l.strip()]
        self.assertTrue(linhas, "vocabulário vazio — o flush perderia a lista")
        for l in linhas:
            self.assertTrue(l.startswith("[["), f"linha não linkável: {l}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
