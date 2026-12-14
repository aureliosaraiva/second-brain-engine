"""Suíte da gestão de tarefas. Sem rede, sem credencial, sem tocar no projeto real.

Todo `gh` é interceptado: nenhum caso aqui chama a API. O que se testa é a parte que
erra em silêncio — data relativa no fuso errado, faixa temporal que não muda, ordenação
que põe o vencido embaixo, e a invariante da duplicação entre a label `area:` e o campo
`Área`, que é o preço de ter as duas coisas.

Três casos merecem nome, porque cobrem defeito medido e não hipótese:

- **reescrever opção de single-select regenera o ID de todas elas**, inclusive as de nome
  inalterado (medido em 2026-09-18 no campo `Priority`). É por isso que `_fechar_item`
  grava o Status sempre, em vez de confiar no workflow nativo do projeto;
- **`--origem` sem dedup cria a mesma tarefa a cada ciclo** — sete heartbeats por dia
  viram sete issues da mesma reunião;
- **prazo vence prioridade na ordenação**: uma P2 que venceu ontem já custou mais que
  uma P1 sem data.
"""

from __future__ import annotations

import os

# Configuração do workspace usada pela suíte (lida no import de tarefas).
os.environ.setdefault("SECOND_BRAIN_TASKS_REPO", "aureliosaraiva/second-brain")

import argparse
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tarefas  # noqa: E402


def item(**kw) -> tarefas.Item:
    base = dict(
        item_id="PVTI_x",
        numero=1,
        titulo="t",
        url="https://example/1",
        estado="OPEN",
        labels=[],
        campos={},
    )
    base.update(kw)
    return tarefas.Item(**base)


def em(dias: int) -> str:
    return (tarefas.hoje_madrid() + timedelta(days=dias)).isoformat()


# ─────────────────────────────────────────────────────────────────────────────


class Taxonomia(unittest.TestCase):
    """A taxonomia é uma definição só; tudo mais deriva dela."""

    def test_toda_area_tem_cor_e_descricao_para_as_duas_superficies(self):
        for slug, tupla in tarefas.AREAS.items():
            self.assertEqual(len(tupla), 3, f"área `{slug}` malformada")
            rotulo, cor, desc = tupla
            self.assertTrue(rotulo and desc)
            self.assertRegex(cor, r"^[0-9a-f]{6}$", f"cor de label inválida em `{slug}`")

    def test_campos_single_select_tem_cor_e_descricao_por_opcao(self):
        # Sem isto o `zip` do bootstrap trunca em silêncio e o campo nasce com
        # menos opções do que a taxonomia declara.
        for nome, spec in tarefas.CAMPOS_SINGLE_SELECT.items():
            self.assertEqual(
                len(spec["opcoes"]), len(spec["cores"]), f"{nome}: cores não batem"
            )
            self.assertEqual(
                len(spec["opcoes"]), len(spec["desc"]), f"{nome}: descrições não batem"
            )

    def test_o_mapa_reverso_de_area_cobre_todo_rotulo(self):
        for slug, (rotulo, _, _) in tarefas.AREAS.items():
            self.assertEqual(tarefas.AREA_POR_ROTULO[rotulo], slug)

    def test_status_feito_e_uma_das_opcoes_declaradas(self):
        self.assertIn(tarefas.STATUS_FEITO, tarefas.STATUS)
        self.assertNotIn(tarefas.STATUS_FEITO, tarefas.STATUS_ABERTOS)

    def test_labels_desejadas_nao_colide_com_os_prefixos(self):
        alvo = tarefas.labels_desejadas()
        self.assertEqual(
            len(alvo),
            len(tarefas.AREAS) + len(tarefas.TIPOS) + len(tarefas.MARCADORES)
            + len(tarefas.FORMATOS),
            "duas famílias produziram a mesma label — uma delas seria sobrescrita",
        )
        self.assertIn("area:creditas", alvo)
        self.assertIn("tipo:decisao", alvo)
        self.assertIn("rapido", alvo)
        self.assertIn("formato:artigo", alvo)

    def test_label_padrao_nao_e_reintroduzida_pela_taxonomia(self):
        # `bug` é label padrão do GitHub e `tipo:bug` é da taxonomia. Se algum dia as
        # duas tiverem o mesmo nome, o bootstrap apagaria a que acabou de criar.
        alvo = tarefas.labels_desejadas()
        for padrao in tarefas.LABELS_PADRAO:
            self.assertNotIn(padrao, alvo, f"`{padrao}` está nos dois lados")


class Datas(unittest.TestCase):
    def test_data_absoluta_passa_inteira(self):
        self.assertEqual(tarefas.validar_data("2026-12-31"), "2026-12-31")

    def test_relativa_resolve_no_fuso_de_residencia(self):
        # Resolver em UTC desloca o dia inteiro em parte do ano — ele digita em Madrid.
        self.assertEqual(tarefas.validar_data("hoje"), tarefas.hoje_madrid().isoformat())
        self.assertEqual(tarefas.validar_data("amanha"), em(1))
        self.assertEqual(tarefas.validar_data("amanhã"), em(1))
        self.assertEqual(tarefas.validar_data("+3d"), em(3))

    def test_data_invalida_e_erro_com_mensagem_e_nao_stack(self):
        with self.assertRaises(tarefas.Erro):
            tarefas.validar_data("31/12/2026")
        with self.assertRaises(tarefas.Erro):
            tarefas.validar_data("semana que vem")

    def test_dia_ambiguo_nao_e_lido_como_mes(self):
        # `2026-11-09` é 9 de novembro. Ler como MM-DD casaria o mês errado em silêncio.
        self.assertEqual(
            tarefas.dias_ate("2026-11-09"),
            (date(2026, 11, 9) - tarefas.hoje_madrid()).days,
        )

    def test_prazo_vazio_nao_tem_dias(self):
        self.assertIsNone(tarefas.dias_ate(""))
        self.assertIsNone(tarefas.dias_ate("não é data"))


