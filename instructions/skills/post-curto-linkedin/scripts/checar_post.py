#!/usr/bin/env python3
"""Verifica um rascunho de post curto para o LinkedIn.

Uso:
    python3 checar_post.py post.txt
    cat post.txt | python3 checar_post.py -

Saída: contagem de caracteres, prévia do que aparece antes do "ver mais",
ERROS (corrigir antes de entregar) e AVISOS (avaliar).
"""
import re
import sys
import unicodedata

LIMITE_POST = 3000
CORTE_MOBILE = 140
CORTE_DESKTOP = 210
FAIXA_CURTO = (500, 1300)
MAX_HASHTAGS = 3
MAX_EMOJIS = 3
MAX_PARAGRAFO = 280

CLICHES_ABERTURA = [
    "estou muito feliz", "estou feliz em", "tenho o prazer", "é com grande",
    "hoje quero compartilhar", "quero compartilhar", "você sabia que",
    "pare tudo", "atenção:", "olá, rede", "olá rede", "bom dia, rede",
    "fala, pessoal", "alerta de",
]
CLICHES_GERAIS = [
    "no cenário atual", "vale ressaltar", "vale a pena ressaltar",
    "em um mundo cada vez mais", "num mundo cada vez mais", "mergulhar fundo",
    "mergulho profundo", "game changer", "divisor de águas", "jornada incrível",
    "fora da caixa", "sinergia", "comente sim", "comenta sim", "marque alguém",
    "marque um amigo", "concordam?", "o que acham?", "o que vocês acham?",
    "isso muda tudo", "ninguém está falando sobre", "é importante notar",
    "em resumo,", "em suma,", "sem mais delongas",
    # enchimento corporativo e hype vago
    "gostaríamos de informar", "conforme conversamos anteriormente",
    "é com grande satisfação", "venho por meio desta",
    "clique para se transformar", "desbloqueie seu potencial", "revolucionário",
]

# Linguagem que exclui ou presume conhecimento
EXCLUDENTES = [
    "os caras", "guys", "manpower", "homem-hora",
    "é óbvio", "obviamente", "todo mundo sabe", "como todos sabem",
]


def e_emoji(ch):
    cp = ord(ch)
    return (
        0x1F300 <= cp <= 0x1FAFF
        or 0x2600 <= cp <= 0x27BF
        or 0x1F000 <= cp <= 0x1F2FF
    )


