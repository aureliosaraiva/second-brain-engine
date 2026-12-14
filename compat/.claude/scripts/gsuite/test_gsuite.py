#!/usr/bin/env python3
"""Testes do CLI da conta Google pessoal — sem rede e sem credencial.

Rode com:
    uv run --project .claude/scripts python .claude/scripts/gsuite/test_gsuite.py

Cobre o que dá para verificar sem OAuth: parsing de argumentos, extração de
corpo MIME, fuso duplo, conversão de valores, e — com um mock fluente da API —
os parâmetros que efetivamente chegam ao Google. Esse último grupo é o que pega
erro de chave trocada, que de outro modo só apareceria com credencial na mão.

O `test_nenhum_envio` é a defesa automatizada da regra "rascunho sim, envio
não". Se alguém adicionar um caminho de envio, ele quebra aqui.
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

FALHAS: list[str] = []


def check(nome: str, condicao, detalhe="") -> None:
    ok = bool(condicao)
    print(f"{'ok   ' if ok else 'FALHA'} {nome}")
    if not ok:
        print(f"       {detalhe}")
        FALHAS.append(nome)


def eq(nome: str, real, esperado) -> None:
    check(nome, real == esperado, f"esperado {esperado!r}, obtido {real!r}")


# --- Mock fluente da API do Google ------------------------------------------

CHAMADAS: list[tuple[str, dict]] = []
RESPOSTA: dict = {}


class No:
    """Grava (caminho, kwargs) de cada chamada e devolve o próximo nível."""

    def __init__(self, trilha: str = ""):
        self.trilha = trilha

    def __getattr__(self, nome):
        def call(**kwargs):
            caminho = f"{self.trilha}.{nome}".lstrip(".")
            if kwargs:
                CHAMADAS.append((caminho, kwargs))
            return No(caminho)

        return call

    def execute(self):
        return RESPOSTA


def kwargs_de(sufixo: str) -> dict:
    encontrados = [kw for caminho, kw in CHAMADAS if caminho.endswith(sufixo)]
    if not encontrados:
        raise AssertionError(f"nenhuma chamada terminando em {sufixo}: {CHAMADAS}")
    return encontrados[0]


def CHAMADAS_sem_get() -> list:
    """Chamadas de escrita — `info()` sempre lê, e ler não é agir."""
    return [c for c, _ in CHAMADAS if not c.endswith("spreadsheets.get")]


def b64(texto: str) -> str:
    return base64.urlsafe_b64encode(texto.encode()).decode()


# --- Testes ------------------------------------------------------------------


def test_parser() -> None:
    import cli

    parser = cli.build_parser()
    casos = [
        "auth login", "auth status", "auth logout", "auth ajuda",
        "gmail search is:unread", "gmail read ID", "gmail thread ID", "gmail labels",
        "gmail label ID --add INBOX --remove UNREAD", "gmail drafts",
        "gmail draft --to a@b.c --subject S --body B",
        "calendar list", "calendar events --days 2", "calendar agenda --days 1",
        "calendar create --summary S --start 2026-09-15T10:00 --end 2026-09-15T11:00",
        "calendar delete EVID",
        "drive search nota", "drive recent", "drive info ID", "drive read ID",
        "drive download ID /tmp/x", "drive upload /tmp/x",
        "docs read ID", "docs create --title T", "docs append ID --text oi",
        "sheets info ID", "sheets read ID --range A1:B2",
        "sheets write ID --range A1 --values [[1,2]]",
        "sheets append ID --range A1 --values 1,2;3,4",
        "sheets clear ID --range A1:B2", "sheets create --title T --aba Gastos",
        "sheets add-sheet ID --aba contas --aba categorias",
        "gmail attachments ID", "gmail download ID /tmp/x --nome a.pdf",
        "gmail search q --limit 0",
    ]
    ruins = []
    for caso in casos:
        try:
            parser.parse_args(caso.split())
        except SystemExit:
            ruins.append(caso)
    eq(f"parser aceita os {len(casos)} subcomandos", ruins, [])


def test_gmail_mime() -> None:
    import gmail

    multipart = {
        "mimeType": "multipart/alternative",
        "parts": [
            {"mimeType": "text/html", "body": {"data": b64("<p>versão <b>HTML</b></p>")}},
            {"mimeType": "text/plain", "body": {"data": b64("versão texto")}},
        ],
    }
    eq("prefere text/plain sobre html", gmail._body_text(multipart), "versão texto")
    eq(
        "html vira texto limpo",
        gmail._body_text({"mimeType": "text/html",
                          "body": {"data": b64("<p>Olá<br>mundo</p><script>x</script>")}}),
        "Olá\nmundo",
    )
    aninhado = {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "multipart/alternative", "parts": [
            {"mimeType": "text/plain", "body": {"data": b64("fundo do poço")}}]}]}
    eq("desce em multipart aninhado", gmail._body_text(aninhado), "fundo do poço")
    eq(
        "acentuação preservada",
        gmail._body_text({"mimeType": "text/plain",
                          "body": {"data": b64("decisão, orçamento, ação")}}),
        "decisão, orçamento, ação",
    )
    eq(
        "header é case-insensitive",
        gmail._header({"headers": [{"name": "message-id", "value": "<x@y>"}]}, "Message-ID"),
        "<x@y>",
    )


def test_fuso_duplo() -> None:
    import common

    # O delta Madrid<->BRT oscila entre 4h e 5h ao longo do ano (D9). Os dois
    # casos abaixo travam isso: um de cada lado do horário de verão.
    eq("verão: delta 5h", common.dual_time("2026-07-15T15:30:00+02:00"),
       "15:30 Madrid / 10:30 BRT")
    eq("inverno: delta 4h", common.dual_time("2026-01-15T15:30:00+01:00"),
       "15:30 Madrid / 11:30 BRT")
    eq("aceita sufixo Z", common.dual_time("2026-07-15T13:30:00Z"), "15:30 Madrid / 10:30 BRT")
    eq("data pura no fuso de casa", common.rfc3339("2026-09-15")[:16], "2026-09-15T00:00")
    eq("fim de dia", common.rfc3339("2026-09-15", end_of_day=True)[11:19], "23:59:59")
    eq("valor ausente", common.dual_time(None), "—")
    # Regressão: o header Date do Gmail é RFC 2822, não ISO. Sem este caso,
    # toda mensagem aparecia sem data e a triagem por recência morria.
    eq("RFC 2822 do header Date", common.dual_time("Sat, 13 Sep 2026 10:23:45 +0200"),
       "10:23 Madrid / 05:23 BRT")
    eq("RFC 2822 com nome de fuso", common.dual_time("Mon, 14 Sep 2026 08:00:00 GMT"),
       "10:00 Madrid / 05:00 BRT")


def test_conversoes() -> None:
    import gdocs
    import gsheets

    eq("sheets: JSON 2D", gsheets.parse_values("[[1,2],[3,4]]"), [[1, 2], [3, 4]])
    eq("sheets: JSON 1D vira linha única", gsheets.parse_values("[1,2]"), [[1, 2]])
    eq("sheets: CSV com ; e ,", gsheets.parse_values("a,b;c,d"), [["a", "b"], ["c", "d"]])

    doc = [
        {"paragraph": {"elements": [{"textRun": {"content": "Título\n"}}]}},
        {"table": {"tableRows": [{"tableCells": [
            {"content": [{"paragraph": {"elements": [{"textRun": {"content": "a"}}]}}]},
            {"content": [{"paragraph": {"elements": [{"textRun": {"content": "b"}}]}}]}]}]}},
    ]
    eq("docs: parágrafo + tabela", gdocs._walk(doc), "Título\na | b\n")
    # O Docs codifica quebra de página como \x0b e de seção como \x0c, dentro
    # do próprio textRun. Sair cru sujaria LLM, índice e arquivo do cofre.
    eq("docs: quebra de página vira newline",
       gdocs._limpar("Capítulo 1\x0bCapítulo 2\x0cFim"), "Capítulo 1\nCapítulo 2\nFim")
    eq("docs: colapsa excesso de linhas em branco",
       gdocs._limpar("a\n\n\n\n\nb"), "a\n\nb")
    eq("docs: remove objeto embutido", gdocs._limpar("antes￼depois"), "antesdepois")


def test_gmail_anexo() -> None:
    global RESPOSTA
    import gmail

    # Anexo pode estar aninhado em multipart — varrer só o primeiro nível
    # devolve "sem anexo" para uma mensagem que tem um.
    RESPOSTA = {
        "payload": {
            "headers": [{"name": "Subject", "value": "20260912 Mercadona 89,22 €"}],
            "parts": [
                {"mimeType": "text/plain", "body": {"size": 10}},
                {"mimeType": "multipart/mixed", "parts": [
                    {"mimeType": "application/pdf", "filename": "ticket.pdf",
                     "body": {"attachmentId": "ANEXO1", "size": 160005}},
                ]},
            ],
        }
    }
    CHAMADAS.clear()
    resultado = gmail.attachments("m1")
    eq("acha anexo aninhado", [a["nome"] for a in resultado["anexos"]], ["ticket.pdf"])
    eq("traz o attachmentId", resultado["anexos"][0]["attachment_id"], "ANEXO1")


def test_gmail_draft() -> None:
    global RESPOSTA
    import gmail

    RESPOSTA = {"id": "m1", "threadId": "t9", "payload": {"headers": [
        {"name": "Message-ID", "value": "<orig@mail>"},
        {"name": "References", "value": "<a@x> <b@y>"}]}}
    CHAMADAS.clear()
    gmail.draft("dest@x.com", "Assunto", "corpo", reply_to_message="m1")
    corpo = kwargs_de("drafts.create")["body"]["message"]
    eq("rascunho herda o threadId", corpo.get("threadId"), "t9")
    mime = base64.urlsafe_b64decode(corpo["raw"]).decode()
    check("In-Reply-To presente", "In-Reply-To: <orig@mail>" in mime, mime[:300])
    check("References encadeia", "References: <a@x> <b@y> <orig@mail>" in mime, mime[:300])
    check("destinatário e assunto", "To: dest@x.com" in mime and "Subject: Assunto" in mime)

    CHAMADAS.clear()
    gmail.draft("d@x.com", "S", "b")
    corpo = kwargs_de("drafts.create")["body"]["message"]
    check("sem reply-to não manda threadId", "threadId" not in corpo, corpo)


def test_nenhum_envio() -> None:
    """A regra do projeto é "rascunho sim, envio não". Este teste a defende.

    O escopo OAuth `gmail.modify` permitiria enviar — o Google não oferece um
    escopo que separe criar rascunho de mandar. A garantia é o código.
    """
    fonte = (AQUI / "gmail.py").read_text()
    check("gmail.py não chama messages().send", ".send(" not in fonte,
          "achei '.send(' em gmail.py")
    cli_src = (AQUI / "cli.py").read_text()
    check("CLI não expõe subcomando de envio",
          '"send"' not in cli_src and "'send'" not in cli_src)


def test_calendar() -> None:
    global RESPOSTA
    import gcalendar

    RESPOSTA = {"items": []}
    CHAMADAS.clear()
    gcalendar.events(days=2, calendar_id="primary", limit=10)
    ev = kwargs_de("events.list")
    check("expande recorrência (singleEvents)", ev.get("singleEvents") is True, ev)
    eq("ordena por início", ev.get("orderBy"), "startTime")
    check("janela tem timeMin e timeMax", "timeMin" in ev and "timeMax" in ev, ev)

    CHAMADAS.clear()
    gcalendar.create("Dentista", "2026-09-15 10:00", "2026-09-15 11:00",
                     attendees=["x@y.com"])
    ins = kwargs_de("events.insert")["body"]
    check("start no fuso de Madrid", ins["start"]["dateTime"].endswith("+02:00"), ins["start"])
    eq("participante vira dict", ins.get("attendees"), [{"email": "x@y.com"}])

    # Regressão: evento de dia inteiro não tem hora. Converter de fuso produzia
    # "2026-09-14 00:00 Madrid / 19:00 BRT" — data de um fuso, hora do outro.
    inteiro = gcalendar._summarize(
        {"id": "e1", "summary": "Feriado",
         "start": {"date": "2026-09-14"}, "end": {"date": "2026-09-15"}}, "primary")
    check("dia inteiro é detectado", inteiro["dia_inteiro"] is True, inteiro)
    eq("dia inteiro sem conversão de fuso", inteiro["inicio"], "2026-09-14 (dia inteiro)")
    com_hora = gcalendar._summarize(
        {"id": "e2", "summary": "Call",
         "start": {"dateTime": "2026-07-15T15:30:00+02:00"},
         "end": {"dateTime": "2026-07-15T16:00:00+02:00"}}, "primary")
    check("evento com hora não é dia inteiro", com_hora["dia_inteiro"] is False, com_hora)
    eq("evento com hora sai nos dois fusos", com_hora["inicio"],
       "2026-07-15 15:30 Madrid / 10:30 BRT")


def test_drive() -> None:
    global RESPOSTA
    import gdrive

    RESPOSTA = {"files": []}
    CHAMADAS.clear()
    gdrive.search("O'Brien relatório")
    query = kwargs_de("files.list")["q"]
    check("apóstrofo escapado", "O\\'Brien" in query, query)
    check("exclui a lixeira", "trashed = false" in query, query)

    CHAMADAS.clear()
    gdrive.search("name contains 'x'", full_query=True)
    eq("--query-crua passa direto", kwargs_de("files.list")["q"], "name contains 'x'")


def test_sheets() -> None:
    global RESPOSTA
    import gsheets

    RESPOSTA = {"updatedRange": "A1", "updatedCells": 2,
                "updates": {"updatedRange": "A1", "updatedRows": 1}}
    CHAMADAS.clear()
    gsheets.write("sid", "Gastos!A1:B1", [[1, 2]])
    eq("USER_ENTERED interpreta fórmula",
       kwargs_de("values.update").get("valueInputOption"), "USER_ENTERED")

    CHAMADAS.clear()
    gsheets.append("sid", "Gastos!A:B", [[1, 2]])
    eq("append insere linhas",
       kwargs_de("values.append").get("insertDataOption"), "INSERT_ROWS")

    # add_sheet é idempotente: aba que já existe é pulada, não vira erro.
    # Sem isso, reparar uma planilha meio montada exigiria saber de cabeça o
    # que falta — e o erro do Google é um 400 genérico.
    RESPOSTA = {
        "properties": {"title": "ledger"},
        "sheets": [{"properties": {"title": "transacoes", "sheetId": 0,
                                   "gridProperties": {"rowCount": 1, "columnCount": 1}}}],
    }
    CHAMADAS.clear()
    resultado = gsheets.add_sheet("sid", ["transacoes", "contas"])
    eq("add_sheet pula aba existente", resultado["ja_existiam"], ["transacoes"])
    eq("add_sheet cria só o que falta", resultado["criadas"], ["contas"])
    pedidos = kwargs_de("spreadsheets.batchUpdate")["body"]["requests"]
    eq("batchUpdate pede uma aba só",
       [r["addSheet"]["properties"]["title"] for r in pedidos], ["contas"])

    CHAMADAS.clear()
    resultado = gsheets.add_sheet("sid", ["transacoes"])
    eq("add_sheet sem nada a fazer não chama a API", CHAMADAS_sem_get(), [])
    eq("add_sheet sem nada a fazer devolve criadas vazio", resultado["criadas"], [])


def main() -> int:
    import auth

    auth.service = lambda *a, **k: No()  # nenhum teste toca a rede

    for teste in (
        test_parser, test_gmail_mime, test_fuso_duplo, test_conversoes,
        test_gmail_anexo, test_gmail_draft, test_nenhum_envio, test_calendar,
        test_drive, test_sheets,
    ):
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