class Faixas(unittest.TestCase):
    """A faixa é o que impede o mesmo alerta de sair em sete ciclos seguidos."""

    def test_as_cinco_faixas(self):
        self.assertEqual(tarefas.faixa(em(-1)), "vencido")
        self.assertEqual(tarefas.faixa(em(0)), "hoje")
        self.assertEqual(tarefas.faixa(em(2)), "48h")
        self.assertEqual(tarefas.faixa(em(7)), "7d")
        self.assertEqual(tarefas.faixa(em(30)), "distante")

    def test_sem_prazo_e_faixa_propria_e_nao_vencido(self):
        # Tratar ausência de prazo como vencido faria toda ideia do backlog virar alerta.
        self.assertEqual(tarefas.faixa(""), "sem-prazo")

    def test_toda_faixa_tem_marca_na_saida(self):
        for f in ("vencido", "hoje", "48h", "7d", "distante", "sem-prazo"):
            self.assertIn(f, tarefas.MARCA_FAIXA)


class Ordenacao(unittest.TestCase):
    def test_vencido_vem_antes_de_prioridade_mais_alta(self):
        p0 = item(numero=1, campos={"Prioridade": "P0"})
        p2_vencida = item(numero=2, campos={"Prioridade": "P2", "Prazo": em(-1)})
        ordem = [i.numero for i in tarefas.ordenar([p0, p2_vencida])]
        self.assertEqual(ordem, [2, 1])

    def test_sem_vencido_a_prioridade_manda(self):
        p2 = item(numero=1, campos={"Prioridade": "P2"})
        p0 = item(numero=2, campos={"Prioridade": "P0"})
        self.assertEqual([i.numero for i in tarefas.ordenar([p2, p0])], [2, 1])

    def test_mesma_prioridade_o_prazo_mais_perto_ganha(self):
        longe = item(numero=1, campos={"Prioridade": "P1", "Prazo": em(10)})
        perto = item(numero=2, campos={"Prioridade": "P1", "Prazo": em(1)})
        self.assertEqual([i.numero for i in tarefas.ordenar([longe, perto])], [2, 1])

    def test_item_sem_prioridade_nao_afunda_antes_do_com_prazo_estourado(self):
        sem = item(numero=1, campos={})
        vencida = item(numero=2, campos={"Prazo": em(-5)})
        self.assertEqual([i.numero for i in tarefas.ordenar([sem, vencida])], [2, 1])


class EstadoDoItem(unittest.TestCase):
    def test_abertas_exclui_fechada_e_exclui_concluida_ainda_aberta(self):
        # As duas pontas: a issue fechada, e a que só tem o campo marcado. A segunda é
        # estado real — o `doctor` a acusa —, e ela não pode contar como trabalho aberto.
        viva = item(numero=1, campos={"Status": "Próximas"})
        fechada = item(numero=2, estado="CLOSED", campos={"Status": "Concluído"})
        marcada = item(numero=3, estado="OPEN", campos={"Status": "Concluído"})
        self.assertEqual([i.numero for i in tarefas.abertas([viva, fechada, marcada])], [1])

    def test_area_e_tipo_saem_das_labels_por_prefixo(self):
        it = item(labels=["area:creditas", "tipo:decisao", "rapido"])
        self.assertEqual(it.area_label, "creditas")
        self.assertEqual(it.tipo, "decisao")

    def test_sem_label_de_area_o_atributo_e_vazio_e_nao_estoura(self):
        it = item(labels=["rapido"])
        self.assertEqual(it.area_label, "")
        self.assertEqual(it.tipo, "")

    def test_json_exporta_as_duas_superficies_de_area(self):
        # O `doctor` compara as duas; se o JSON só trouxesse uma, a divergência ficaria
        # invisível para quem consome o contrato.
        it = item(labels=["area:pessoal", "tipo:tarefa"], campos={"Área": "Creditas"})
        d = tarefas.para_json(it)
        self.assertEqual(d["area"], "Creditas")
        self.assertEqual(d["area_label"], "pessoal")