def e_unicode_estilizado(ch):
    # Mathematical Alphanumeric Symbols (negrito/itálico "falsos")
    return 0x1D400 <= ord(ch) <= 0x1D7FF


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    origem = sys.argv[1]
    texto = sys.stdin.read() if origem == "-" else open(origem, encoding="utf-8").read()
    texto = unicodedata.normalize("NFC", texto).rstrip("\n")

    erros, avisos = [], []
    total = len(texto)

    # Prévia do corte
    linhas = texto.split("\n")
    print("=" * 60)
    print(f"Caracteres: {total}  (limite {LIMITE_POST}; faixa curta {FAIXA_CURTO[0]}–{FAIXA_CURTO[1]})")
    print(f"Palavras:   {len(texto.split())}")
    print("-" * 60)
    print(f"Antes do 'ver mais' no celular (~{CORTE_MOBILE}):")
    print("  " + texto[:CORTE_MOBILE].replace("\n", " ⏎ ") + " …")
    print(f"Antes do 'ver mais' no desktop (~{CORTE_DESKTOP}):")
    print("  " + texto[:CORTE_DESKTOP].replace("\n", " ⏎ ") + " …")
    print("(O corte real também depende do número de linhas: ~3 linhas visíveis.)")
    print("-" * 60)

    # Limites
    if total > LIMITE_POST:
        erros.append(f"Passou do limite de {LIMITE_POST} caracteres ({total}).")
    if total < FAIXA_CURTO[0]:
        avisos.append(f"Abaixo de {FAIXA_CURTO[0]} caracteres: pode ficar raso demais.")
    elif total > FAIXA_CURTO[1]:
        avisos.append(f"Acima de {FAIXA_CURTO[1]} caracteres: não é mais 'curto'. Corte ou assuma post médio.")

    # Abertura
    if texto[:1] in ("\n", " "):
        erros.append("O post começa com espaço ou linha em branco: desperdiça o gancho.")
    primeira = next((l.strip() for l in linhas if l.strip()), "")
    if len(primeira) > CORTE_MOBILE:
        avisos.append(f"A primeira linha tem {len(primeira)} caracteres; o gancho pode ser cortado no celular.")
    for c in CLICHES_ABERTURA:
        if primeira.lower().startswith(c) or c in primeira.lower()[:60]:
            erros.append(f"Abertura-clichê no gancho: \"{c}\".")

    # Markdown e Unicode estilizado
    if re.search(r"\*\*[^*]+\*\*|__[^_]+__", texto):
        erros.append("Markdown de negrito (**texto**) não renderiza no LinkedIn.")
    if re.search(r"^\s*#{1,6}\s", texto, re.M):
        erros.append("Heading Markdown (# Título) não renderiza no LinkedIn.")
    if re.search(r"\[[^\]]+\]\([^)]+\)", texto):
        erros.append("Link Markdown [texto](url) não renderiza no LinkedIn.")
    if "`" in texto:
        avisos.append("Crase de código (`) aparece literal no LinkedIn.")
    travessoes = texto.count("—")
    if travessoes:
        erros.append(f"{travessoes} travessão(ões) (—): ninguém usa isso no dia a dia. Troque por vírgula, dois-pontos, ponto final ou quebra de linha.")
    estilizados = sum(1 for ch in texto if e_unicode_estilizado(ch))
    if estilizados:
        erros.append(f"{estilizados} caractere(s) de negrito/itálico Unicode: prejudica leitor de tela e busca.")

    # Hashtags, emojis, links
    hashtags = re.findall(r"(?<!\w)#\w+", texto)
    if len(hashtags) > MAX_HASHTAGS:
        avisos.append(f"{len(hashtags)} hashtags; use no máximo {MAX_HASHTAGS}.")
    emojis = sum(1 for ch in texto if e_emoji(ch))
    if emojis > MAX_EMOJIS:
        avisos.append(f"{emojis} emojis; o padrão desta skill é no máximo {MAX_EMOJIS}.")
    if re.search(r"https?://", texto):
        avisos.append("Link no corpo do post. Prática comum: mover pro primeiro comentário (não é regra oficial).")

    # Parágrafos e ritmo
    paragrafos = [p for p in re.split(r"\n\s*\n", texto) if p.strip()]
    for i, p in enumerate(paragrafos, 1):
        if len(p) > MAX_PARAGRAFO and not re.match(r"^\s*(→|•|-|\d+\.)", p):
            avisos.append(f"Parágrafo {i} tem {len(p)} caracteres; no celular vira parede. Quebre.")
    uma_palavra = sum(1 for l in linhas if len(l.split()) == 1 and not l.strip().startswith("#"))
    if uma_palavra > 3:
        avisos.append(f"{uma_palavra} linhas com uma palavra só: cuidado com 'broetry'.")

    # Clichês gerais
    baixo = texto.lower()
    achados = [c for c in CLICHES_GERAIS if c in baixo]
    if achados:
        avisos.append("Clichês/isca de engajamento: " + ", ".join(f'"{c}"' for c in achados))

    # Linguagem excludente ou que presume conhecimento
    excl = [c for c in EXCLUDENTES if c in baixo]
    if excl:
        avisos.append("Linguagem excludente ou que presume conhecimento: " + ", ".join(f'"{c}"' for c in excl))

    # Emoji carregando sentido sozinho
    for l in linhas:
        se = l.strip()
        if se and all(e_emoji(ch) or ch.isspace() for ch in se):
            avisos.append(f"Linha só com emoji (\"{se}\"): emoji não deve carregar sentido sozinho.")
            break

    # Números (recibos)
    if not re.search(r"\d", texto):
        avisos.append("Nenhum número no post. Tem algum dado concreto pra usar como recibo?")

    for titulo, itens in (("ERROS", erros), ("AVISOS", avisos)):
        print(f"{titulo} ({len(itens)}):")
        for it in itens:
            print(f"  - {it}")
    print("=" * 60)
    print("Obs.: emojis e alguns símbolos podem contar como 2 caracteres no editor do LinkedIn.")
    sys.exit(1 if erros else 0)


if __name__ == "__main__":
    main()
