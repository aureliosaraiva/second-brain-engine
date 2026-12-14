#!/usr/bin/env python3
"""Suíte da camada de dados (Fase 10) — `ingest.py`, `ledger.py`, `mercadona.py` e `nubank.py`.

Sem rede, sem credencial, sem tocar no `_raw/` de verdade: cada teste roda numa
raiz temporária. Rode após qualquer mudança nesses dois scripts.

    uv run --project .claude/scripts python .claude/scripts/test_data_layer.py
"""

from __future__ import annotations

import importlib
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

FALHAS: list[str] = []


def eq(rotulo: str, obtido, esperado) -> None:
    if obtido == esperado:
        print(f"ok    {rotulo}")
    else:
        FALHAS.append(rotulo)
        print(f"FALHA {rotulo}\n        obtido:   {obtido!r}\n        esperado: {esperado!r}")


def verdade(rotulo: str, condicao) -> None:
    eq(rotulo, bool(condicao), True)


# --- ingest -------------------------------------------------------------------


def com_raiz_temporaria(tmp: Path):
    """Reaponta o ingest para uma raiz descartável.

    Sem isto a suíte escreveria no `_raw/` real e o `verify` passaria a acusar
    órfão de teste para sempre — um teste que suja o estado que ele verifica.
    """
    import ingest

    importlib.reload(ingest)
    ingest.ROOT = tmp
    ingest.RAW = tmp / "_raw"
    ingest.INBOX = ingest.RAW / "_inbox"
    ingest.MANIFEST = ingest.RAW / "manifest.ndjson"
    ingest.INBOX.mkdir(parents=True, exist_ok=True)
    return ingest


class Args:
    def __init__(self, **kwargs):
        padrao = dict(json=False, copiar=False, forcar=False, nota=None, slug=None,
                      periodo=None, data=None, pendentes=False)
        padrao.update(kwargs)
        self.__dict__.update(padrao)


def test_ingest_slug_e_id() -> None:
    with tempfile.TemporaryDirectory() as raiz:
        ingest = com_raiz_temporaria(Path(raiz).resolve())

        eq("slug tira acento e maiúscula", ingest.slugify("Cartão Santander"), "cartao-santander")
        eq("slug colapsa separador", ingest.slugify("Banco   //  Teste"), "banco-teste")

        ids = set()
        primeiro = ingest.id_de("fatura-cartao", "cartao-xyz", "2026-08", None, None, ids)
        eq("id financeiro usa período", primeiro, "fin-2026-08-cartao-xyz")
        ids.add(primeiro)
        segundo = ingest.id_de("fatura-cartao", "cartao-xyz", "2026-08", None, None, ids)
        eq("id colidindo ganha sufixo", segundo, "fin-2026-08-cartao-xyz-2")
        eq("id de reunião usa data",
           ingest.id_de("ata-reuniao", "deise", None, "2026-09-11", "resultados-ai", set()),
           "reu-2026-09-11-resultados-ai")


def test_ingest_ciclo() -> None:
    with tempfile.TemporaryDirectory() as raiz:
        tmp = Path(raiz).resolve()
        ingest = com_raiz_temporaria(tmp)

        origem = tmp / "extrato.csv"
        origem.write_text("data,valor\n2026-08-01,10\n")

        eq("add registra", ingest.cmd_add(Args(
            arquivo=str(origem), tipo="extrato-conta", fonte="Banco Teste",
            periodo="2026-08")), 0)
        alvo = tmp / "_raw/financas/banco-teste/2026-08.csv"
        verdade("destino é derivado de tipo+fonte+período", alvo.exists())
        verdade("origem foi movida, não copiada", not origem.exists())

        docs = ingest.estado()
        eq("um documento no estado", len(docs), 1)
        eq("nasce pendente de destilação",
           list(docs.values())[0]["destilado"], False)

        # Mesmo conteúdo, outro nome: é o mesmo documento reenviado.
        repetido = tmp / "reenviado.csv"
        repetido.write_text("data,valor\n2026-08-01,10\n")
        eq("sha256 repetido é recusado", ingest.cmd_add(Args(
            arquivo=str(repetido), tipo="extrato-conta", fonte="Banco Teste",
            periodo="2026-08")), 3)
        verdade("arquivo recusado não é consumido", repetido.exists())

        eq("--forcar passa por cima", ingest.cmd_add(Args(
            arquivo=str(repetido), tipo="extrato-conta", fonte="Banco Teste",
            periodo="2026-08", forcar=True)), 0)
        eq("dois documentos após --forcar", len(ingest.estado()), 2)


def test_ingest_verify() -> None:
    with tempfile.TemporaryDirectory() as raiz:
        tmp = Path(raiz).resolve()
        ingest = com_raiz_temporaria(tmp)
        origem = tmp / "ata.md"
        origem.write_text("# reunião\n")
        ingest.cmd_add(Args(arquivo=str(origem), tipo="ata-reuniao", fonte="deise",
                            data="2026-09-11", slug="resultados-ai"))

        eq("verify limpo sai 0", ingest.cmd_verify(Args()), 0)

        # `_raw/` é imutável: editar o original tem de aparecer.
        alvo = tmp / "_raw/reunioes/2026-09-11_resultados-ai/ata.md"
        alvo.write_text("# reunião editada\n")
        eq("sha divergente sai 1", ingest.cmd_verify(Args()), 1)
        alvo.write_text("# reunião\n")

        orfao = tmp / "_raw/documentos/solto.txt"
        orfao.parent.mkdir(parents=True, exist_ok=True)
        orfao.write_text("entrou sem passar pelo ingest\n")
        eq("órfão sai 1", ingest.cmd_verify(Args()), 1)
        orfao.unlink()

        # O inbox é zona de pouso — arquivo lá NÃO é órfão.
        pousando = tmp / "_raw/_inbox/chegou-agora.pdf"
        pousando.write_text("ainda não ingerido\n")
        eq("arquivo no inbox não conta como órfão", ingest.cmd_verify(Args()), 0)