class Filtros(unittest.TestCase):
    def setUp(self):
        self.itens = [
            item(numero=1, labels=["area:creditas", "tipo:tarefa"],
                 campos={"Área": "Creditas", "Status": "Próximas", "Prioridade": "P1"}),
            item(numero=2, labels=["area:pessoal", "tipo:ideia"],
                 campos={"Área": "Pessoal", "Status": "Inbox", "Prazo": em(1)}),
            item(numero=3, estado="CLOSED", labels=["area:creditas"],
                 campos={"Área": "Creditas", "Status": "Concluído"}),
        ]

    def _args(self, **kw):
        base = dict(todas=False, area=None, tipo=None, status=None, prioridade=None,
                    marcador=None, vencendo=None)
        base.update(kw)
        return mock.Mock(**base)

    def test_por_padrao_so_o_que_esta_aberto(self):
        self.assertEqual([i.numero for i in tarefas._filtrar(self.itens, self._args())], [1, 2])

    def test_todas_traz_a_concluida_de_volta(self):
        sel = tarefas._filtrar(self.itens, self._args(todas=True))
        self.assertEqual([i.numero for i in sel], [1, 2, 3])

    def test_filtro_de_area_aceita_o_slug_e_casa_pelo_campo(self):
        sel = tarefas._filtrar(self.itens, self._args(area="creditas"))
        self.assertEqual([i.numero for i in sel], [1])

    def test_vencendo_ignora_quem_nao_tem_prazo(self):
        # Sem prazo não é "vence em 0 dias" — seria o backlog inteiro no alerta.
        sel = tarefas._filtrar(self.itens, self._args(vencendo=3))
        self.assertEqual([i.numero for i in sel], [2])


class SchemaDoProjeto(unittest.TestCase):
    def _schema(self):
        return tarefas.Schema(
            project_id="P",
            url="u",
            campos={
                "Status": {"id": "F1", "tipo": "SINGLE_SELECT",
                           "opcoes": {s: f"o{i}" for i, s in enumerate(tarefas.STATUS)}},
                "Prazo": {"id": "F2", "tipo": "DATE"},
            },
        )

    def test_campo_ausente_manda_rodar_bootstrap(self):
        with self.assertRaises(tarefas.Erro) as ctx:
            self._schema().campo("Área")
        self.assertIn("bootstrap", str(ctx.exception))

    def test_opcao_invalida_lista_as_validas(self):
        with self.assertRaises(tarefas.Erro) as ctx:
            self._schema().opcao("Status", "Done")
        self.assertIn("Concluído", str(ctx.exception))

    def test_cache_ida_e_volta_preserva_as_opcoes(self):
        s = self._schema()
        volta = tarefas.Schema(**{**s.to_json()})
        self.assertEqual(volta.opcao("Status", "Inbox"), s.opcao("Status", "Inbox"))


class Transporte(unittest.TestCase):
    def test_erro_de_escopo_vira_instrucao_e_nao_stack_do_gh(self):
        # É o primeiro erro que qualquer máquina nova vai dar, e a mensagem crua do
        # GraphQL não diz o que fazer.
        with mock.patch.object(tarefas.shutil, "which", return_value="/usr/bin/gh"), \
             mock.patch.object(tarefas.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=1, stdout="", stderr="INSUFFICIENT_SCOPES")
            with self.assertRaises(tarefas.Erro) as ctx:
                tarefas._gh(["api", "graphql"])
        self.assertIn("project", str(ctx.exception))
        self.assertIn("settings/tokens", str(ctx.exception))

    def test_erro_do_graphql_no_corpo_200_nao_passa_por_sucesso(self):
        # GraphQL responde 200 com `errors`; `gh` sai 0. Sem esta checagem a mutação
        # falharia e o CLI diria que gravou.
        with mock.patch.object(tarefas, "_gh", return_value=json.dumps(
            {"data": None, "errors": [{"message": "Field 'x' doesn't exist"}]}
        )):
            with self.assertRaises(tarefas.Erro) as ctx:
                tarefas.graphql("query{x}")
        self.assertIn("doesn't exist", str(ctx.exception))

    def test_variaveis_vao_no_corpo_e_nao_em_flags(self):
        # Opção de single-select é array de objeto; `-f chave=valor` não a expressa.
        capturado = {}

        def falso(args, entrada=None):
            capturado["args"] = args
            capturado["entrada"] = entrada
            return json.dumps({"data": {"ok": True}})

        with mock.patch.object(tarefas, "_gh", falso):
            tarefas.graphql("mutation($o:[X!]){y}", {"o": [{"name": "P0"}]})
        self.assertEqual(capturado["args"], ["api", "graphql", "--input", "-"])
        self.assertEqual(json.loads(capturado["entrada"])["variables"]["o"], [{"name": "P0"}])


