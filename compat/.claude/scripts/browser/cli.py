#!/usr/bin/env python3
"""CLI do navegador do segundo cérebro — uma sessão de Chrome, sempre a mesma.

Por que isto existe fora dos conectores: MCP e o CLI `gsuite` cobrem Google,
Slack, Notion, Jira e GitHub. O que sobra — LinkedIn, painel de analytics,
qualquer coisa atrás de login sem API — só se alcança com um navegador que
guarda cookie. Este é esse navegador: perfil dedicado, fora do repositório,
com o Chrome que já está instalado na máquina.

    ... browser/cli.py login linkedin     # abre a janela; você loga na mão
    ... browser/cli.py status             # o que o perfil já tem, sem rede
    ... browser/cli.py verificar          # as sessões ainda valem?
    ... browser/cli.py texto <url>        # a página como texto legível
    ... browser/cli.py linkedin posts --detalhar --salvar

**Só leitura.** Não há comando que clique, preencha campo, publique ou apague —
pela mesma razão que o CLI do Gmail tem `draft` e não tem `send`. O perfil é
persistente justamente para que aceitar cookie e fazer login aconteçam uma vez,
na mão dele, e nunca precisem de um clique automatizado.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import linkedin  # noqa: E402
import sessao  # noqa: E402
from comum import emit, fail  # noqa: E402
from sessao import (  # noqa: E402
    PLATAFORMAS,
    BrowserError,
    contexto,
    ir_para,
    links_da_pagina,
    texto_da_pagina,
)

ROOT = sessao.ROOT
NDJSON_LINKEDIN = ROOT / "_normalized" / "conteudo" / "linkedin" / "metricas.ndjson"


# --- login ------------------------------------------------------------------


def cmd_login(args) -> int:
    plataforma = args.plataforma
    if plataforma and plataforma not in PLATAFORMAS and not args.url:
        return fail(
            f"plataforma desconhecida: {plataforma}\n"
            f"conhecidas: {', '.join(PLATAFORMAS)} — ou passe --url",
            2,
        )
    url = args.url or (PLATAFORMAS[plataforma]["login"] if plataforma else "https://www.google.com")

    sessao.aviso_stdin()
    print(
        "Abrindo o Chrome no perfil do segundo cérebro.\n"
        f"  perfil: {sessao.PERFIL}\n"
        f"  url:    {url}\n\n"
        "Faça o login (e aceite os banners de cookie) como faria normalmente.\n"
        "Quando terminar, FECHE A JANELA — é o fechamento que grava a sessão no "
        "disco.\n"
        f"Se esquecer, o comando solta sozinho em {args.minutos} minutos."
    )

    with contexto(headed=True, timeout_ms=60_000) as (context, page):
        try:
            page.goto(url, wait_until="domcontentloaded")
        except Exception:
            pass  # navegação falha não deve impedir o login manual
        try:
            context.wait_for_event("close", timeout=args.minutos * 60_000)
        except Exception:
            print("tempo esgotado — fechando a janela e gravando o que já existe.")

    estado = sessao.sessoes_no_disco()
    ativas = [slug for slug, tem in estado.items() if tem]
    return emit(
        {"perfil": str(sessao.PERFIL), "com_cookie": ativas},
        "sessão gravada. com cookie no perfil: "
        + (", ".join(ativas) if ativas else "nenhuma plataforma conhecida ainda"),
        args.json,
    )


# --- status e verificação ---------------------------------------------------


def cmd_status(args) -> int:
    existe = sessao.perfil_existe()
    tamanho = sessao.tamanho_perfil()
    hosts = sessao.cookies_por_host(minimo=2)
    conhecidas = sessao.sessoes_no_disco()

    dados = {
        "perfil": str(sessao.PERFIL),
        "existe": existe,
        "tamanho_mb": round(tamanho / 1_048_576, 1),
        "chrome": str(sessao.CHROME_APP) if sessao.CHROME_APP.exists() else None,
        "plataformas": conhecidas,
        "hosts": hosts[: args.limite],
    }

    linhas = [
        f"perfil:  {sessao.PERFIL}",
        f"estado:  {'pronto' if existe else 'ainda não criado — rode `login`'}",
        f"tamanho: {dados['tamanho_mb']} MB",
        f"chrome:  {dados['chrome'] or 'NÃO ENCONTRADO'}",
        "",
        "plataformas conhecidas (cookie em disco, não prova de sessão viva):",
    ]
    for slug, tem in conhecidas.items():
        linhas.append(f"  {'✔' if tem else '·'} {PLATAFORMAS[slug]['nome']}")
    if hosts:
        linhas += ["", f"domínios com cookie ({len(hosts)}):"]
        for item in hosts[: args.limite]:
            quando = (item["expira"] or "—")[:10]
            linhas.append(f"  {item['host']:<40} {item['cookies']:>4} cookies   até {quando}")
    return emit(dados, "\n".join(linhas), args.json)


def cmd_verificar(args) -> int:
    alvos = args.plataforma or list(PLATAFORMAS)
    desconhecidas = [p for p in alvos if p not in PLATAFORMAS]
    if desconhecidas:
        return fail(f"plataforma desconhecida: {', '.join(desconhecidas)}", 2)

    # Só vai à rede o que tem cookie: navegar para provar que uma plataforma em
    # que ele nunca logou não está logada é gastar 10 segundos para saber o que
    # o disco já dizia.
    no_disco = sessao.sessoes_no_disco()
    resultados = []
    a_sondar = [p for p in alvos if no_disco.get(p)]
    for slug in alvos:
        if not no_disco.get(slug):
            resultados.append(
                {"plataforma": slug, "nome": PLATAFORMAS[slug]["nome"],
                 "logado": False, "url_final": None, "motivo": "sem cookie no perfil"}
            )

    if a_sondar:
        with contexto(headed=args.headed) as (_, page):
            for slug in a_sondar:
                resultados.append(sessao.verificar_sessao(page, slug))

    ordem = {slug: i for i, slug in enumerate(alvos)}
    resultados.sort(key=lambda item: ordem[item["plataforma"]])
    texto = "\n".join(
        f"  {'✔' if r['logado'] else '✘'} {r['nome']:<12} "
        f"{r.get('motivo') or r['url_final'] or ''}"
        for r in resultados
    )
    codigo = 0 if all(r["logado"] for r in resultados) else 1
    emit(resultados, texto, args.json)
    return codigo


# --- leitura de página ------------------------------------------------------


def _ler(args, formato: str):
    with contexto(headed=args.headed) as (_, page):
        final = ir_para(page, args.url, esperar=args.esperar, rolar=args.rolar)
        if formato == "texto":
            conteudo = texto_da_pagina(page)
        elif formato == "html":
            conteudo = page.content()
        else:
            conteudo = links_da_pagina(page)
        titulo = page.title()
    return final, titulo, conteudo


def cmd_texto(args) -> int:
    final, titulo, conteudo = _ler(args, "texto")
    if args.limite and len(conteudo) > args.limite:
        conteudo = conteudo[: args.limite] + f"\n\n… (cortado em {args.limite} caracteres)"
    dados = {"url": final, "titulo": titulo, "texto": conteudo}
    if args.saida:
        Path(args.saida).write_text(conteudo, encoding="utf-8")
        return emit(dados | {"texto": None, "saida": args.saida},
                    f"{len(conteudo)} caracteres em {args.saida}", args.json)
    return emit(dados, f"# {titulo}\n{final}\n\n{conteudo}", args.json)


def cmd_html(args) -> int:
    final, titulo, conteudo = _ler(args, "html")
    if args.saida:
        Path(args.saida).write_text(conteudo, encoding="utf-8")
        return emit({"url": final, "titulo": titulo, "saida": args.saida},
                    f"{len(conteudo)} caracteres em {args.saida}", args.json)
    return emit({"url": final, "titulo": titulo, "html": conteudo}, conteudo, args.json)


def cmd_links(args) -> int:
    import re

    final, titulo, itens = _ler(args, "links")
    if args.filtro:
        padrao = re.compile(args.filtro, re.I)
        itens = [l for l in itens if padrao.search(l["url"]) or padrao.search(l["texto"])]
    vistos, unicos = set(), []
    for item in itens:
        if item["url"] in vistos:
            continue
        vistos.add(item["url"])
        unicos.append(item)
    texto = "\n".join(f"{l['texto'][:60]:<60} {l['url']}" for l in unicos[: args.limite])
    return emit({"url": final, "titulo": titulo, "links": unicos[: args.limite]}, texto, args.json)


def cmd_screenshot(args) -> int:
    saida = Path(args.saida).expanduser().resolve()
    saida.parent.mkdir(parents=True, exist_ok=True)
    with contexto(headed=args.headed) as (_, page):
        final = ir_para(page, args.url, esperar=args.esperar, rolar=args.rolar)
        page.screenshot(path=str(saida), full_page=args.completa)
    return emit({"url": final, "saida": str(saida)}, f"imagem em {saida}", args.json)


def cmd_pdf(args) -> int:
    saida = Path(args.saida).expanduser().resolve()
    saida.parent.mkdir(parents=True, exist_ok=True)
    # PDF só existe no Chromium headless; com janela visível a API não responde.
    with contexto(headed=False) as (_, page):
        final = ir_para(page, args.url, esperar=args.esperar, rolar=args.rolar)
        page.pdf(path=str(saida), format="A4", print_background=True)
    return emit({"url": final, "saida": str(saida)}, f"pdf em {saida}", args.json)


# --- linkedin ---------------------------------------------------------------


def cmd_linkedin(args) -> int:
    if args.acao == "posts":
        return _linkedin_posts(args)
    if args.acao == "metricas":
        with contexto(headed=args.headed) as (_, page):
            dados = linkedin.metricas_do_post(page, args.urn)
        bruto = dados.pop("_texto", "")
        if not any(dados.get(k) is not None for k in ("impressoes", "reacoes", "comentarios")):
            return _sem_metrica(bruto, args.urn)
        return emit(dados, _linha_metrica(dados), args.json)
    if args.acao == "analytics":
        with contexto(headed=args.headed) as (_, page):
            dados = linkedin.analytics(page)
        bruto = dados.pop("_texto", "")
        if not any(dados.get(k) is not None for k in ("impressoes", "reacoes", "comentarios")):
            return _sem_metrica(bruto, "analytics")
        return emit(dados, _linha_metrica(dados), args.json)
    if args.acao == "calibrar":
        return _linkedin_calibrar(args)
    return fail(f"ação desconhecida: {args.acao}", 2)


def _linkedin_posts(args) -> int:
    with contexto(headed=args.headed) as (_, page):
        itens = linkedin.posts(page, quem=args.perfil, limite=args.limite, rolagens=args.rolagens)
        if args.detalhar:
            # O card da atividade recente nem sempre mostra impressões; o
            # resumo do post sempre mostra. Só vale a navegação extra para o
            # que ficou faltando.
            for item in itens:
                if item.get("impressoes") is None:
                    detalhe = linkedin.metricas_do_post(page, item["urn"])
                    detalhe.pop("_texto", None)
                    for chave, valor in detalhe.items():
                        if valor is not None and item.get(chave) is None:
                            item[chave] = valor

    if not itens:
        return fail(
            "nenhum post encontrado.\n"
            "Ou a sessão expirou (`... browser/cli.py verificar linkedin`), ou o "
            "LinkedIn mudou a marcação. Para ver o que a página devolveu:\n"
            "  ... browser/cli.py linkedin calibrar --saida /tmp/li.txt",
            1,
        )

    if args.salvar:
        _salvar_metricas(itens)

    largura = max((len(i["trecho"]) for i in itens), default=10)
    texto = "\n".join(
        f"{i['trecho']:<{min(largura, 90)}}  "
        f"{_n(i.get('impressoes')):>8} impr  "
        f"{_n(i.get('reacoes')):>5} reac  "
        f"{_n(i.get('comentarios')):>4} com"
        for i in itens
    )
    return emit(itens, texto, args.json)


def _linkedin_calibrar(args) -> int:
    """O que a página devolveu, cru. É o que se lê quando o coletor volta vazio.

    Coletor que depende do HTML de terceiro quebra quando o terceiro muda, e o
    sintoma é zero resultado — indistinguível de "não há nada". Este comando é
    o que separa as duas hipóteses sem adivinhação.
    """
    alvo = args.url or linkedin.FEED_ATIVIDADE
    with contexto(headed=args.headed) as (_, page):
        if "{handle}" in alvo:
            alvo = alvo.format(handle=args.perfil or linkedin.handle(page))
        final = ir_para(page, alvo, rolar=args.rolagens)
        texto = texto_da_pagina(page)
        cards = page.evaluate(
            "(s) => document.querySelectorAll(s).length", linkedin.SELETOR_POST
        )
        html = page.content()

    saida = Path(args.saida).expanduser().resolve()
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(texto, encoding="utf-8")
    saida.with_suffix(".html").write_text(html, encoding="utf-8")
    return emit(
        {"url": final, "cards": cards, "texto": str(saida), "html": str(saida.with_suffix(".html"))},
        f"url final: {final}\ncontainers casando o seletor: {cards}\n"
        f"texto:  {saida}\nhtml:   {saida.with_suffix('.html')}",
        args.json,
    )


def _salvar_metricas(itens: list[dict]) -> None:
    """Uma linha por coleta, append-only — é série temporal, não estado.

    Sobrescrever perderia o que interessa: a mesma métrica medida em dois
    momentos é o que diz se o post ainda está circulando.
    """
    NDJSON_LINKEDIN.parent.mkdir(parents=True, exist_ok=True)
    with NDJSON_LINKEDIN.open("a", encoding="utf-8") as arquivo:
        for item in itens:
            arquivo.write(json.dumps(item, ensure_ascii=False) + "\n")
    print(f"gravado em {NDJSON_LINKEDIN.relative_to(ROOT)} ({len(itens)} linhas)", file=sys.stderr)


def _sem_metrica(bruto: str, alvo: str) -> int:
    destino = ROOT / ".claude" / "data" / "tmp" / f"linkedin-{alvo[-12:]}.txt"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(bruto or "", encoding="utf-8")
    return fail(
        "a página carregou, mas nenhuma métrica foi reconhecida no texto.\n"
        f"O que a página devolveu está em {destino} — se os números estão lá com "
        "outro rótulo, é a regex de `linkedin.py` que precisa aprender a palavra.",
        1,
    )


def _linha_metrica(dados: dict) -> str:
    return (
        f"impressões:        {_n(dados.get('impressoes'))}\n"
        f"reações:           {_n(dados.get('reacoes'))}\n"
        f"comentários:       {_n(dados.get('comentarios'))}\n"
        f"compartilhamentos: {_n(dados.get('compartilhamentos'))}"
    )


def _n(valor: int | None) -> str:
    return "—" if valor is None else f"{valor:,}".replace(",", ".")


# --- parser -----------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="browser/cli.py",
        description="Sessão de Chrome dedicada ao segundo cérebro — só leitura.",
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    def navegacao(p, *, com_url=True):
        if com_url:
            p.add_argument("url")
        p.add_argument("--rolar", type=int, default=0,
                       help="quantas rolagens antes de ler (feed carrega sob demanda)")
        p.add_argument("--esperar", help="seletor CSS a aguardar antes de ler")
        p.add_argument("--headed", action="store_true", help="mostra a janela")
        return p

    p = sub.add_parser("login", help="abre a janela para você logar na mão")
    p.add_argument("plataforma", nargs="?", choices=list(PLATAFORMAS))
    p.add_argument("--url", help="qualquer outra URL de login")
    p.add_argument("--minutos", type=int, default=15)
    p.set_defaults(func=cmd_login)

    p = sub.add_parser("status", help="o que o perfil tem, sem tocar na rede")
    p.add_argument("--limite", type=int, default=20)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("verificar", help="as sessões ainda valem? (navega; sai 1 se alguma caiu)")
    p.add_argument("plataforma", nargs="*", choices=list(PLATAFORMAS) or None)
    p.add_argument("--headed", action="store_true")
    p.set_defaults(func=cmd_verificar)

    p = navegacao(sub.add_parser("texto", help="a página como texto legível"))
    p.add_argument("--limite", type=int, default=0, help="corta em N caracteres (0 = inteiro)")
    p.add_argument("--saida", help="grava em arquivo em vez de imprimir")
    p.set_defaults(func=cmd_texto)

    p = navegacao(sub.add_parser("html", help="o HTML renderizado"))
    p.add_argument("--saida")
    p.set_defaults(func=cmd_html)

    p = navegacao(sub.add_parser("links", help="os links da página"))
    p.add_argument("--filtro", help="regex sobre url ou texto")
    p.add_argument("--limite", type=int, default=100)
    p.set_defaults(func=cmd_links)

    p = navegacao(sub.add_parser("screenshot", help="imagem da página"))
    p.add_argument("--saida", required=True)
    p.add_argument("--completa", action="store_true", help="página inteira, não só a viewport")
    p.set_defaults(func=cmd_screenshot)

    p = navegacao(sub.add_parser("pdf", help="a página impressa em PDF"))
    p.add_argument("--saida", required=True)
    p.set_defaults(func=cmd_pdf)

    p = sub.add_parser("linkedin", help="métricas de post")
    la = p.add_subparsers(dest="acao", required=True)
    s = la.add_parser("posts", help="posts recentes com o que houver de métrica")
    s.add_argument("--perfil", help="handle; sem isto, resolve pelo /in/me/")
    s.add_argument("--limite", type=int, default=10)
    s.add_argument("--rolagens", type=int, default=4)
    s.add_argument("--detalhar", action="store_true",
                   help="abre o resumo de cada post sem impressões (uma navegação por post)")
    s.add_argument("--salvar", action="store_true",
                   help="append em _normalized/conteudo/linkedin/metricas.ndjson")
    s = la.add_parser("metricas", help="o resumo de um post")
    s.add_argument("urn", help="urn:li:activity:… (aparece em `linkedin posts`)")
    s = la.add_parser("analytics", help="o agregado do criador")
    s = la.add_parser("calibrar", help="despeja o que a página devolveu, para ajustar o parser")
    s.add_argument("--url", help="por padrão, a atividade recente do perfil")
    s.add_argument("--perfil")
    s.add_argument("--rolagens", type=int, default=3)
    s.add_argument("--saida", default="/tmp/linkedin-calibracao.txt")
    for acao in la.choices.values():
        acao.add_argument("--headed", action="store_true")
    p.set_defaults(func=cmd_linkedin)

    return parser


def main() -> int:
    # `--json` sai do argv antes do argparse: com subparser aninhado, uma flag
    # do parser raiz só seria aceita ANTES do subcomando, e ninguém escreve
    # `cli.py --json linkedin posts`. Mesma decisão do CLI do gsuite.
    argv = [item for item in sys.argv[1:] if item != "--json"]
    as_json = len(argv) != len(sys.argv) - 1
    args = build_parser().parse_args(argv)
    args.json = as_json
    for opcional in ("rolar", "esperar", "headed", "limite", "saida", "perfil"):
        if not hasattr(args, opcional):
            setattr(args, opcional, None if opcional in ("esperar", "saida", "perfil") else 0)
    try:
        return args.func(args)
    except BrowserError as error:
        return fail(str(error), 2)
    except linkedin.SessaoExpirada as error:
        return fail(str(error), 3)
    except KeyboardInterrupt:
        return fail("interrompido", 130)
    except Exception as error:
        return fail(f"{type(error).__name__}: {str(error).splitlines()[0] if str(error) else error}", 1)


if __name__ == "__main__":
    raise SystemExit(main())