def test_ingest_destilacao_append_only() -> None:
    with tempfile.TemporaryDirectory() as raiz:
        tmp = Path(raiz).resolve()
        ingest = com_raiz_temporaria(tmp)
        origem = tmp / "doc.md"
        origem.write_text("conteúdo\n")
        ingest.cmd_add(Args(arquivo=str(origem), tipo="documento", fonte="avulso"))
        ident = next(iter(ingest.estado()))

        nota = tmp / "memory/nota.md"
        nota.parent.mkdir(parents=True, exist_ok=True)
        nota.write_text("destilado\n")

        eq("marcar destilado", ingest.cmd_destilado(
            Args(id=ident, nota="memory/nota.md")), 0)
        doc = ingest.estado()[ident]
        eq("estado reflete a destilação", doc["destilado"], True)
        eq("estado guarda a nota", doc["nota"], "memory/nota.md")

        # A propriedade que sustenta o README: nada é reescrito.
        linhas = ingest.MANIFEST.read_text().strip().splitlines()
        eq("manifest é append-only (2 eventos, 1 documento)", len(linhas), 2)
        eq("id inexistente é recusado",
           ingest.cmd_destilado(Args(id="nao-existe", nota="memory/nota.md")), 2)


def test_ingest_anulacao_compensa_sem_apagar() -> None:
    """Corrigir um registro errado é gravar evento, não apagar linha.

    Medido em produção: uma reingestão criou um segundo id para o mesmo arquivo,
    e a correção da vez apagou a linha antiga do manifest — o log passou a negar
    um evento que aconteceu. A anulação tira o id do estado e deixa a história
    inteira em disco.
    """
    with tempfile.TemporaryDirectory() as raiz:
        tmp = Path(raiz).resolve()
        ingest = com_raiz_temporaria(tmp)
        origem = tmp / "doc.md"
        origem.write_text("conteúdo\n")
        ingest.cmd_add(Args(arquivo=str(origem), tipo="documento", fonte="avulso"))
        ident = next(iter(ingest.estado()))

        ingest.registrar({"evento": "ingestao", "id": ident + "-2",
                          "arquivo": ingest.estado()[ident]["arquivo"],
                          "em": ingest.agora_iso()})
        eq("o id espúrio existe no estado", len(ingest.estado()), 2)

        ingest.registrar({"evento": "anulacao", "id": ident + "-2",
                          "em": ingest.agora_iso(), "motivo": "duplicata"})
        estado = ingest.estado()
        eq("anulação tira do estado", len(estado), 1)
        verdade("o documento legítimo sobrevive", ident in estado)
        eq("manifest guarda os 3 eventos",
           len(ingest.MANIFEST.read_text().strip().splitlines()), 3)
        eq("anular id inexistente não quebra o replay",
           (ingest.registrar({"evento": "anulacao", "id": "fantasma",
                              "em": ingest.agora_iso()}),
            len(ingest.estado()))[1], 1)


def test_notion_reingestao_herda_o_id() -> None:
    """`--forcar` é o mesmo documento outra vez, não um documento novo.

    Sem herdar o id, `id_de` desvia da colisão e cria `…-2`: dois registros para
    um arquivo, e o mais antigo preso ao sha que acabou de ser substituído — o
    `verify` acusa adulteração de um original que ninguém adulterou.
    """
    import notion_reunioes

    pagina = "3d0ed3be185b80eda6c5cc57f04bd2c5"
    bruto = (f'<page url="https://app.notion.com/p/{pagina}" title="Reunião ‣">\n'
             "<content>\n## Resumo\nAlinhamento.\n\n## Transcrição\n"
             + ("fala real da reunião. " * 40) + "\n</content>\n</page>")

    with tempfile.TemporaryDirectory() as raiz:
        tmp = Path(raiz).resolve()
        ingest = com_raiz_temporaria(tmp)
        importlib.reload(notion_reunioes)
        notion_reunioes.ingest = ingest
        notion_reunioes.ROOT = ingest.ROOT
        notion_reunioes.RAW = ingest.ROOT / "_raw" / "reunioes"
        notion_reunioes.NORM = ingest.ROOT / "_normalized" / "reunioes" / "notion"
        notion_reunioes.STAGING = ingest.ROOT / "staging"
        notion_reunioes.CATALOGO = notion_reunioes.NORM / "catalogo.json"
        notion_reunioes.REUNIOES = notion_reunioes.NORM / "reunioes.ndjson"
        notion_reunioes.INDICE = ingest.ROOT / "memory" / "indice.md"
        notion_reunioes.CATALOGO.parent.mkdir(parents=True, exist_ok=True)
        notion_reunioes.CATALOGO.write_text(json.dumps([{
            "page_id": pagina, "titulo": "Reunião", "data": "2026-09-03",
            "criado_em": "2026-09-03T10:00:00.000Z", "url": "", "participantes": [],
        }]), encoding="utf-8")

        def ingerir(texto: str) -> None:
            notion_reunioes.STAGING.mkdir(parents=True, exist_ok=True)
            (notion_reunioes.STAGING / f"lote_{pagina}.md").write_text(
                texto, encoding="utf-8")
            notion_reunioes.cmd_ingerir(Args(simular=False, forcar=True))

        ingerir(bruto)
        primeiro = list(ingest.estado())
        eq("primeira ingestão cria um documento", len(primeiro), 1)

        ingerir(bruto.replace("fala real", "fala real corrigida", 1))
        estado = ingest.estado()
        eq("reingestão não cria documento novo", len(estado), 1)
        eq("o id é o mesmo", list(estado), primeiro)
        verdade("o sha acompanha o arquivo reposto",
                estado[primeiro[0]]["sha256"]
                == ingest.sha256_de(Path(ingest.ROOT) / estado[primeiro[0]]["arquivo"]))
        eq("o manifest ganhou o segundo evento",
           sum(1 for e in ingest.eventos() if e.get("evento") == "ingestao"), 2)


