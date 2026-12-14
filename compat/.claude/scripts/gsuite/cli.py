#!/usr/bin/env python3
"""CLI da conta Google pessoal — Gmail, Calendar, Drive, Docs e Sheets.

Por que isto existe fora do MCP: o conector Google do claude.ai é escopado à
conta que autenticou, e essa é a corporativa. Este CLI dá ao segundo cérebro a
conta pessoal sem conflitar com a da empresa — e, por não depender de sessão
interativa, é o único caminho que o heartbeat da Fase 6 consegue usar.

Saída em texto PT-BR por padrão, `--json` para consumo programático.
Todo subcomando aceita os dois.

    uv run --project .claude/scripts python .claude/scripts/gsuite/cli.py auth login
    ... cli.py gmail search "is:unread newer_than:1d" --limit 10
    ... cli.py calendar agenda --days 1
    ... cli.py sheets read <id> --range "Gastos!A1:F50"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Executado como script: sys.path[0] já é este diretório, então os módulos
# irmãos importam direto. O caminho explícito cobre o caso de import indireto.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import auth  # noqa: E402
from common import api_error, emit, fail  # noqa: E402


# --- auth -------------------------------------------------------------------


def cmd_auth(args) -> int:
    if args.acao == "login":
        if args.force and auth.token_path().exists():
            auth.token_path().unlink()
        creds = auth.authorize()
        info = auth.whoami(creds)
        return emit(info, f"autenticado como {info['conta']}\ntoken em {info['token']}", args.json)

    if args.acao == "status":
        try:
            info = auth.whoami()
        except auth.AuthError as error:
            return fail(str(error), 2)
        texto = "\n".join(
            [
                f"conta:   {info['conta']}",
                f"válido:  {'sim' if info['valido'] else 'não'}",
                f"expira:  {info['expira_em'] or '—'}",
                f"token:   {info['token']}",
                f"escopos: {len(info['escopos'])}",
                *[f"  - {scope}" for scope in info["escopos"]],
            ]
        )
        return emit(info, texto, args.json)

    if args.acao == "ajuda":
        return emit(
            {"ajuda": auth.ACCESS_DENIED_HELP}, auth.ACCESS_DENIED_HELP, args.json
        )

    if args.acao == "logout":
        existia = auth.token_path().exists()
        if existia:
            auth.token_path().unlink()
        return emit(
            {"removido": existia},
            "token removido" if existia else "não havia token",
            args.json,
        )
    return fail(f"ação desconhecida: {args.acao}", 2)


# --- gmail ------------------------------------------------------------------


def cmd_gmail(args) -> int:
    import gmail

    if args.acao == "search":
        items = gmail.search(args.query, args.limit, include_body=args.corpo)
        return emit(items, gmail.render_list(items), args.json)
    if args.acao == "read":
        item = gmail.read(args.id)
        return emit(item, gmail.render_message(item), args.json)
    if args.acao == "thread":
        data = gmail.thread(args.id)
        return emit(data, gmail.render_thread(data), args.json)
    if args.acao == "attachments":
        data = gmail.attachments(args.id)
        linhas = [f"{data['assunto']}  ({data['id']})"]
        for anexo in data["anexos"]:
            linhas.append(f"  {anexo['nome']:<44} {anexo['mime']:<28} {anexo['bytes']} bytes")
        return emit(data, "\n".join(linhas) if data["anexos"] else "sem anexo", args.json)
    if args.acao == "download":
        try:
            data = gmail.download_attachment(args.id, args.destino, nome=args.nome)
        except ValueError as erro:
            return fail(str(erro), 2)
        return emit(data, f"{data['arquivo']}  ({data['bytes']} bytes)", args.json)
    if args.acao == "labels":
        items = gmail.labels()
        return emit(items, "\n".join(f"{i['id']:28} {i['nome']}" for i in items), args.json)
    if args.acao == "label":
        data = gmail.label_message(args.id, args.add or [], args.remove or [])
        return emit(data, f"{data['id']} → {', '.join(data['labels'])}", args.json)
    if args.acao == "drafts":
        items = gmail.drafts(args.limit)
        return emit(
            items,
            "\n".join(f"{i['draft_id']}  para {i['para']}  — {i['assunto']}" for i in items)
            or "nenhum rascunho",
            args.json,
        )
    if args.acao == "draft":
        corpo = Path(args.body_file).read_text(encoding="utf-8") if args.body_file else args.body
        if not corpo:
            return fail("informe --body ou --body-file", 2)
        data = gmail.draft(
            args.to, args.subject, corpo,
            cc=args.cc or "", bcc=args.bcc or "", reply_to_message=args.reply_to,
        )
        texto = (
            f"rascunho {data['draft_id']} criado\n"
            f"para: {data['para']}\nassunto: {data['assunto']}\n\n{data['aviso']}"
        )
        return emit(data, texto, args.json)
    return fail(f"ação desconhecida: {args.acao}", 2)


# --- calendar ---------------------------------------------------------------


def cmd_calendar(args) -> int:
    import gcalendar

    if args.acao == "list":
        items = gcalendar.calendars()
        return emit(items, gcalendar.render_calendars(items), args.json)
    if args.acao == "events":
        items = gcalendar.events(args.days, args.calendar, args.limit)
        return emit(items, gcalendar.render_events(items), args.json)
    if args.acao == "agenda":
        items = gcalendar.agenda(args.days, args.limit)
        return emit(items, gcalendar.render_events(items), args.json)
    if args.acao == "create":
        data = gcalendar.create(
            args.summary, args.start, args.end,
            calendar_id=args.calendar, description=args.description or "",
            location=args.location or "", attendees=args.attendee or [],
        )
        return emit(data, f"criado: {data['titulo']}\n{data['inicio']}\nid {data['id']}", args.json)
    if args.acao == "delete":
        data = gcalendar.delete(args.id, args.calendar)
        return emit(data, f"evento {args.id} removido", args.json)
    return fail(f"ação desconhecida: {args.acao}", 2)


# --- drive ------------------------------------------------------------------


def cmd_drive(args) -> int:
    import gdrive

    if args.acao == "search":
        items = gdrive.search(args.query, args.limit, full_query=args.query_crua)
        return emit(items, gdrive.render_list(items), args.json)
    if args.acao == "recent":
        items = gdrive.recent(args.limit)
        return emit(items, gdrive.render_list(items), args.json)
    if args.acao == "info":
        item = gdrive.metadata(args.id)
        return emit(item, gdrive.render_list([item]), args.json)
    if args.acao == "read":
        data = gdrive.read(args.id, max_chars=args.max_chars)
        return emit(data, gdrive.render_read(data), args.json)
    if args.acao == "download":
        data = gdrive.download(args.id, args.destino)
        return emit(data, f"{data['nome']} → {data['salvo_em']} ({data['bytes']} bytes)", args.json)
    if args.acao == "upload":
        data = gdrive.upload(args.caminho, folder_id=args.folder, name=args.nome)
        return emit(data, f"enviado: {data['nome']}\nid {data['id']}", args.json)
    return fail(f"ação desconhecida: {args.acao}", 2)


# --- docs -------------------------------------------------------------------


def cmd_docs(args) -> int:
    import gdocs

    if args.acao == "read":
        data = gdocs.read(args.id, max_chars=args.max_chars)
        return emit(data, gdocs.render_read(data), args.json)
    if args.acao == "create":
        corpo = Path(args.body_file).read_text(encoding="utf-8") if args.body_file else (args.body or "")
        data = gdocs.create(args.title, corpo)
        return emit(data, gdocs.render_created(data), args.json)
    if args.acao == "append":
        texto = Path(args.body_file).read_text(encoding="utf-8") if args.body_file else args.text
        if not texto:
            return fail("informe --text ou --body-file", 2)
        data = gdocs.append(args.id, texto)
        return emit(data, f"{data['acrescentado']} caractere(s) acrescentado(s)", args.json)
    return fail(f"ação desconhecida: {args.acao}", 2)


# --- sheets -----------------------------------------------------------------


def cmd_sheets(args) -> int:
    import gsheets

    if args.acao == "info":
        data = gsheets.info(args.id)
        return emit(data, gsheets.render_info(data), args.json)
    if args.acao == "read":
        data = gsheets.read(args.id, args.range)
        return emit(data, gsheets.render_read(data), args.json)
    if args.acao == "write":
        data = gsheets.write(args.id, args.range, gsheets.parse_values(args.values))
        return emit(data, f"{data['celulas_atualizadas']} célula(s) em {data['intervalo']}", args.json)
    if args.acao == "append":
        data = gsheets.append(args.id, args.range, gsheets.parse_values(args.values))
        return emit(data, f"{data['linhas_adicionadas']} linha(s) em {data['intervalo']}", args.json)
    if args.acao == "clear":
        data = gsheets.clear(args.id, args.range)
        return emit(data, f"limpo: {data['intervalo_limpo']}", args.json)
    if args.acao == "create":
        data = gsheets.create(args.title, args.aba or None)
        return emit(data, f"criada: {data['titulo']}\nid {data['id']}\n{data['link']}", args.json)
    if args.acao == "add-sheet":
        data = gsheets.add_sheet(args.id, args.aba)
        partes = []
        if data["criadas"]:
            partes.append("criadas: " + ", ".join(data["criadas"]))
        if data["ja_existiam"]:
            partes.append("já existiam: " + ", ".join(data["ja_existiam"]))
        return emit(data, "\n".join(partes) or "nada a fazer", args.json)
    return fail(f"ação desconhecida: {args.acao}", 2)


# --- parser -----------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gsuite",
        description="Conta Google pessoal: Gmail, Calendar, Drive, Docs e Sheets.",
    )
    parser.add_argument("--json", action="store_true", help="saída em JSON")
    sub = parser.add_subparsers(dest="superficie", required=True)

    # auth
    p = sub.add_parser(
        "auth",
        help="autenticação OAuth — use `auth ajuda` para o erro 403 access_denied",
    )
    p.add_argument("acao", choices=["login", "status", "logout", "ajuda"])
    p.add_argument("--force", action="store_true", help="descarta o token e reautoriza do zero")
    p.set_defaults(func=cmd_auth)

    # gmail
    p = sub.add_parser("gmail", help="ler, buscar, rotular e rascunhar (nunca enviar)")
    ga = p.add_subparsers(dest="acao", required=True)
    s = ga.add_parser("search", help="busca com a sintaxe do Gmail")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--corpo", action="store_true", help="inclui o corpo (mais lento)")
    s = ga.add_parser("read"); s.add_argument("id")
    s = ga.add_parser("thread"); s.add_argument("id")
    s = ga.add_parser("attachments", help="lista os anexos de uma mensagem")
    s.add_argument("id")
    s = ga.add_parser("download", help="baixa um anexo para o disco")
    s.add_argument("id"); s.add_argument("destino", help="arquivo ou diretório")
    s.add_argument("--nome", help="nome do anexo, quando a mensagem tem mais de um")
    ga.add_parser("labels")
    s = ga.add_parser("label", help="adiciona e remove labels de uma mensagem")
    s.add_argument("id")
    s.add_argument("--add", action="append")
    s.add_argument("--remove", action="append")
    s = ga.add_parser("drafts"); s.add_argument("--limit", type=int, default=20)
    s = ga.add_parser("draft", help="cria rascunho — NÃO envia")
    s.add_argument("--to", required=True)
    s.add_argument("--subject", required=True)
    s.add_argument("--body")
    s.add_argument("--body-file", dest="body_file")
    s.add_argument("--cc"); s.add_argument("--bcc")
    s.add_argument("--reply-to", dest="reply_to", help="id da mensagem a responder na thread")
    p.set_defaults(func=cmd_gmail)

    # calendar
    p = sub.add_parser("calendar", help="calendários e eventos")
    ca = p.add_subparsers(dest="acao", required=True)
    ca.add_parser("list", help="calendários disponíveis")
    for nome, ajuda in (("events", "eventos de um calendário"), ("agenda", "todos os calendários")):
        s = ca.add_parser(nome, help=ajuda)
        s.add_argument("--days", type=float, default=1, help="janela em dias (negativo = passado)")
        s.add_argument("--limit", type=int, default=50)
        if nome == "events":
            s.add_argument("--calendar", default="primary")
    s = ca.add_parser("create")
    s.add_argument("--summary", required=True)
    s.add_argument("--start", required=True, help="ISO ou 'AAAA-MM-DD HH:MM' (fuso Madrid)")
    s.add_argument("--end", required=True)
    s.add_argument("--calendar", default="primary")
    s.add_argument("--description"); s.add_argument("--location")
    s.add_argument("--attendee", action="append")
    s = ca.add_parser("delete"); s.add_argument("id"); s.add_argument("--calendar", default="primary")
    p.set_defaults(func=cmd_calendar)

    # drive
    p = sub.add_parser("drive", help="buscar, ler, baixar e enviar arquivos")
    da = p.add_subparsers(dest="acao", required=True)
    s = da.add_parser("search")
    s.add_argument("query"); s.add_argument("--limit", type=int, default=20)
    s.add_argument("--query-crua", dest="query_crua", action="store_true",
                   help="trata a query como expressão da API do Drive")
    s = da.add_parser("recent"); s.add_argument("--limit", type=int, default=20)
    s = da.add_parser("info"); s.add_argument("id")
    s = da.add_parser("read"); s.add_argument("id")
    s.add_argument("--max-chars", dest="max_chars", type=int, default=20000)
    s = da.add_parser("download"); s.add_argument("id"); s.add_argument("destino")
    s = da.add_parser("upload"); s.add_argument("caminho")
    s.add_argument("--folder"); s.add_argument("--nome")
    p.set_defaults(func=cmd_drive)

    # docs
    p = sub.add_parser("docs", help="ler, criar e acrescentar texto em documentos")
    oa = p.add_subparsers(dest="acao", required=True)
    s = oa.add_parser("read"); s.add_argument("id")
    s.add_argument("--max-chars", dest="max_chars", type=int, default=20000)
    s = oa.add_parser("create"); s.add_argument("--title", required=True)
    s.add_argument("--body"); s.add_argument("--body-file", dest="body_file")
    s = oa.add_parser("append"); s.add_argument("id")
    s.add_argument("--text"); s.add_argument("--body-file", dest="body_file")
    p.set_defaults(func=cmd_docs)

    # sheets
    p = sub.add_parser("sheets", help="ler e escrever intervalos de planilha")
    ha = p.add_subparsers(dest="acao", required=True)
    s = ha.add_parser("info"); s.add_argument("id")
    s = ha.add_parser("read"); s.add_argument("id")
    s.add_argument("--range", help="A1, ex.: 'Gastos!A1:F50'. Sem isto, a primeira aba inteira")
    for nome in ("write", "append"):
        s = ha.add_parser(nome)
        s.add_argument("id"); s.add_argument("--range", required=True)
        s.add_argument("--values", required=True,
                       help="JSON [[a,b],[c,d]] ou CSV simples 'a,b;c,d'")
    s = ha.add_parser("clear"); s.add_argument("id"); s.add_argument("--range", required=True)
    s = ha.add_parser("create"); s.add_argument("--title", required=True)
    s.add_argument("--aba", action="append", help="nome de aba (repetível)")
    s = ha.add_parser("add-sheet"); s.add_argument("id")
    s.add_argument("--aba", action="append", required=True,
                   help="nome de aba a acrescentar (repetível). Aba existente é pulada")
    p.set_defaults(func=cmd_sheets)

    return parser


def main() -> int:
    # `--json` é extraído do argv antes do argparse para funcionar em qualquer
    # posição. Com subparsers aninhados, uma flag declarada no parser raiz só
    # seria aceita antes do subcomando — e `cli.py gmail search x --json` é
    # exatamente como qualquer um escreveria.
    argv = [item for item in sys.argv[1:] if item != "--json"]
    as_json = len(argv) != len(sys.argv) - 1
    args = build_parser().parse_args(argv)
    args.json = as_json
    try:
        return args.func(args)
    except auth.AuthError as error:
        return fail(str(error), 2)
    except FileNotFoundError as error:
        return fail(str(error), 1)
    except KeyboardInterrupt:
        return fail("interrompido", 130)
    except Exception as error:  # HttpError e o resto, com mensagem acionável
        return fail(api_error(error), 1)


if __name__ == "__main__":
    raise SystemExit(main())