class Resumo(unittest.TestCase):
    """O board gerado no cofre — substitui o Projects, aposentado em 2026-11-22."""

    def _rodar(self, itens):
        agora = tarefas.datetime(2026, 11, 22, 16, 0, tzinfo=tarefas.TZ_CASA)
        return tarefas.montar_board(itens, agora)

    def test_colunas_por_status_e_link_para_a_issue(self):
        saida = self._rodar([
            item(numero=7, titulo="Fechar PRR", url="https://g/7", bloco={"x": 1},
                 labels=["area:creditas"], campos={"Área": "Creditas", "Prioridade": "P1",
                                                   "Status": "Em andamento"}),
        ])
        self.assertIn("## Em andamento (1)", saida)
        self.assertIn("[#7 Fechar PRR](https://g/7)", saida)
        self.assertIn("`P1`", saida)
        # coluna vazia aparece vazia, não some
        self.assertIn("## Aguardando (0)", saida)

    def test_vencida_sobe_para_atencao(self):
        saida = self._rodar([item(numero=3, titulo="x", bloco={"x": 1},
                                  campos={"Status": "Próximas", "Prazo": em(-2)})])
        self.assertIn("Atenção", saida)
        self.assertIn("venceu há", saida)

    def test_avisa_que_edicao_manual_se_perde(self):
        self.assertIn("Não edite aqui", self._rodar([]))

    def test_nao_vaza_corpo_de_issue_para_o_cofre(self):
        prazo = em(30)  # data relativa: um prazo fixo vence e muda a renderização
        saida = self._rodar([item(numero=1, titulo="t", bloco={"x": 1},
                                  campos={"Área": "Finanças", "Prazo": prazo,
                                          "Origem": "jira:X-1"})])
        self.assertIn(f"prazo {prazo}", saida)
        self.assertNotIn("jira:X-1", saida)

    def test_sem_bloco_e_declarado(self):
        self.assertIn("sem bloco de campos", self._rodar([item(numero=2, titulo="t")]))

    def test_resumo_grava_no_board_por_padrao(self):
        with mock.patch.object(tarefas, "carregar_schema"), \
             mock.patch.object(tarefas, "buscar_itens", return_value=[]), \
             mock.patch.object(tarefas, "BOARD", Path("/tmp/_board_teste.md")), \
             redirect_stdout(io.StringIO()):
            tarefas.cmd_resumo(mock.Mock(saida=None))
        self.assertTrue(Path("/tmp/_board_teste.md").read_text().startswith("---"))
        Path("/tmp/_board_teste.md").unlink()


class NormalizarTitulo(unittest.TestCase):
    def test_caixa_acento_e_pontuacao_nao_fazem_tarefa_diferente(self):
        self.assertEqual(
            tarefas.normalizar_titulo("Revisar o PRR — serviço X"),
            tarefas.normalizar_titulo("revisar o prr - servico x"),
        )

    def test_titulos_realmente_distintos_continuam_distintos(self):
        self.assertNotEqual(
            tarefas.normalizar_titulo("Casar Gemini com Notion"),
            tarefas.normalizar_titulo("Ciclo incremental de reuniões"),
        )


class Dedup(unittest.TestCase):
    """`--origem` exerce dois papéis, e tratá-los igual perde tarefa em silêncio."""

    def _args(self, **kw):
        base = dict(titulo="t", area="creditas", tipo="tarefa", prioridade=None, prazo=None,
                    esforco=None, status="Inbox", corpo=None, origem="jira:PESD-88",
                    rapido=False, espelho=False, marcador=None, formato=None,
                    documento=None, sem_doc=False,
                    contexto="ctx", esperado="esp", sugestao=None, link=None,
                    dados=None)
        base.update(kw)
        return mock.Mock(**base)

    def _rodar(self, args, itens):
        schema = tarefas.Schema(project_id="P", url="u", campos={})
        with mock.patch.object(tarefas, "carregar_schema", return_value=schema), \
             mock.patch.object(tarefas, "buscar_itens", return_value=itens), \
             mock.patch.object(tarefas, "_gh", side_effect=AssertionError("chegou no gh")):
            buf = io.StringIO()
            with redirect_stdout(buf):
                tarefas.cmd_add(args)
            return buf.getvalue()

    def test_mesma_origem_e_mesmo_titulo_nao_cria_segunda_issue(self):
        existente = item(numero=9, titulo="t", campos={"Origem": "jira:PESD-88"})
        self.assertIn("já existe", self._rodar(self._args(), [existente]))

    def test_mesma_origem_com_titulo_diferente_e_tarefa_diferente(self):
        # Medido semeando o board em 2026-09-18: quatro tarefas distintas saídas da
        # mesma fonte (`claude-md:fase-10.10`) colapsaram numa só, sem erro nenhum.
        # Uma reunião gera várias tarefas; proveniência não é identidade.
        outra = item(numero=9, titulo="outra coisa", campos={"Origem": "jira:PESD-88"})
        with self.assertRaises(AssertionError) as ctx:
            self._rodar(self._args(titulo="esta aqui"), [outra])
        self.assertIn("chegou no gh", str(ctx.exception))

    def test_espelho_deduplica_so_pela_origem_mesmo_com_titulo_reescrito(self):
        # O título do espelho vem do sistema de origem e pode ser reeditado lá; se ele
        # fizesse parte da chave, cada rename no Jira criaria uma tarefa órfã aqui.
        antigo = item(numero=9, titulo="PESD-88 — título antigo",
                      campos={"Origem": "jira:PESD-88"})
        saida = self._rodar(self._args(titulo="PESD-88 — título novo", espelho=True), [antigo])
        self.assertIn("já existe", saida)

    def test_espelho_sem_origem_e_recusado(self):
        schema = tarefas.Schema(project_id="P", url="u", campos={})
        with mock.patch.object(tarefas, "carregar_schema", return_value=schema), \
             mock.patch.object(tarefas, "_gh") as gh:
            with self.assertRaises(tarefas.Erro) as ctx:
                tarefas.cmd_add(self._args(espelho=True, origem=None))
        gh.assert_not_called()
        self.assertIn("--origem", str(ctx.exception))

    def test_origem_cujo_espelho_foi_fechado_pode_nascer_de_novo(self):
        # Item recorrente volta: o mesmo `jira:` reaberto tem de virar tarefa nova.
        fechada = item(numero=9, estado="CLOSED", campos={"Origem": "jira:PESD-88"})
        with self.assertRaises(AssertionError) as ctx:
            self._rodar(self._args(espelho=True), [fechada])
        self.assertIn("chegou no gh", str(ctx.exception))

    def test_area_invalida_para_antes_de_tocar_no_github(self):
        schema = tarefas.Schema(project_id="P", url="u", campos={})
        with mock.patch.object(tarefas, "carregar_schema", return_value=schema), \
             mock.patch.object(tarefas, "_gh") as gh:
            with self.assertRaises(tarefas.Erro):
                tarefas.cmd_add(self._args(area="inexistente"))
        gh.assert_not_called()


