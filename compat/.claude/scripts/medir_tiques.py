#!/usr/bin/env python3
"""Conta os tiques da skill `humanizer` que dá para medir por regex, em PT-BR.

Serve para **calibrar** a `humanizer` contra o que ele de fato escreve, em vez de
aplicá-la por fé. A regra de precedência está em
`.claude/skills/criacao-de-conteudo/references/revisao.md`, seção *3a-bis*.

Dois corpora, e a distinção é o ponto:

- `memory/respostas/` é **o que ele escreveu** — é a amostra que, pela própria regra
  da `humanizer`, sobrepõe os padrões dela;
- `memory/conteudo/` é **rascunho do agente**. Medir a `humanizer` aqui mede o agente.

## O que só medir o corpo certo resolve

A primeira versão disto mediu o arquivo inteiro e concluiu que o agente usava
travessão 13× mais que ele. Estava medindo as **notas de produção** — prosa interna
que ninguém publica, e que num post ocupa mais espaço que o post. Medindo só o bloco
publicável, os três posts têm **zero** travessão.

A segunda versão contou travessão dentro de **comentário HTML de legenda de tabela**
(`<!-- tabela: Tabela 2 — … -->`). No artigo, 23 viraram 16 ao tirar comentário,
bloco de código e linha de tabela.

Número certo sobre o corpo errado continua sendo número errado. Daí `publicavel()`
existir antes de qualquer contagem.

    uv run --project .claude/scripts python .claude/scripts/medir_tiques.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from sb_paths import vault_root  # noqa: E402

RAIZ = vault_root()

# Heurísticas declaradas como tal: o número ordena o trabalho, não fecha questão.
HYPE = [
    "revolucionário", "revolucionaria", "game changer", "divisor de águas",
    "transforma completamente", "muda tudo", "o futuro é agora", "insano",
    "simplesmente", "incrível", "poderoso", "robusto", "perfeitamente",
    "extremamente", "verdadeiramente", "crucial",
]
AUTORIDADE = [
    "estudos mostram", "especialistas dizem", "pesquisas indicam",
    "é sabido que", "todos sabem", "está comprovado", "a literatura mostra",
]
QUALIFICADORES = [
    r"\bpode\s+talvez\b", r"\bgeralmente\s+costuma\b", r"\btalvez\s+possa\b",
    r"\bpotencialmente\s+pode\b",
]


def publicavel(texto: str) -> str:
    """Só o que sai para o leitor.

    Post: o primeiro bloco ```text — é o corpo publicável, e o resto do arquivo é
    nota de produção, primeiro comentário e gancho alternativo.
    Artigo: tudo até `## Notas de produção`.
    """
    blocos = re.findall(r"```text\n(.*?)```", texto, flags=re.S)
    if blocos:
        return blocos[0]
    return re.split(r"^##\s+Notas de produção", texto, flags=re.M)[0]


def prosa(texto: str) -> str:
    """Tira tudo que não é frase escrita por alguém."""
    t = re.sub(r"\A---\n.*?\n---\n", "", texto, flags=re.S)   # frontmatter
    t = re.sub(r"<!--.*?-->", " ", t, flags=re.S)             # legenda de tabela
    t = re.sub(r"```.*?```", " ", t, flags=re.S)              # bloco de código
    t = re.sub(r"`[^`]+`", " ", t)                            # código inline
    t = re.sub(r"\]\([^)]+\)", "]", t)                        # alvo do link
    t = re.sub(r"https?://\S+", " ", t)
    return "\n".join(l for l in t.splitlines() if not l.strip().startswith("|"))


def frases(texto: str) -> list[str]:
    return [f.strip() for f in re.split(r"(?<=[.!?])\s+", texto) if f.strip()]


def medir(texto: str, *, ja_isolado: bool = False) -> dict:
    t = prosa(texto if ja_isolado else publicavel(texto))
    fs = frases(t)
    ps = [p.strip() for p in re.split(r"\n\s*\n", t) if p.strip()]
    palavras = len(t.split())
    baixo = t.lower()

    aberturas = [f.split()[0].lower().strip(".,;:") for f in fs if f.split()]
    seq = maior = 1
    for a, b in zip(aberturas, aberturas[1:]):
        seq = seq + 1 if a == b else 1
        maior = max(maior, seq)

    return {
        "palavras": palavras,
        "frases": len(fs),
        # §8 — travessão como conector. O hífen simples fica de fora: é composição.
        "§8 travessão": len(re.findall(r"[—–]", t)),
        # §1 — "não é X, é Y" e as variantes de correção de enquadramento.
        "§1 não-X-mas-Y": len(re.findall(
            r"\bnão\s+é\b[^.;]{1,80},\s*é\b"
            r"|[^.;]{3,60},\s+não\s+[a-zà-ú]+[.;]"
            r"|\bnão\s+[^.;]{1,60},\s+mas\s+", baixo)),
        # §2 — parágrafo de uma frase curta, sem ser título nem bullet.
        "§2 frase curta solta": sum(
            1 for p in ps
            if not p.startswith(("#", "-", "*", ">", "|", "→"))
            and len(frases(p)) == 1 and len(p.split()) <= 12),
        # §6 — série de três. Heurística: duas vírgulas e um " e " na mesma frase.
        "§6 tríade (heur.)": sum(
            1 for f in fs if f.count(",") == 2 and re.search(r",\s+[^,]+\s+e\s+", f)),
        "§7 abertura repetida (seq)": maior,
        "§13/16 hype (heur.)": sum(baixo.count(h) for h in HYPE),
        "§17 autoridade emprestada": sum(baixo.count(a) for a in AUTORIDADE),
        "§9 qualificador empilhado": sum(len(re.findall(q, baixo)) for q in QUALIFICADORES),
        "rótulo em negrito": len(re.findall(r"^\s*[-*]\s+\*\*[^*]+\*\*\s*[:—–-]", t, flags=re.M)),
    }


def agregar(arquivos: list[Path]) -> dict:
    total: dict = {}
    for f in arquivos:
        for k, v in medir(f.read_text(encoding="utf-8")).items():
            total[k] = max(total.get(k, 1), v) if k.startswith("§7") else total.get(k, 0) + v
    return total


def mostrar(nome: str, d: dict) -> None:
    p = d["palavras"] or 1
    print(f"\n### {nome}")
    print(f"    {d['palavras']} palavras de prosa publicável, {d['frases']} frases")
    print(f"    {'padrão':<30} {'bruto':>6} {'/1k':>8}")
    print("    " + "-" * 46)
    for k, v in d.items():
        if k in ("palavras", "frases"):
            continue
        escala = "seq" if k.startswith("§7") else f"{v / p * 1000:.1f}"
        print(f"    {k:<30} {v:>6} {escala:>8}")


if __name__ == "__main__":
    grupos = [
        ("CORPUS DELE — memory/respostas (o que ele escreveu)",
         sorted((RAIZ / "memory/respostas").glob("*.md"))),
        ("RASCUNHO DO AGENTE — posts", sorted((RAIZ / "memory/conteudo/posts").glob("*.md"))),
        ("RASCUNHO DO AGENTE — artigos", sorted((RAIZ / "memory/conteudo/artigos").glob("*.md"))),
    ]
    vazios = [n for n, fs in grupos if not fs]
    for nome, arquivos in grupos:
        if arquivos:
            mostrar(nome, agregar(arquivos))
    if vazios:
        print("\n(sem arquivo em: " + ", ".join(vazios) + ")")

    print("\n\n=== por arquivo ===")
    for _, arquivos in grupos[1:]:
        for f in arquivos:
            d = medir(f.read_text(encoding="utf-8"))
            marcas = " ".join(f"{k.split()[0]}={v}" for k, v in d.items()
                              if k not in ("palavras", "frases") and v and not k.startswith("§7"))
            print(f"{f.name:<48} {d['palavras']:>5}w  {marcas or '—'}")
    sys.exit(0)