def test_notion_catalogo_upsert() -> None:
    """`catalogo` faz upsert, nunca reconstrói do zero.

    É o que o passo incremental do `reflect.md` (#14) depende: a chamada do dia
    só despeja no staging as poucas notas novas — se `cmd_catalogo` reconstruísse
    a lista inteira a partir disso, as entradas antigas (curadas no backfill)
    desapareceriam do catálogo a cada rodada.
    """
    import notion_reunioes

    antiga = "3d0ed3be185b80eda6c5cc57f04bd2c5"
    nova = "4a1fd3be185b80eda6c5cc57f04bd2c6"

    with tempfile.TemporaryDirectory() as raiz:
        tmp = Path(raiz).resolve()
        ingest = com_raiz_temporaria(tmp)
        importlib.reload(notion_reunioes)
        notion_reunioes.ingest = ingest
        notion_reunioes.ROOT = ingest.ROOT
        notion_reunioes.STAGING = ingest.ROOT / "staging"
        notion_reunioes.CATALOGO_NOTAS = notion_reunioes.STAGING / "catalogo-notas.json"
        notion_reunioes.CATALOGO_DB = notion_reunioes.STAGING / "catalogo-db.json"
        notion_reunioes.CATALOGO = (ingest.ROOT / "_normalized" / "reunioes" / "notion"
                                     / "catalogo.json")
        notion_reunioes.CATALOGO.parent.mkdir(parents=True, exist_ok=True)
        notion_reunioes.STAGING.mkdir(parents=True, exist_ok=True)

        # O catálogo já tem uma entrada do backfill, com curadoria.
        notion_reunioes.CATALOGO.write_text(json.dumps([{
            "page_id": antiga, "titulo": "Alinhamento Semanal",
            "criado_em": "2026-09-03T10:00:00.000Z", "data": "2026-09-03",
            "url": "", "serie": "Alinhamento Semanal", "catalogada": True,
        }]), encoding="utf-8")

        # A chamada incremental só despeja a nota nova — sem catalogo-db.json,
        # porque a curadoria humana parou em 25/08 e não há o que casar.
        notion_reunioes.CATALOGO_NOTAS.write_text(json.dumps([{
            "page_id": nova, "titulo": "Nova Reunião ‣",
            "criado_em": "2026-10-02T10:00:00.000Z", "url": "",
        }]), encoding="utf-8")

        eq("catalogo sem catalogo-db.json não falha",
           notion_reunioes.cmd_catalogo(Args()), 0)

        catalogo = json.loads(notion_reunioes.CATALOGO.read_text(encoding="utf-8"))
        ids = {item["page_id"] for item in catalogo}
        eq("entrada antiga sobrevive ao upsert", antiga in ids, True)
        eq("entrada nova entra no upsert", nova in ids, True)
        eq("catalogo não duplica nem perde entrada", len(catalogo), 2)

        por_id = {item["page_id"]: item for item in catalogo}
        eq("curadoria da entrada antiga não é tocada",
           por_id[antiga]["serie"], "Alinhamento Semanal")
        eq("entrada nova fica sem metadado curado, sem erro",
           por_id[nova]["catalogada"], False)

        # Rodar de novo com o staging vazio de notas novas não deve apagar nada.
        notion_reunioes.CATALOGO_NOTAS.write_text(json.dumps([]), encoding="utf-8")
        notion_reunioes.cmd_catalogo(Args())
        catalogo2 = json.loads(notion_reunioes.CATALOGO.read_text(encoding="utf-8"))
        eq("catalogo vazio de novidades não perde histórico", len(catalogo2), 2)


# --- ledger -------------------------------------------------------------------


def test_ledger_normalizacao() -> None:
    import ledger

    eq("normaliza acento e caixa",
       ledger.normalizar_descricao("Mercadona Valência"), "MERCADONA VALENCIA")
    eq("número de autorização vira #",
       ledger.normalizar_descricao("NETFLIX.COM 998112"), "NETFLIX COM #")
    eq("dois exports do mesmo lançamento normalizam igual",
       ledger.normalizar_descricao("MERCADONA VALENCIA 4471882"),
       ledger.normalizar_descricao("MERCADONA  VALENCIA  5590431"))
    # 3 dígitos não é sequencial de terminal — preserva, senão perde informação
    # real ("LOJA 24H" viraria "LOJA #").
    eq("número curto é preservado", ledger.normalizar_descricao("LOJA 24H"), "LOJA 24H")


def test_ledger_valor() -> None:
    import ledger

    eq("formato europeu", ledger.parse_valor("3.200,00", ","), 3200.00)
    eq("formato americano", ledger.parse_valor("3,200.00", "."), 3200.00)
    eq("negativo com símbolo", ledger.parse_valor("-42,15 €", ","), -42.15)
    eq("positivo simples", ledger.parse_valor("15.99", "."), 15.99)
    try:
        ledger.parse_valor("saldo anterior", ".")
        FALHAS.append("valor não numérico deveria levantar")
        print("FALHA valor não numérico deveria levantar")
    except ValueError:
        print("ok    valor não numérico levanta ValueError")


def test_ledger_hash() -> None:
    import ledger

    base = ("cartao-xyz", "2026-08-03", -42.15, "MERCADONA VALENCIA #")
    eq("hash é estável", ledger.hash_transacao(*base), ledger.hash_transacao(*base))
    eq("hash tem 16 hex", len(ledger.hash_transacao(*base)), 16)

    # O ponto do ordinal: duas compras reais iguais no mesmo dia coexistem.
    verdade("ordinal distingue lançamentos idênticos",
            ledger.hash_transacao(*base, 1) != ledger.hash_transacao(*base, 2))
    # E o que muda de verdade também muda o hash.
    verdade("valor diferente muda o hash",
            ledger.hash_transacao("cartao-xyz", "2026-08-03", -42.16,
                                  "MERCADONA VALENCIA #") != ledger.hash_transacao(*base))
    verdade("conta diferente muda o hash",
            ledger.hash_transacao("outra-conta", "2026-08-03", -42.15,
                                  "MERCADONA VALENCIA #") != ledger.hash_transacao(*base))