class RegraDeConteudo(unittest.TestCase):
    """Toda peça de conteúdo nasce com o Google Doc onde ela vai ser escrita."""

    def _args(self, **kw):
        base = dict(titulo="Post sobre X", area="conteudo", tipo="tarefa", prioridade=None,
                    prazo=None, esforco=None, status="Inbox", corpo=None, origem=None,
                    rapido=False, espelho=False, marcador=None, formato=None,
                    documento=None, sem_doc=False,
                    contexto="ctx", esperado="esp", sugestao=None, link=None,
                    dados=None)
        base.update(kw)
        return mock.Mock(**base)

    def _chamar(self, args):
        schema = tarefas.Schema(project_id="P", url="u", campos={})
        with mock.patch.object(tarefas, "carregar_schema", return_value=schema), \
             mock.patch.object(tarefas, "_gh", side_effect=AssertionError("chegou no gh")):
            return tarefas.cmd_add(args)

    def test_conteudo_sem_formato_e_recusado_antes_de_tocar_no_github(self):
        # Se a tarefa nascesse e o documento não, ninguém perceberia até a hora de
        # escrever — e aí o board diz que a peça existe e não há onde escrevê-la.
        with self.assertRaises(tarefas.Erro) as ctx:
            self._chamar(self._args())
        self.assertIn("--formato", str(ctx.exception))

    def test_ideia_de_conteudo_nao_exige_documento(self):
        # Criar esqueleto para toda ideia capturada encheria o Drive, e o documento
        # deixaria de significar "isto está sendo escrito".
        with self.assertRaises(AssertionError) as ctx:
            self._chamar(self._args(tipo="ideia"))
        self.assertIn("chegou no gh", str(ctx.exception))

    def test_documento_que_ja_existe_dispensa_o_formato(self):
        with self.assertRaises(AssertionError) as ctx:
            self._chamar(self._args(documento="https://docs.google.com/document/d/x/edit"))
        self.assertIn("chegou no gh", str(ctx.exception))

    def test_sem_doc_e_excecao_explicita_e_nao_default(self):
        with self.assertRaises(AssertionError) as ctx:
            self._chamar(self._args(sem_doc=True))
        self.assertIn("chegou no gh", str(ctx.exception))

    def test_formato_fora_de_conteudo_e_erro(self):
        # `formato:artigo` numa tarefa de finanças seria label sem significado, e o
        # doctor passaria a cobrar documento de algo que não é peça.
        with self.assertRaises(tarefas.Erro) as ctx:
            self._chamar(self._args(area="financas", formato="artigo"))
        self.assertIn("conteudo", str(ctx.exception))

    def test_precisa_doc_so_vale_para_peca_de_conteudo(self):
        self.assertTrue(item(labels=["area:conteudo", "tipo:tarefa"]).precisa_doc)
        self.assertFalse(item(labels=["area:conteudo", "tipo:ideia"]).precisa_doc)
        self.assertFalse(item(labels=["area:creditas", "tipo:tarefa"]).precisa_doc)

    def test_formato_sai_da_label_por_prefixo(self):
        self.assertEqual(item(labels=["formato:artigo"]).formato, "artigo")
        self.assertEqual(item(labels=["area:conteudo"]).formato, "")

    def test_esqueleto_carrega_as_regras_que_a_revisao_nao_pega(self):
        # Elas custaram um post inteiro, e não adianta estarem só numa skill que
        # ninguém lê às 23h no celular.
        post = tarefas.ESQUELETOS["post"].format(titulo="T", numero=7, url="u")
        self.assertIn("NÃO renderiza Markdown", post)
        self.assertIn("quebra literal", post)
        self.assertIn("3.000 caracteres", post)
        self.assertIn("#7", post)

    def test_esqueleto_de_artigo_traz_os_numeros_do_corpus(self):
        artigo = tarefas.ESQUELETOS["artigo"].format(titulo="T", numero=7, url="u")
        self.assertIn("4.200 palavras", artigo)
        self.assertIn("TESE", artigo)

    def test_todo_formato_da_taxonomia_tem_esqueleto(self):
        # Sem isto, um formato novo vira label e o `--criar` estoura com KeyError.
        self.assertEqual(set(tarefas.FORMATOS), set(tarefas.ESQUELETOS))

    def test_formato_desconhecido_nao_chega_no_google(self):
        with self.assertRaises(tarefas.Erro):
            tarefas.criar_documento("t", "newsletter", 1, "u")


