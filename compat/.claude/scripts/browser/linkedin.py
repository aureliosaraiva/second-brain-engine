"""Métricas de post do LinkedIn, lidas da sessão logada.

A decisão que define este módulo: **ancorar no texto visível e no URN, nunca na
classe CSS.** O LinkedIn reescreve nome de classe toda semana (`.feed-shared-…`
vira `.update-components-…` sem aviso), e um coletor preso a seletor cosmético
quebra em silêncio — devolve zero post e parece que a conta não publicou nada.
O que não muda é o URN do post (`urn:li:activity:…`, é a chave do objeto) e a
palavra que o usuário lê ("impressões", "reações", "comentários").

O custo dessa escolha é o idioma: a interface sai em português, inglês ou
espanhol conforme a preferência da conta. As três estão cobertas.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from sessao import ir_para, texto_da_pagina

FEED_ATIVIDADE = "https://www.linkedin.com/in/{handle}/recent-activity/all/"
ANALYTICS = "https://www.linkedin.com/analytics/creator/content/"
POST_ANALYTICS = "https://www.linkedin.com/analytics/post-summary/{urn}/"

# O container de um post. Os dois atributos carregam o URN; qual deles o
# LinkedIn usa depende da superfície (feed, atividade recente, permalink), então
# se pergunta pelos dois.
SELETOR_POST = (
    '[data-urn*="urn:li:activity"], [data-id*="urn:li:activity"], '
    '[data-urn*="urn:li:ugcPost"], [data-id*="urn:li:ugcPost"]'
)

URN_RE = re.compile(r"urn:li:(?:activity|ugcPost):\d+")

# Um número seguido do rótulo. Duas sutilezas que custaram um caso de teste
# cada:
#
#   - a classe do número NÃO pode conter `\s`, que inclui `\n`. Com ela, um
#     "87" no fim de uma linha casava com "impressões" na linha seguinte —
#     duas métricas diferentes lidas como uma, sem erro nenhum;
#   - o separador de milhar do LinkedIn é espaço fino (U+202F) ou nbsp
#     conforme a locale, então os dois entram explicitamente.
ESPACO = "\u00a0\u202f\u2009 "


def _metrica(*rotulos: str) -> re.Pattern:
    alternativas = "|".join(rotulos)
    return re.compile(
        rf"([\d][\d.,{ESPACO}]*(?:[{ESPACO}]?(?:mil|mi|k|m))?)[^\S\n]{{0,3}}(?:{alternativas})",
        re.I,
    )


# Plural opcional em toda parte: o LinkedIn escreve "1 comment" e "4 comments",
# e rótulo só no plural perde justamente o post de engajamento baixo.
RE_IMPRESSOES = _metrica(r"impress(?:ões|oes)", r"impressions?", r"impresiones?")
RE_VISUALIZACOES = _metrica(r"visualiza(?:ções|coes)", r"views?", r"visualizaciones?")
RE_REACOES = _metrica(r"rea(?:ções|coes)", r"reactions?", r"reacciones?")
RE_COMENTARIOS = _metrica(r"coment[áa]rios?", r"comments?")
RE_COMPARTILHAMENTOS = _metrica(
    r"compartilhamentos?", r"republica(?:ções|coes)", r"reposts?", r"shares?",
    r"veces compartido",
)


def numero(texto: str | None) -> int | None:
    """`1.234` · `1,234` · `1,2 mil` · `3.4K` → inteiro.

    O separador de milhar troca de caractere conforme o idioma da interface, e
    a abreviação existe em todos. Ler `1.234` como `1` numa métrica de alcance
    não dá erro: dá um relatório que subconta por mil.
    """
    if texto is None:
        return None
    bruto = texto.strip().lower()
    for invisivel in ESPACO[:-1]:  # os mesmos espaços que a regex aceita
        bruto = bruto.replace(invisivel, " ")
    if not bruto:
        return None

    multiplicador = 1
    if re.search(r"(\d|\s)(mil|k)\b", bruto):
        multiplicador = 1_000
    elif re.search(r"(\d|\s)(mi|m)\b", bruto):
        multiplicador = 1_000_000

    limpo = re.sub(r"[^\d.,]", "", bruto)
    if not limpo:
        return None

    # Com os dois separadores presentes, o último é o decimal — vale nas duas
    # convenções (`1.234,5` em pt, `1,234.5` em en).
    if "." in limpo and "," in limpo:
        decimal = max(limpo.rfind("."), limpo.rfind(","))
        inteiro = re.sub(r"[.,]", "", limpo[:decimal])
        fracao = re.sub(r"[.,]", "", limpo[decimal:])
        valor = float(f"{inteiro}.{fracao}")
    elif "." in limpo or "," in limpo:
        sep = "." if "." in limpo else ","
        cauda = limpo.rsplit(sep, 1)[1]
        # Três dígitos depois do separador é milhar, sempre. Um ou dois só é
        # decimal quando há abreviação — `1,5 mil` é 1500, mas `1,50` avulso na
        # contagem de reações não existe.
        if len(cauda) == 3 or multiplicador == 1:
            valor = float(re.sub(r"[.,]", "", limpo))
        else:
            valor = float(limpo.replace(sep, "."))
    else:
        valor = float(limpo)

    return int(round(valor * multiplicador))


def _extrair(padrao: re.Pattern, texto: str) -> int | None:
    achado = padrao.search(texto)
    return numero(achado.group(1)) if achado else None


def metricas_do_texto(texto: str) -> dict[str, int | None]:
    """As cinco métricas que o card de um post mostra."""
    impressoes = _extrair(RE_IMPRESSOES, texto)
    return {
        # Nem toda superfície diz "impressões"; algumas dizem "visualizações".
        # São a mesma medida para post de texto, e manter as duas colunas
        # separadas produziria uma série metade vazia.
        "impressoes": impressoes if impressoes is not None else _extrair(RE_VISUALIZACOES, texto),
        "reacoes": _extrair(RE_REACOES, texto),
        "comentarios": _extrair(RE_COMENTARIOS, texto),
        "compartilhamentos": _extrair(RE_COMPARTILHAMENTOS, texto),
    }


def handle(page) -> str:
    """O identificador do perfil dele, perguntado ao próprio LinkedIn.

    `/in/me/` redireciona para o perfil da sessão. Pedir o handle em vez de
    configurá-lo evita o modo de falha clássico: alguém troca de conta e o
    coletor segue medindo o perfil antigo, que existe e responde.
    """
    final = ir_para(page, "https://www.linkedin.com/in/me/")
    achado = re.search(r"/in/([^/?#]+)", final)
    if not achado or achado.group(1) == "me":
        raise SessaoExpirada(
            "não foi possível resolver o perfil — a sessão do LinkedIn parece "
            "expirada.\nRode: ... browser/cli.py login linkedin"
        )
    return achado.group(1)


class SessaoExpirada(RuntimeError):
    pass


def _checar_parede(url: str) -> None:
    if re.search(r"/login|authwall|/checkpoint|/signup", url, re.I):
        raise SessaoExpirada(
            "o LinkedIn devolveu a tela de login — a sessão expirou.\n"
            "Rode: ... browser/cli.py login linkedin"
        )


def posts(page, *, quem: str | None = None, limite: int = 10, rolagens: int = 4) -> list[dict]:
    """Os posts recentes do perfil, com o que o card mostrar de métrica.

    A atividade recente nem sempre traz impressões — o LinkedIn só as mostra
    para o autor, e às vezes só depois de abrir o resumo do post. O que falta
    aqui vem de `metricas_do_post`.
    """
    alvo = quem or handle(page)
    final = ir_para(page, FEED_ATIVIDADE.format(handle=alvo), rolar=rolagens)
    _checar_parede(final)

    cards = page.evaluate(
        """(seletor) => Array.from(document.querySelectorAll(seletor)).map(no => ({
            urn: no.getAttribute('data-urn') || no.getAttribute('data-id') || '',
            texto: (no.innerText || '').trim()
        })).filter(c => c.texto)""",
        SELETOR_POST,
    )

    vistos: set[str] = set()
    saida: list[dict] = []
    for card in cards:
        achado = URN_RE.search(card["urn"]) or URN_RE.search(card["texto"])
        urn = achado.group(0) if achado else None
        # Sem URN não há identidade, e post sem identidade não dá para medir
        # duas vezes — que é o ponto inteiro de uma série temporal.
        if not urn or urn in vistos:
            continue
        vistos.add(urn)
        texto = card["texto"]
        saida.append(
            {
                "urn": urn,
                "url": f"https://www.linkedin.com/feed/update/{urn}/",
                "autor": alvo,
                "trecho": _trecho(texto),
                "coletado_em": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                **metricas_do_texto(texto),
            }
        )
        if len(saida) >= limite:
            break
    return saida


def metricas_do_post(page, urn: str) -> dict:
    """O resumo de analytics de um post — é onde as impressões sempre estão."""
    final = ir_para(page, POST_ANALYTICS.format(urn=urn), rolar=1)
    _checar_parede(final)
    texto = texto_da_pagina(page)
    return {
        "urn": urn,
        "url": f"https://www.linkedin.com/feed/update/{urn}/",
        "coletado_em": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        **metricas_do_texto(texto),
        "_texto": texto,
    }


def analytics(page) -> dict:
    """O agregado do criador — alcance e engajamento da janela corrente."""
    final = ir_para(page, ANALYTICS, rolar=2)
    _checar_parede(final)
    texto = texto_da_pagina(page)
    return {
        "coletado_em": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        **metricas_do_texto(texto),
        "_texto": texto,
    }


def _trecho(texto: str, largura: int = 180) -> str:
    """A primeira linha com substância do card — o cabeçalho do autor vem antes
    do corpo e repete em todo post, então não identifica nada."""
    linhas = [linha.strip() for linha in texto.splitlines() if len(linha.strip()) > 40]
    primeira = linhas[0] if linhas else " ".join(texto.split())
    return primeira if len(primeira) <= largura else primeira[: largura - 1].rstrip() + "…"