def test_ledger_mapa() -> None:
    import ledger

    eq("mapa parseia", ledger.parse_mapa("data=Fecha,descricao=Concepto,valor=Importe"),
       {"data": ["Fecha"], "descricao": ["Concepto"], "valor": ["Importe"]})
    eq("mapa aceita fallback com pipe",
       ledger.parse_mapa("data=F,descricao=Partner Name|Payment Reference,valor=V")["descricao"],
       ["Partner Name", "Payment Reference"])
    eq("valor_de usa a primeira coluna não-vazia",
       ledger.valor_de({"a": "  ", "b": " x "}, ["a", "b"]), "x")
    eq("valor_de devolve vazio quando nenhuma preenche",
       ledger.valor_de({"a": "", "b": None}, ["a", "b"]), "")

    eq("filtro sem itens é lista vazia", ledger.parse_filtro(None), [])
    eq("filtro parseia par", ledger.parse_filtro(["Account Name=Cuenta principal"]),
       [("Account Name", "Cuenta principal")])
    eq("filtro aceita repetição", len(ledger.parse_filtro(["a=1", "b=2"])), 2)
    try:
        ledger.parse_filtro(["semigual"])
        FALHAS.append("filtro sem sinal de igual deveria falhar")
        print("FALHA filtro sem sinal de igual deveria falhar")
    except SystemExit:
        print("ok    filtro sem sinal de igual é recusado")
    for ruim, motivo in [("data=Fecha,descricao=Concepto", "sem valor"),
                         ("dataFecha", "sem sinal de igual")]:
        try:
            ledger.parse_mapa(ruim)
            FALHAS.append(f"mapa {motivo} deveria falhar")
            print(f"FALHA mapa {motivo} deveria falhar")
        except SystemExit:
            print(f"ok    mapa {motivo} é recusado")


def test_ledger_schema() -> None:
    import ledger

    eq("hash é a primeira coluna de transacoes", ledger.ABAS["transacoes"][0], "hash")
    eq("valor é a coluna G (a que SUMIFS soma)",
       ledger.ABAS["transacoes"].index("valor"), 6)
    eq("conta é a coluna D", ledger.ABAS["transacoes"].index("conta"), 3)
    eq("periodo é a coluna C", ledger.ABAS["transacoes"].index("periodo"), 2)
    # A fórmula de saldo endereça G/D/C por letra. Se o schema mudar de ordem e
    # ninguém mexer na fórmula, o delta passa a somar a coluna errada — em
    # silêncio, porque continua devolvendo número.
    verdade("fórmula de saldo soma G filtrando D e C",
            "transacoes!$G:$G" in ledger.FORMULA_SALDO
            and "transacoes!$D:$D" in ledger.FORMULA_SALDO
            and "transacoes!$C:$C" in ledger.FORMULA_SALDO)


# --- mercadona -----------------------------------------------------------------


def test_mercadona_itens() -> None:
    import mercadona

    # Os quatro formatos que convivem num mesmo ticket. Cada um foi encontrado
    # quebrando: ler só os dois primeiros dava 129/141 tickets fechando.
    linhas = [
        "2 ARENA AGLOMERANTE 3,70 7,40",   # qtd + unitário + total
        "1 PIÑA UVA 1,20",                 # qtd + total
        "1 24 HUEVOS FRESCOS 5,25",        # descrição que COMEÇA com número
        "1 BANANA",                        # a peso, duas linhas
        "1,220 kg 1,50 €/kg 1,83",
        "PESCADO",                         # de seção, três linhas
        "SALMON ENTERO",
        "3,390 kg 10,95 €/kg 37,12",
        "ENTRADA  16:34       SALIDA  17:43",  # rodapé de estacionamento
    ]
    itens = mercadona.parse_itens(linhas)
    eq("cinco itens, sem o rodapé", len(itens), 5)
    eq("qtd + unitário + total", (itens[0]["quantidade"], itens[0]["preco_unit"],
                                  itens[0]["total"]), (2, 3.70, 7.40))
    eq("qtd + total infere unitário", (itens[1]["descricao"], itens[1]["preco_unit"]),
       ("PIÑA UVA", 1.20))
    eq("descrição que começa com número",
       (itens[2]["quantidade"], itens[2]["descricao"], itens[2]["total"]),
       (1, "24 HUEVOS FRESCOS", 5.25))
    eq("produto a peso", (itens[3]["descricao"], itens[3]["peso_kg"],
                          itens[3]["preco_kg"], itens[3]["total"]),
       ("BANANA", 1.22, 1.50, 1.83))
    eq("produto de seção junta as duas linhas",
       (itens[4]["descricao"], itens[4]["total"]), ("PESCADO SALMON ENTERO", 37.12))
    verdade("nenhum item sem valor sobrevive",
            all(i["total"] is not None for i in itens))
    eq("soma dos itens", round(sum(i["total"] for i in itens), 2), 52.80)


def test_mercadona_formatos() -> None:
    import mercadona

    eq("euro espanhol com milhar", mercadona.euro("3.200,00"), 3200.00)
    eq("euro simples", mercadona.euro("89,22"), 89.22)
    eq("saída em formato espanhol", mercadona.moeda(4863.89), "4.863,89")
    eq("saída sem milhar", mercadona.moeda(89.2), "89,20")

    # O assunto do e-mail é a segunda testemunha do total; se o regex deixar de
    # casar, a conferência cruzada some sem erro.
    m = mercadona.ASSUNTO.match("20260912 Mercadona 89,22 €")
    verdade("assunto casa", m is not None)
    eq("data do assunto", m.group(1), "20260912")
    eq("total do assunto", mercadona.euro(m.group(2)), 89.22)

    # Duas variantes do cabeçalho na mesma conta — exigir `Cnt.` devolvia zero
    # item, e zero item soma zero, o que passa por "ticket vazio".
    for cabecalho in ("Cnt. Descripción P. Unit Importe", "Descripción P. Unit Importe"):
        verdade(f"cabeçalho casa: {cabecalho[:12]}…",
                mercadona.CABECALHO_ITENS.search(cabecalho) is not None)

    # IVA vem com três valores por faixa numas lojas e dois em outras.
    verdade("IVA com total", mercadona.IVA.match("4% 35,60 1,42 37,02") is not None)
    verdade("IVA sem total", mercadona.IVA.match("21% 20,08 4,22") is not None)


def test_mercadona_texto_no_sheets() -> None:
    import mercadona

    # `0995` virando `995` quebra o casamento com o extrato bancário, que é a
    # razão de existir da aba.
    eq("zero à esquerda preservado", mercadona.texto("0995"), "'0995")
    eq("vazio continua vazio", mercadona.texto(None), "")
    eq("número vira texto", mercadona.texto(21), "'21")


# --- nubank -------------------------------------------------------------------