class FakeRest:
    """Um `_rest` em memória: guarda cada chamada e devolve a issue com corpo."""

    def __init__(self, corpo: str = ""):
        self.corpo = corpo
        self.chamadas: list[tuple[str, str, dict | None]] = []

    def __call__(self, metodo, caminho, corpo=None):
        self.chamadas.append((metodo, caminho, corpo))
        if metodo == "GET" and caminho.startswith("issues/") and caminho.count("/") == 1:
            return {"body": self.corpo}
        if metodo == "PATCH" and corpo and "body" in corpo:
            self.corpo = corpo["body"]
        return {}


class Fechamento(unittest.TestCase):
    def test_fechar_grava_o_status_em_vez_de_confiar_no_workflow(self):
        # Medido em 2026-09-18: reescrever as opções de um single-select regenera o ID
        # de todas elas, e a API não expõe a que opção o workflow "Item closed" aponta.
        # Depender dele seria depender do que não dá para medir.
        schema = tarefas.Schema(project_id="P", url="u", campos={})
        it = item(numero=5)
        rest = FakeRest()
        with mock.patch.dict("os.environ", {"SECOND_BRAIN_TAREFAS_MODO": "projeto"}), \
             mock.patch.object(tarefas, "_rest", rest), \
             mock.patch.object(tarefas, "definir_campo") as definir:
            tarefas._fechar_item(schema, it, None)
        self.assertIn(("PATCH", "issues/5", {"state": "closed", "state_reason": "completed"}),
                      rest.chamadas)
        definir.assert_called_once_with(schema, it.item_id, "Status", "Concluído")
        # e o bloco, que é a cópia canônica, também sabe
        self.assertEqual(tarefas.ler_bloco(rest.corpo)["Status"], "Concluído")

    def test_comentario_vai_antes_do_fechamento(self):
        # Comentar depois de fechar funciona, mas o porquê aparece abaixo do evento de
        # fechamento na timeline — e é o porquê que se lê meses depois.
        schema = tarefas.Schema(project_id="P", url="u", campos={})
        rest = FakeRest()
        with mock.patch.object(tarefas, "_rest", rest), \
             mock.patch.object(tarefas, "definir_campo"):
            tarefas._fechar_item(schema, item(numero=5), "porque sim")
        caminhos = [c for m, c, _ in rest.chamadas if m != "GET"]
        self.assertEqual(caminhos[:2], ["issues/5/comments", "issues/5"])


class ModoIssues(unittest.TestCase):
    """O modo da cloud: sem GraphQL, os campos vivem no bloco do corpo da issue.

    Medido em 2026-11-01: o proxy da sessão cloud nega `api graphql` e todo caminho
    fora de `repos/<owner>/<repo>/…`, então o Projects v2 inteiro some.
    """

    def test_cloud_cai_no_modo_issues_e_o_mac_no_projeto(self):
        with mock.patch.dict("os.environ", {"CLAUDE_CODE_REMOTE": "true"}, clear=True):
            self.assertEqual(tarefas.modo(), "issues")
        # board aposentado em 2026-11-22: sem a variável, o Mac também é `issues`
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(tarefas.modo(), "issues")
        with mock.patch.dict("os.environ", {"CLAUDE_CODE_REMOTE": "true",
                                            "SECOND_BRAIN_TAREFAS_MODO": "projeto"}, clear=True):
            self.assertEqual(tarefas.modo(), "projeto")

    def test_bloco_ida_e_volta_preserva_o_corpo(self):
        corpo = "## Contexto\n\nalgo"
        c1 = tarefas.com_bloco(corpo, {"Status": "Inbox", "Prazo": "2026-11-03"})
        self.assertTrue(c1.startswith(corpo))
        self.assertEqual(tarefas.ler_bloco(c1)["Prazo"], "2026-11-03")
        # trocar não empilha um segundo bloco
        c2 = tarefas.com_bloco(c1, {"Status": "Próximas"})
        self.assertEqual(c2.count("sb:campos"), 1)
        self.assertEqual(tarefas.ler_bloco(c2), {"Status": "Próximas"})

    def test_valor_com_seta_nao_fecha_o_comentario_html(self):
        c = tarefas.com_bloco("", {"Documento": "https://x/a-->b"})
        self.assertNotIn("a-->b", c)
        self.assertEqual(tarefas.ler_bloco(c)["Documento"], "https://x/a-->b")

    def test_bloco_vence_o_board_menos_a_semente(self):
        board = {"Status": "Próximas", "Prazo": "2026-10-01", "Prioridade": "P2"}
        bloco = {"Status": "Em andamento", "Prazo": "2026-09-01", "Prioridade": None,
                 "_semeado": ["Prazo"]}
        efetivo = tarefas.mesclar(board, bloco)
        self.assertEqual(efetivo["Status"], "Em andamento")   # escrita da cloud vence
        self.assertEqual(efetivo["Prazo"], "2026-10-01")      # semente perde para o board
        self.assertNotIn("Prioridade", efetivo)               # null é limpeza explícita

    def test_item_do_rest_le_o_bloco_e_cai_para_a_label(self):
        issue = {"number": 7, "title": "t", "html_url": "u", "state": "open",
                 "labels": [{"name": "area:creditas"}, {"name": "tipo:tarefa"}],
                 "body": tarefas.com_bloco("x", {"Prazo": "2026-11-02", "Prioridade": "P1"})}
        it = tarefas._item_de_issue(issue)
        self.assertEqual((it.prazo, it.prioridade, it.area), ("2026-11-02", "P1", "Creditas"))
        fechada = tarefas._item_de_issue({**issue, "state": "closed", "body": ""})
        self.assertEqual(fechada.status, "Concluído")
        self.assertEqual(fechada.prazo, "")  # sem bloco não se inventa prazo

    def test_listagem_pagina_na_mao_e_descarta_pr(self):
        # `--paginate` segue o Link para `repositories/<id>/…`, que o proxy recusa.
        paginas = {1: [{"number": n, "state": "open", "labels": []} for n in range(100)],
                   2: [{"number": 100, "state": "open", "labels": [], "pull_request": {}}]}
        def fake(metodo, caminho, corpo=None):
            self.assertNotIn("repositories/", caminho)
            return paginas[int(caminho.rsplit("page=", 1)[1])]
        with mock.patch.dict("os.environ", {"SECOND_BRAIN_TAREFAS_MODO": "issues"}), \
             mock.patch.object(tarefas, "_rest", fake):
            itens = tarefas.buscar_itens(tarefas.carregar_schema())
        self.assertEqual(len(itens), 100)

    def test_modo_issues_nunca_chama_graphql(self):
        rest = FakeRest()
        schema = tarefas.Schema(project_id="", url="u", campos={})
        with mock.patch.dict("os.environ", {"SECOND_BRAIN_TAREFAS_MODO": "issues"}), \
             mock.patch.object(tarefas, "_rest", rest), \
             mock.patch.object(tarefas, "graphql", side_effect=AssertionError("graphql")):
            tarefas.gravar_campos(schema, item(numero=3, item_id=""), {"Prioridade": "P1"})
        self.assertEqual(tarefas.ler_bloco(rest.corpo)["Prioridade"], "P1")

    def test_valor_fora_da_taxonomia_e_recusado_sem_board(self):
        with self.assertRaises(tarefas.Erro):
            tarefas.validar_valor("Prioridade", "P9")

    def test_escrita_real_tira_o_campo_da_semente(self):
        rest = FakeRest(tarefas.com_bloco("", {"Prazo": "2026-01-01", "_semeado": ["Prazo"]}))
        with mock.patch.object(tarefas, "_rest", rest):
            bloco = tarefas.gravar_bloco(3, {"Prazo": "2026-02-02"})
        self.assertNotIn("_semeado", bloco)

    def test_espelho_vira_campos_semeaveis(self):
        texto = (
            "## Creditas\n\n"
            "- [Fechar os slides](https://github.com/aureliosaraiva/second-brain/issues/89) "
            "`P1` — Inbox · prazo 2026-10-13\n"
            "- [Revisar slides](https://github.com/aureliosaraiva/second-brain/issues/46)"
            " — Aguardando · prazo 2026-09-25\n"
            "## Conteúdo\n\n"
            "- [Post #2 · x](https://github.com/aureliosaraiva/second-brain/issues/54) — Em andamento"
            " · prazo 2026-09-29 · [rascunho](https://docs.google.com/d/1)\n"
        )
        esp = tarefas.ler_espelho(texto)
        self.assertEqual(esp[89], {"Área": "Creditas", "Prioridade": "P1", "Status": "Inbox",
                                   "Prazo": "2026-10-13"})
        self.assertNotIn("Prioridade", esp[46])
        self.assertEqual(esp[54]["Documento"], "https://docs.google.com/d/1")
        self.assertEqual(esp[54]["Área"], "Conteúdo")


class TesteCorpo(unittest.TestCase):
    """O corpo da tarefa responde as três perguntas de quem vai lê-la depois."""

    def test_secoes_saem_na_ordem_de_leitura(self):
        corpo = tarefas.montar_corpo(
            contexto="Forcano pediu no comitê.",
            esperado="Escrever o documento até 22/09.",
            sugestao="Comece pela ata da Modernização Insurance.",
            links=["https://slack.com/archives/C1/p123"],
            origem="slack:C1:123",
        )
        self.assertEqual(
            [l for l in corpo.splitlines() if l.startswith("## ")],
            ["## Contexto", "## O que se espera de você", "## Sugestão", "## Fonte"],
        )
        self.assertTrue(corpo.rstrip().endswith("_Origem: `slack:C1:123`_"))

    def test_secao_vazia_nao_vira_cabecalho_orfao(self):
        # Cabeçalho sem conteúdo embaixo é pior que ausência: parece que alguém
        # preencheu e apagou.
        corpo = tarefas.montar_corpo(contexto="só isto", origem="briefing")
        self.assertNotIn("## O que se espera", corpo)
        self.assertNotIn("## Sugestão", corpo)
        self.assertNotIn("## Fonte", corpo)

    def test_link_em_branco_nao_gera_bullet(self):
        corpo = tarefas.montar_corpo(contexto="x", links=["", "   "])
        self.assertNotIn("## Fonte", corpo)

    def test_corpo_livre_sobrevive(self):
        # `--corpo` é o caminho antigo; quebrar nele apagaria a captura rápida dele.
        corpo = tarefas.montar_corpo(livre="anotação solta", origem="cb")
        self.assertIn("anotação solta", corpo)