def test_nubank_nome_de_anexo() -> None:
    import nubank

    info = nubank.periodo_de_anexo("NU_8647428831_01JUN2024_30JUN2024.csv")
    eq("período do nome do anexo", info["periodo"], "2024-06")
    eq("conta do nome do anexo", info["conta"], "8647428831")
    eq("extensão do nome do anexo", info["ext"], "csv")
    # Mês em português, não em inglês — `AGO`, não `AUG`. Um mapa de meses em
    # inglês casaria JAN/MAR e falharia nos outros, o que é pior que falhar em
    # todos.
    eq("agosto em português", nubank.periodo_de_anexo(
        "NU_1_01AGO2026_31AGO2026.ofx")["periodo"], "2026-08")
    eq("mês inexistente é recusado",
       nubank.periodo_de_anexo("NU_1_01AUG2026_31AUG2026.ofx"), None)
    eq("anexo de outro remetente é recusado",
       nubank.periodo_de_anexo("extrato.csv"), None)


def test_nubank_valores_em_reais() -> None:
    import nubank

    eq("milhar com ponto", nubank.real("118.197,89"), 118197.89)
    eq("negativo", nubank.real("-32.852,60"), -32852.60)
    eq("formatação de volta", nubank.moeda(91201.28), "91.201,28")
    eq("virada de ano", nubank.mes_seguinte("2025-12"), "2026-01")
    eq("mês comum", nubank.mes_seguinte("2026-08"), "2026-09")


def test_nubank_conferencia_do_rendimento() -> None:
    import nubank

    # O rendimento entra no saldo sem virar lançamento. Sem somá-lo, todo mês
    # remunerado divergiria — foi o que aconteceu em 15 dos 27 meses reais.
    base = {"csv": {"n": 7, "soma": -676.11}, "ofx": {"n": 7, "saldo_final": -644.13},
            "pdf": {"saldo_inicial": 0.0, "saldo_final": -644.13, "rendimento": 31.98}}
    verdade("mês com rendimento fecha", nubank.conferir(dict(base))["confere"])

    sem_rendimento = {"csv": {"n": 7, "soma": -676.11},
                      "ofx": {"n": 7, "saldo_final": -644.13},
                      "pdf": {"saldo_inicial": 0.0, "saldo_final": -644.13,
                              "rendimento": 0.0}}
    verdade("divergência real é acusada",
            not nubank.conferir(sem_rendimento)["confere"])

    contagem = {"csv": {"n": 6, "soma": -644.13},
                "ofx": {"n": 7, "saldo_final": -644.13},
                "pdf": {"saldo_inicial": 0.0, "saldo_final": -644.13, "rendimento": 0.0}}
    verdade("CSV com menos linhas que o OFX é acusado",
            not nubank.conferir(contagem)["checagens"]["contagem"])

    # Faltando o PDF sobra uma conferência só, e uma não é suficiente: sem as
    # três, `confere` tem de ser falso mesmo que a única existente passe.
    magro = {"csv": {"n": 7, "soma": -676.11}, "ofx": {"n": 7, "saldo_final": None},
             "pdf": {}}
    verdade("conferência incompleta não conta como conferida",
            not nubank.conferir(magro)["confere"])


def test_nubank_encadeamento() -> None:
    import nubank

    ok = [{"periodo": "2026-06", "saldo_final": 360.46},
          {"periodo": "2026-07", "saldo_inicial": 360.46, "saldo_final": 5855.99},
          {"periodo": "2026-08", "saldo_inicial": 5855.99}]
    eq("sequência contínua não acusa nada", nubank.encadear(ok), [])

    # Mês faltando é a falha que nenhuma conferência interna enxerga: os dois
    # meses presentes fecham perfeitamente entre si.
    buraco = [{"periodo": "2026-06", "saldo_final": 360.46},
              {"periodo": "2026-08", "saldo_inicial": 5855.99}]
    verdade("lacuna de mês é acusada", "lacuna" in nubank.encadear(buraco)[0])

    degrau = [{"periodo": "2026-06", "saldo_final": 360.46},
              {"periodo": "2026-07", "saldo_inicial": 0.0}]
    verdade("degrau de saldo é acusado", len(nubank.encadear(degrau)) == 1)


def test_nubank_raw_prefere_canonico() -> None:
    import nubank

    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp)
        for nome in ("2024-10.ofx", "2024-10-7399383c.ofx", "2024-10.csv",
                     "manifest.ndjson"):
            (raw / nome).write_text("", encoding="utf-8")
        original = nubank.RAW
        nubank.RAW = raw
        try:
            indice = nubank.arquivos_em_raw()
        finally:
            nubank.RAW = original
    # Reenvio do banco gera OFX com sha diferente (muda a data de geração) e o
    # `ingest` grava os dois. Qual dos dois o parser usa não pode depender da
    # ordem alfabética.
    eq("nome canônico vence o sufixado", indice["2024-10"]["ofx"].name, "2024-10.ofx")
    eq("formato fora da lista é ignorado", sorted(indice["2024-10"]), ["csv", "ofx"])


def test_nubank_csv_para_ledger() -> None:
    import nubank

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        origem = base / "2025-02.csv"
        origem.write_text(
            "Data,Valor,Identificador,Descrição\n"
            "03/02/2025,-100.00,abc,Compra\n", encoding="utf-8")
        original = nubank.NORMALIZADO
        nubank.NORMALIZADO = base / "saida" / "extratos.ndjson"
        try:
            extrato = {"periodo": "2025-02", "fim": "2025-02-28", "rendimento": 31.98,
                       "arquivos": {"csv": str(origem)}}
            raiz = nubank.ROOT
            nubank.ROOT = Path("/")
            try:
                destino = nubank.csv_para_ledger(extrato)
            finally:
                nubank.ROOT = raiz
            linhas = destino.read_text(encoding="utf-8").strip().splitlines()
        finally:
            nubank.NORMALIZADO = original

    eq("linha de rendimento acrescentada", len(linhas), 3)
    verdade("rendimento no último dia do período", linhas[-1].startswith("28/02/2025,31.98"))
    verdade("descrição do rendimento", nubank.RENDIMENTO in linhas[-1])