class TesteDados(unittest.TestCase):
    """`--dados` existe porque texto longo em `argv` foi negado três vezes."""

    def _args(self, **kw):
        base = dict(dados=None, titulo=None, contexto=None, esperado=None,
                    sugestao=None, corpo=None, link=None, origem=None)
        base.update(kw)
        return argparse.Namespace(**base)

    def _arquivo(self, conteudo):
        import tempfile
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        f.write(conteudo if isinstance(conteudo, str) else json.dumps(conteudo))
        f.close()
        return f.name

    def test_le_os_campos_do_arquivo(self):
        args = self._args(dados=self._arquivo(
            {"contexto": "ctx", "esperado": "esp", "link": "https://exemplo/1"}))
        tarefas.aplicar_dados(args)
        self.assertEqual(args.contexto, "ctx")
        self.assertEqual(args.esperado, "esp")
        self.assertEqual(args.link, ["https://exemplo/1"])

    def test_flag_explicita_vence_o_arquivo(self):
        args = self._args(dados=self._arquivo({"contexto": "do arquivo"}),
                          contexto="da linha de comando")
        tarefas.aplicar_dados(args)
        self.assertEqual(args.contexto, "da linha de comando")

    def test_chave_desconhecida_e_erro_e_nao_silencio(self):
        # Chave errada num arquivo não chega a lugar nenhum: a tarefa nasceria
        # incompleta e ninguém notaria.
        args = self._args(dados=self._arquivo({"contexo": "erro de digitação"}))
        with self.assertRaises(tarefas.Erro):
            tarefas.aplicar_dados(args)

    def test_json_quebrado_diz_o_que_esta_errado(self):
        args = self._args(dados=self._arquivo("{isto nao e json"))
        with self.assertRaises(tarefas.Erro):
            tarefas.aplicar_dados(args)

    def test_arquivo_ausente_e_erro(self):
        args = self._args(dados="/nao/existe/nada.json")
        with self.assertRaises(tarefas.Erro):
            tarefas.aplicar_dados(args)

    def test_sem_dados_nao_faz_nada(self):
        args = self._args(contexto="intacto")
        tarefas.aplicar_dados(args)
        self.assertEqual(args.contexto, "intacto")


class TesteOrientacao(unittest.TestCase):
    """A separação entre o que ele escreveu e o que o ciclo escreveu.

    Autoria não serve para isso: o CLI usa o `GITHUB_TOKEN` dele, então os dois
    chegam ao GitHub com o mesmo `author.login`. Quem assina é o ciclo, e o não
    assinado é dele — se esta regra quebrar, o agente passa a ler o próprio
    registro como se fosse direção.
    """

    def test_tudo_que_o_cli_comenta_sai_assinado(self):
        rest = FakeRest()
        with mock.patch.object(tarefas, "_rest", rest):
            tarefas.comentar(7, "texto qualquer")
        corpo = rest.chamadas[0][2]["body"]
        self.assertTrue(corpo.endswith(tarefas.MARCA_CICLO))
        self.assertIn("texto qualquer", corpo)

    def test_fechar_assina_o_comentario(self):
        # `fechar --comentario` é o caminho mais usado; se ele escapasse da
        # assinatura, todo encerramento viraria falsa orientação.
        schema = tarefas.Schema(project_id="P", url="u", campos={})
        rest = FakeRest()
        with mock.patch.object(tarefas, "_rest", rest), \
             mock.patch.object(tarefas, "definir_campo"):
            tarefas._fechar_item(schema, item(numero=5), "feito assim")
        corpos = [c["body"] for m, p, c in rest.chamadas if p.endswith("/comments")]
        self.assertTrue(corpos[0].endswith(tarefas.MARCA_CICLO))

    def test_sem_marca_e_dele(self):
        self.assertFalse(tarefas.e_do_ciclo("barbearia é corte de cabelo não restaurante"))
        self.assertTrue(tarefas.e_do_ciclo(f"registro\n\n{tarefas.MARCA_CICLO}"))

    def test_separa_orientacao_de_registro(self):
        payload = [
            {"created_at": "2026-09-21T13:00:00Z", "body": f"PR mergeado.\n\n{tarefas.MARCA_CICLO}"},
            {"created_at": "2026-09-21T16:11:00Z", "body": "barbearia é corte de cabelo"},
            {"created_at": "2026-09-21T16:12:00Z", "body": "   "},
        ]
        with mock.patch.object(tarefas, "_rest", lambda m, c, corpo=None: payload):
            dele, ciclo = tarefas.comentarios_de(11)
        self.assertEqual([c["texto"] for c in dele], ["barbearia é corte de cabelo"])
        # A marca some da leitura: ela é plumbing, não conteúdo.
        self.assertEqual([c["texto"] for c in ciclo], ["PR mergeado."])

    def test_comentario_vazio_nao_vira_orientacao(self):
        payload = [{"created_at": "2026-09-21T10:00:00Z", "body": ""}]
        with mock.patch.object(tarefas, "_rest", lambda m, c, corpo=None: payload):
            dele, ciclo = tarefas.comentarios_de(11)
        self.assertEqual((dele, ciclo), ([], []))


if __name__ == "__main__":
    unittest.main(verbosity=2)