def test_nubank_meses_pendentes() -> None:
    import nubank
    from datetime import date

    original = nubank.carregar
    nubank.carregar = lambda: {"2026-07": {}, "2026-08": {}}
    try:
        # O mês em curso nunca é pendência: ele ainda não fechou.
        eq("mês corrente não é cobrado",
           nubank.meses_pendentes(date(2026, 9, 14)), [])
        # E o mês recém-fechado só passa a ser cobrado depois do dia de corte —
        # senão todo dia 1º o sistema anuncia uma pendência que ainda não existe.
        eq("antes do corte o mês anterior não é cobrado",
           nubank.meses_pendentes(date(2026, 9, 2)), [])
        eq("depois do corte o mês anterior é cobrado",
           nubank.meses_pendentes(date(2026, 10, 6)), ["2026-09"])
        eq("acumula meses atrasados",
           nubank.meses_pendentes(date(2026, 12, 20)),
           ["2026-09", "2026-10", "2026-11"])

        nubank.carregar = lambda: {}
        # Cofre vazio não é atraso de dois anos: é coleta que nunca rodou.
        eq("sem nada normalizado não inventa pendência",
           nubank.meses_pendentes(date(2026, 10, 6)), [])
    finally:
        nubank.carregar = original


def test_ledger_hash_como_texto() -> None:
    import ledger

    # Regressão medida em 2026-09-14: `0085103674676451` é hexadecimal composto
    # só de dígitos decimais, e o Sheets o leu como número — voltou
    # `85103674676451`, sem os zeros. O dedup não reconheceu a linha e o
    # lançamento entrou duas vezes. Acontece em ~1 de cada 3.500 hashes, o que
    # com 4.208 linhas dá exatamente uma ocorrência.
    eq("hash com zero à esquerda vai como texto",
       ledger.hash_como_texto("0085103674676451"), "'0085103674676451")
    eq("hash comum também vai como texto",
       ledger.hash_como_texto("a1b2c3d4e5f60718"), "'a1b2c3d4e5f60718")
    verdade("o hash real da regressão tem zero à esquerda",
            ledger.hash_transacao("nubank-cartao", "2024-09-26", -50.62,
                                  "GENERAL TERMINAL", 1).startswith("00"))


def test_nubank_cartao_ofx() -> None:
    import nubank

    ofx = """<OFX><CREDITCARDMSGSRSV1><CCSTMTRS><CURDEF>BRL</CURDEF>
<CCACCTFROM><ACCTID>abc-123</ACCTID></CCACCTFROM><BANKTRANLIST>
<DTSTART>20260806000000[-3:BRT]</DTSTART><DTEND>20260906000000[-3:BRT]</DTEND>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260905000000[-3:BRT]</DTPOSTED>
<TRNAMT>-105.00</TRNAMT><FITID>f1</FITID><MEMO>Jade Foster</MEMO></STMTTRN>
<STMTTRN><TRNTYPE>CREDIT</TRNTYPE><DTPOSTED>20260810000000[-3:BRT]</DTPOSTED>
<TRNAMT>50.00</TRNAMT><FITID>f2</FITID><MEMO>Pagamento recebido</MEMO></STMTTRN>
<STMTTRN><TRNTYPE>CREDIT</TRNTYPE><DTPOSTED>20260811000000[-3:BRT]</DTPOSTED>
<TRNAMT>5.00</TRNAMT><FITID>f3</FITID><MEMO>Estorno de Uber</MEMO></STMTTRN>
</BANKTRANLIST><LEDGERBAL><BALAMT>-100.00</BALAMT>
<DTASOF>20260906000000[-3:BRT]</DTASOF></LEDGERBAL></CCSTMTRS>
</CREDITCARDMSGSRSV1></OFX>"""

    with tempfile.TemporaryDirectory() as tmp:
        caminho = Path(tmp) / "Nubank_2026-09-13.ofx"
        caminho.write_text(ofx, encoding="latin-1")
        fatura = nubank.parse_ofx_cartao(caminho)

    eq("ciclo não é o mês", (fatura["inicio"], fatura["fim"]),
       ("2026-08-06", "2026-09-06"))
    eq("débitos", fatura["debitos"], -105.00)
    # Separar pagamento de estorno é o que decide se o crédito entra no total da
    # fatura — e é a diferença entre "recebi dinheiro de volta" e "paguei a
    # fatura passada", que não são a mesma coisa.
    eq("pagamento separado do estorno",
       (fatura["pagamentos"], fatura["estornos"]), (50.00, 5.00))
    eq("LEDGERBAL lido", fatura["ledgerbal"], -100.00)
    verdade("fecha sem contar o pagamento",
            nubank.conferir_fatura(dict(fatura))["base"] == "sem-pagamento")

    # O nome do anexo carrega o vencimento, não o fim do ciclo.
    achado = nubank.CARTAO_ANEXO.match("Nubank_2026-09-13.ofx")
    eq("vencimento do nome do anexo", "-".join(achado.groups()), "2026-09-13")
    eq("anexo da conta não casa com o do cartão",
       nubank.CARTAO_ANEXO.match("NU_1_01AGO2026_31AGO2026.ofx"), None)


def test_nubank_cartao_buracos() -> None:
    import nubank

    continuo = [{"vencimento": "2026-08-13", "fim": "2026-08-06"},
                {"vencimento": "2026-09-13", "inicio": "2026-08-06", "fim": "2026-09-06"}]
    eq("ciclos encostados não acusam nada", nubank.encadear_faturas(continuo), [])

    # Cada fatura fecha sozinha contra o próprio LEDGERBAL, então fatura faltando
    # é invisível dentro de um ciclo. O que a denuncia é o intervalo descoberto.
    buraco = [{"vencimento": "2026-04-13", "fim": "2026-04-06"},
              {"vencimento": "2026-08-13", "inicio": "2026-07-06", "fim": "2026-08-06"}]
    problemas = nubank.encadear_faturas(buraco)
    eq("um buraco acusado", len(problemas), 1)
    for esperado in ("2026-05-13", "2026-06-13", "2026-07-13"):
        verdade(f"buraco nomeia a fatura de {esperado}", esperado in problemas[0])


# --- notion_reunioes ----------------------------------------------------------


def _pagina(conteudo: str, titulo: str = "Aurelio / Deise",
            page_id: str = "3d8ed3be185b81fc8a92e2187ce33eb5") -> str:
    """Monta o envelope que o `notion-fetch` devolve, em volta do conteúdo."""
    return (
        f'Here is the result of "fetch" for the Page with URL '
        f"https://app.notion.com/p/{page_id} as of 2026-09-11T14:21:09.561Z:\n"
        f'<page url="https://app.notion.com/p/{page_id}">\n'
        "<ancestor-path>\n"
        f'<parent-page url="https://app.notion.com/p/3d8ed3be185b81edb018c6fff371584d"'
        f' title="{titulo} ‣"/>\n'
        "</ancestor-path>\n"
        "<properties>\n"
        + json_dumps_titulo(titulo)
        + "\n</properties>\n<content>\n"
        + conteudo
        + "\n</content>\n</page>"
    )


def json_dumps_titulo(titulo: str) -> str:
    import json

    return json.dumps({"title": titulo}, ensure_ascii=False)


def test_notion_id_da_pagina() -> None:
    """O bug que este teste tranca: limpar os não-hex da URL antes de procurar o
    id cola o `a`/`c`/`e` de `app.notion.com` na frente dele. O resultado ainda
    tem 32 caracteres, então passa por id válido e aponta para lugar nenhum."""
    import notion_reunioes as nr

    alvo = "3d8ed3be185b81fc8a92e2187ce33eb5"
    eq("id sai da URL curta", nr.hex32(f"https://app.notion.com/p/{alvo}"), alvo)
    eq("id sai da URL com hífen e query",
       nr.hex32("https://www.notion.so/creditas/3d8ed3be-185b-81fc-8a92-e2187ce33eb5?pvs=4"),
       alvo)
    eq("id cru passa direto", nr.hex32(alvo), alvo)
    eq("URL sem id devolve vazio", nr.hex32("notion-calendar://sem-id-aqui"), "")


def test_notion_separa_resumo_e_transcricao() -> None:
    import notion_reunioes as nr

    partes = nr.separar(_pagina(
        "<empty-block/>\n"
        "\t### Tarefas\n"
        "\t- [ ] Estruturar material [^https://app.notion.com/p/abc#def]\n"
        "\t### Progresso\n"
        "\t- **Adoção**: 90% do código [^https://app.notion.com/p/abc#ghi]\n"
        "\t\t- sub item\n"
        "<empty-block/>\n"
        "\t<empty-block/>\n"
        "<empty-block/>\n"
        "\tAh, obrigado pelo tempo, hein?\n"
        "\tÉ, o off-site só acumula trabalho."))

    eq("título vem das properties", partes["titulo"], "Aurelio / Deise")
    verdade("resumo capturado", partes["resumo"].startswith("### Tarefas"))
    verdade("âncora de bloco some do resumo", "[^" not in partes["resumo"])
    verdade("sub-bullet mantém indentação", "\t- sub item" in partes["resumo"])
    verdade("transcrição capturada", partes["transcricao"].startswith("Ah, obrigado"))
    verdade("transcrição não engole o resumo", "### Tarefas" not in partes["transcricao"])
    eq("palavras contadas", nr.palavras("uma duas três"), 3)


def test_notion_reuniao_curta_demais() -> None:
    """Reunião curta não gera resumo: o notetaker devolve um recado. Contá-lo
    como resumo faria `tem_resumo` mentir em toda reunião de dois minutos — e
    contá-lo como transcrição encheria o cofre de texto de robô."""
    import notion_reunioes as nr

    partes = nr.separar(_pagina(
        "<empty-block/>\n"
        "\tOlá! 👋\n"
        "\tA transcrição desta reunião ainda está muito curta para gerar um resumo.\n"
        "<empty-block/>\n"
        "\t<empty-block/>\n"
        "<empty-block/>"))

    eq("sem resumo", partes["resumo"], None)
    eq("sem transcrição", partes["transcricao"], None)
    verdade("o recado é reconhecido", partes["aviso"] is not None)


def test_notion_so_transcricao() -> None:
    """Existe reunião gravada sem resumo nenhum. Se a regra fosse 'o primeiro
    segmento é o resumo', a transcrição inteira viraria resumo em silêncio."""
    import notion_reunioes as nr

    partes = nr.separar(_pagina(
        "<empty-block/>\n"
        "\tEntão, sobre o rollout de ontem, a gente decidiu segurar.\n"
        "<empty-block/>"))

    eq("nada de resumo", partes["resumo"], None)
    verdade("tudo é transcrição", partes["transcricao"].startswith("Então, sobre"))


def test_notion_data_no_fuso_de_casa() -> None:
    """A data da reunião é a do fuso em que ele estava, não a UTC. Uma reunião
    das 01:30 de Madrid é do dia anterior em UTC, e o arquivo cairia na pasta
    do dia errado."""
    import notion_reunioes as nr

    eq("23:30 UTC já é o dia seguinte em Madrid",
       nr.data_de("2026-09-11T23:30:00.000Z"), "2026-09-12")
    eq("meio-dia UTC continua no mesmo dia",
       nr.data_de("2026-09-11T12:00:00.000Z"), "2026-09-11")
    casa, trabalho = nr.fuso_duplo("2026-09-11T13:59:59Z")
    eq("hora de Madrid", casa, "2026-09-11 15:59")
    eq("hora de Brasília", trabalho, "2026-09-11 10:59")
    eq("sem data não inventa fuso", nr.fuso_duplo(None), (None, None))


def test_notion_casamento_com_o_wrapper() -> None:
    """O wrapper carrega um ` ‣` que a nota não tem. Comparar título cru deixa
    100% dos metadados curados de fora — e o resultado não é erro, é uma base
    inteira sem série nem tema."""
    import notion_reunioes as nr

    eq("o ‣ não separa os dois",
       nr.normalizar_titulo("Comitê Engineering Leadership ‣"),
       nr.normalizar_titulo("Comitê Engineering Leadership"))
    verdade("títulos diferentes continuam diferentes",
            nr.normalizar_titulo("Aurelio / Eduardo")
            != nr.normalizar_titulo("Aurelio / Renato"))


def test_notion_frontmatter_nao_quebra() -> None:
    """Título de reunião tem `:` com frequência ('MR-Programs: KTLO'). Sem aspas
    o YAML vira um mapa aninhado e o frontmatter inteiro deixa de parsear."""
    import notion_reunioes as nr

    verdade("dois-pontos força aspas",
            nr.yaml_escalar("MR-Programs: KTLO").startswith('"'))
    verdade("colchete força aspas",
            nr.yaml_escalar("[Orchestration] Daily").startswith('"'))
    eq("texto simples fica cru", nr.yaml_escalar("Avulsa"), "Avulsa")
    eq("nulo é nulo", nr.yaml_escalar(None), "null")
    eq("lista vazia", nr.yaml_lista([]), "[]")
    eq("lista com vírgula interna",
       nr.yaml_lista(["IA & Agentes", "Data & CRM"]), "[IA & Agentes, Data & CRM]")


def test_notion_nomes_nao_colidem() -> None:
    """Dois registros do mesmo ritual no mesmo dia ('… - pt.2') dariam o mesmo
    nome de arquivo. A segunda gravação apagaria a primeira sem erro."""
    import notion_reunioes as nr

    um = nr.nome_arquivo({"data": "2026-09-11", "titulo": "Guidance de observabilidade",
                          "page_id": "3d8ed3be185b819b8836e0676a2271ff"})
    dois = nr.nome_arquivo({"data": "2026-09-11", "titulo": "Guidance de observabilidade",
                            "page_id": "3d8ed3be185b8111a090e0df5b976d8d"})
    verdade("mesmo título e dia geram nomes distintos", um != dois)
    verdade("a data abre o nome", um.startswith("2026-09-11_"))


def _pagina_nova(conteudo_secoes: str, cauda: str = "") -> str:
    """Retorno no formato de 29/10/2026 em diante: database "Minhas reuniões",
    seções nomeadas e o schema do database depois de `</page>` (#149)."""
    pid = "409ed3be185b817982c8d9aee81a3c32"
    return (
        f'Here is the result of "fetch" for the Page with URL '
        f"https://app.notion.com/p/{pid} as of 2026-10-30T15:05:43.607Z:\n"
        f'<page url="https://app.notion.com/p/{pid}" icon="icons/calendar_gray">\n'
        "<ancestor-path>\n"
        '<parent-data-source url="collection://408ed3be-185b-81b6-8363-000b17cb8841" name="Minhas reuniões"/>\n'
        "</ancestor-path>\n<properties>\n"
        '{"Attendees":[],"Nome da reunião":"Renato / Aurelio - café <b><date start=\\"2026-10-30\\" start-time=\\"15:30\\" time-zone=\\"Europe/Madrid\\" /></b>"}\n'
        "</properties>\n<content>\n"
        '<meeting-notes attendees="" view-url="x">\nRenato / Aurelio - café\n\n'
        + conteudo_secoes
        + "\n</meeting-notes>\n</content>\n</page>"
        + cauda
    )


SCHEMA = ('\n\n<parent-data-source-schema url="collection://408ed3be">\n'
          "<sqlite-table>\nCREATE TABLE x (url TEXT);\n</sqlite-table>\n"
          "</parent-data-source-schema>")


def test_notion_formato_novo_com_schema() -> None:
    """#149: o schema depois de `</page>` não pode tornar a nota "truncada", e as
    seções nomeadas têm de separar resumo de transcrição — sem isso a nota
    inteira virava resumo e a transcrição sumia sem erro."""
    import notion_reunioes as nr

    secoes = ("<meeting-notes-section-summary>\n### Tarefas\n\n- [ ] Testar o speaker "
              "[^https://app.notion.com/p/x#y]\n</meeting-notes-section-summary>\n"
              "<meeting-notes-section-notes>\n<p />\n</meeting-notes-section-notes>\n"
              "<meeting-notes-section-transcript>\nE aí, beleza?\n\nTudo certo.\n"
              "</meeting-notes-section-transcript>")
    bruto = _pagina_nova(secoes, SCHEMA)
    eq("schema depois de </page> é documento inteiro", nr.documento_inteiro(bruto), True)
    eq("schema cortado no meio continua truncado",
       nr.documento_inteiro(bruto[:-30]), False)
    eq("outra cauda depois de </page> continua truncada",
       nr.documento_inteiro(_pagina_nova(secoes, "\n<lixo>")), False)
    eq("sem cauda segue valendo", nr.documento_inteiro(_pagina_nova(secoes)), True)
    partes = nr.separar(bruto)
    eq("título sai do 'Nome da reunião', sem a tag de data",
       partes["titulo"], "Renato / Aurelio - café")
    eq("resumo é a seção summary, sem nota de rodapé",
       partes["resumo"], "### Tarefas\n\n- [ ] Testar o speaker")
    eq("transcrição é a seção transcript", partes["transcricao"], "E aí, beleza?\n\nTudo certo.")
    eq("notas vazias não entram no resumo", "Notas" in (partes["resumo"] or ""), False)
    eq("schema não vaza para o parse", "sqlite" in (partes["transcricao"] or ""), False)
    eq("formato reconhecido", partes["formato_desconhecido"], False)
    vazia = nr.separar(_pagina_nova(
        "<meeting-notes-section-summary>\n</meeting-notes-section-summary>", SCHEMA))
    eq("seções vazias = vazia na origem", vazia["vazia_na_origem"], True)


def main() -> int:
    for teste in (test_ingest_slug_e_id, test_ingest_ciclo, test_ingest_verify,
                  test_ingest_destilacao_append_only, test_ledger_normalizacao,
                  test_ledger_valor, test_ledger_hash, test_ledger_mapa,
                  test_ledger_schema, test_mercadona_itens, test_mercadona_formatos,
                  test_mercadona_texto_no_sheets, test_nubank_nome_de_anexo,
                  test_nubank_valores_em_reais, test_nubank_conferencia_do_rendimento,
                  test_nubank_encadeamento, test_nubank_raw_prefere_canonico,
                  test_nubank_csv_para_ledger, test_nubank_meses_pendentes,
                  test_ledger_hash_como_texto, test_nubank_cartao_ofx,
                  test_nubank_cartao_buracos, test_notion_id_da_pagina,
                  test_notion_separa_resumo_e_transcricao,
                  test_notion_reuniao_curta_demais, test_notion_so_transcricao,
                  test_notion_data_no_fuso_de_casa,
                  test_notion_casamento_com_o_wrapper,
                  test_notion_frontmatter_nao_quebra,
                  test_notion_nomes_nao_colidem,
                  test_ingest_anulacao_compensa_sem_apagar,
                  test_notion_reingestao_herda_o_id,
                  test_notion_catalogo_upsert,
                  test_notion_formato_novo_com_schema):
        print(f"\n--- {teste.__name__}")
        teste()

    print()
    if FALHAS:
        print(f"{len(FALHAS)} FALHA(S): {', '.join(FALHAS)}")
        return 1
    print("tudo passou")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
