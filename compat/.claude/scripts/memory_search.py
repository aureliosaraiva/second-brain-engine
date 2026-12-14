#!/usr/bin/env python3
"""Busca híbrida sobre o cofre e o vault PARA.

Fase 3 do PRD. Combina dois sinais que vivem em escalas incompatíveis:

- **vetorial** — distância L2 do sqlite-vec sobre embeddings de 384 dimensões
- **palavra-chave** — BM25 do FTS5, com `remove_diacritics 2`

Somar os dois crus dá lixo: BM25 devolve negativo em escala aberta, a
distância L2 devolve positivo perto de zero. Cada lado é normalizado por
min-max dentro do próprio pool de candidatos antes da soma ponderada
(`0.7 * vetorial + 0.3 * keyword`, ajustável por `--alpha`).

**Memória total, com peso para o perfil ativo (F3 do plano cloud, D2).** O
índice é um só, e a busca também: por padrão ela cruza as duas subárvores.
Decisão dele: no cérebro humano não existe separação entre o que se sabe do
pessoal e do trabalho. A organização por perfil continua valendo para a
**escrita** e para **desempatar**: o resultado da subárvore do perfil ativo
ganha `--peso-perfil` (1,15) no score, e a coluna `perfil` diz de onde veio.

`--so-perfil` recupera o recorte antigo (exclui a outra subárvore) como filtro
de conveniência, não como regra. `--all` continua aceito e não faz nada: a
busca já é total. Um `--path-prefix` explícito continua restringindo.

Uso:
    uv run --project .claude/scripts python .claude/scripts/memory_search.py "decisão sobre autenticação"
    ... memory_search.py "tom de resposta" --path-prefix memory/respostas
    ... memory_search.py "runbook" --path-prefix 03-Recursos --limit 5
    ... memory_search.py "orçamento" --json
    ... memory_search.py "decisão de arquitetura" --so-perfil
    ... memory_search.py "o que o Macan disse sobre o portal" --so-reunioes
    ... memory_search.py "orçamento" --sem-reunioes

Reuniões (`_normalized/reunioes/`) entram por padrão com peso 0,85 e no máximo
metade do `--limit`; a coluna `perfil` as marca como `reuniao`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

import db as dbmod
from embeddings import DEFAULT_MODEL, Embedder, silence_loguru, silence_warnings

SEM_MODELO = "nenhum"  # a mesma marca que o memory_index.py grava sem modelo

PROFILES = ("trabalho", "pessoal")
DEFAULT_ALPHA = 0.7
CANDIDATE_FLOOR = 50
CANDIDATE_FACTOR = 5

# Piso de similaridade absoluta no lado vetorial. O min-max é relativo ao pool:
# num corpus pequeno ele estica o melhor candidato para 1.00 mesmo quando o
# cosseno absoluto é medíocre, e o score passa a mentir. O piso corta a cauda
# de ruído antes da normalização; a coluna `sim` na saída mostra a força
# absoluta que o score normalizado esconde. Com o MiniLM, cos < 0.2 é ruído.
MIN_COSINE = 0.20
# Peso do perfil ativo (F3 do plano cloud). Desempata a favor da subárvore de
# quem pergunta sem esconder a outra: 1,15 só vira a ordem quando os scores já
# estão perto, que é exatamente quando o contexto de quem pergunta deve pesar.
PESO_PERFIL = 1.15
# Reuniões normalizadas (Gemini e Notion, resumo + transcrição literal) entraram
# no índice em 2026-11-23, decisão dele. São ~68 MB contra poucos MB do resto do
# cofre: sem freio, toda busca devolveria fala de reunião no topo. Duas travas:
# o peso abaixo (o que foi destilado vence o bruto quando os scores empatam) e um
# teto de metade do `--limit`, salvo `--so-reunioes`. `--sem-reunioes` exclui.
PREFIXO_REUNIOES = "_normalized/reunioes/"
PREFIXO_BRUTO = "_normalized/"
PESO_REUNIOES = 0.85

_WORD_RE = re.compile(r"\w+", re.UNICODE)

# Palavras vazias. A query vira um OR de termos, então "de" ou "que" casam com
# o corpus inteiro e afogam o sinal do BM25 — foi assim que "receita de bolo de
# cenoura" trouxe o USER.md. Lista curta e conservadora, PT e EN; termo com
# carga semântica (não, nunca, sem) fica de fora de propósito.
_STOPWORDS = frozenset("""
a ao aos as até com como da das de dela dele delas deles do dos e em entre era
eram essa esse esta este eu foi for foram há isso isto já lhe lhes mais mas me
meu minha muito na nas no nos nossa nosso num numa o os ou para pela pelas pelo
pelos por qual quando que quem se seja sem ser seu sua são também te tem tinha
um uma você às é
about an and any are as at be been but by can did do does for from had has have
how in into is it its of on or that the their then there these they this to was
were what when where which who why will with you your
""".split())


# --- Escopo -----------------------------------------------------------------


def normalize_prefix(prefix: str) -> str:
    return prefix.strip().lstrip("./").rstrip("/")


def scope_sql(
    column: str, profile: str, prefixes: list[str], cross_profiles: bool
) -> tuple[str, list]:
    """Monta o WHERE de escopo. Devolve ('' , []) quando não há restrição.

    Usa `substr(...) = ?` em vez de LIKE de propósito: `_` é curinga no LIKE
    e um dia algum diretório vai ter underscore no nome.
    """
    clauses: list[str] = []
    params: list = []

    if prefixes:
        parts = []
        for prefix in prefixes:
            parts.append(f"substr({column}, 1, ?) = ?")
            params.extend([len(prefix), prefix])
        clauses.append("(" + " OR ".join(parts) + ")")

    if not cross_profiles:
        other = "pessoal" if profile == "trabalho" else "trabalho"
        other_root = f"memory/{other}/"
        # Um --path-prefix apontado para a outra subárvore é intenção
        # explícita e vence o default do perfil.
        if not any(p.startswith(f"memory/{other}") for p in prefixes):
            clauses.append(f"substr({column}, 1, ?) <> ?")
            params.extend([len(other_root), other_root])

    if not clauses:
        return "", []
    return " AND ".join(clauses), params


def perfil_de(path: str) -> str:
    """De que subárvore veio o chunk: trabalho, pessoal, reunião ou comum."""
    if path.startswith(PREFIXO_REUNIOES):
        return "reuniao"
    if path.startswith("_normalized/releases/"):
        return "release"
    for perfil in PROFILES:
        if path.startswith(f"memory/{perfil}/"):
            return perfil
    return "comum"


def aplicar_peso_perfil(itens: list[tuple], caminhos: dict[int, str],
                        profile: str, peso: float,
                        peso_reunioes: float = 1.0) -> list[tuple]:
    """Multiplica o score do que é do perfil ativo e reordena.

    `itens` são (chunk_id, score, vetorial, keyword). Comum e outro perfil
    ficam como estão: o peso desempata, não esconde. Peso 1 é neutro.
    """
    saida = []
    for chunk_id, score, v, w in itens:
        origem = perfil_de(caminhos.get(chunk_id, ""))
        if peso != 1.0 and origem == profile:
            score *= peso
        elif origem == "reuniao":
            score *= peso_reunioes
        saida.append((chunk_id, score, v, w))
    saida.sort(key=lambda item: item[1], reverse=True)
    return saida


# --- Recuperação ------------------------------------------------------------


def vector_candidates(
    db, vector, k: int, scope: str, scope_params: list, min_cosine: float
) -> dict[int, float]:
    """Devolve chunk_id -> similaridade de cosseno, já cortada pelo piso.

    O FastEmbed entrega vetores normalizados (norma 1.0), então a distância L2
    do vec0 converte exatamente: cos = 1 - d²/2.
    """
    sql = "SELECT chunk_id, distance FROM chunks_vec WHERE embedding MATCH ? AND k = ?"
    params: list = [dbmod.serialize(vector), k]
    if scope:
        sql += f" AND chunk_id IN (SELECT id FROM chunks WHERE {scope})"
        params.extend(scope_params)
    out: dict[int, float] = {}
    for row in db.execute(sql, params):
        cosine = 1.0 - (row["distance"] ** 2) / 2.0
        if cosine >= min_cosine:
            out[row["chunk_id"]] = cosine
    return out


def fts_query(text: str) -> str:
    """Query em linguagem natural → expressão FTS5 segura.

    Tokeniza e reescreve como OR de termos citados. O AND implícito do FTS5
    exigiria todos os termos e mataria a recall; o BM25 já premia quem casa
    com mais deles. Termos de 4+ caracteres viram prefixo — morfologia do
    português (autenticação / autenticar / autenticado) sai de graça.

    Palavras vazias são descartadas antes: num OR elas casam com tudo.
    """
    tokens = [t for t in _WORD_RE.findall(text.lower()) if len(t) >= 2]
    significativos = [t for t in tokens if t not in _STOPWORDS]
    # Query feita só de palavras vazias ("o que é isso") ainda precisa buscar
    # alguma coisa — aí vale tudo que veio.
    tokens = significativos or tokens
    if not tokens:
        return ""
    parts = [f'"{t}"*' if len(t) >= 4 else f'"{t}"' for t in tokens]
    return " OR ".join(parts)


def keyword_candidates(db, query: str, k: int, scope: str, scope_params: list) -> dict[int, float]:
    expression = fts_query(query)
    if not expression:
        return {}
    sql = (
        "SELECT f.rowid AS chunk_id, bm25(chunks_fts, 1.0, 0.5) AS score "
        "FROM chunks_fts f JOIN chunks c ON c.id = f.rowid "
        "WHERE chunks_fts MATCH ?"
    )
    params: list = [expression]
    if scope:
        sql += f" AND {scope}"
        params.extend(scope_params)
    sql += " ORDER BY score LIMIT ?"
    params.append(k)
    try:
        rows = db.execute(sql, params).fetchall()
    except Exception:  # expressão degenerada — o lado vetorial cobre
        return {}
    # BM25 do SQLite é negativo e quanto menor melhor; invertido aqui.
    return {row["chunk_id"]: -row["score"] for row in rows}


def min_max(scores: dict[int, float]) -> dict[int, float]:
    """Normaliza para [0, 1]. Pool degenerado (1 item, ou empate) vira 1.0."""
    if not scores:
        return {}
    values = list(scores.values())
    low, high = min(values), max(values)
    if high - low < 1e-12:
        return {key: 1.0 for key in scores}
    return {key: (value - low) / (high - low) for key, value in scores.items()}


def limitar_reunioes(itens: list[tuple], caminhos: dict[int, str], limit: int,
                     teto: int | None) -> list[tuple]:
    """Corta em `limit`, com no máximo `teto` chunks de reunião ou release (None = sem teto)."""
    saida, n_reu = [], 0
    for item in itens:
        if len(saida) >= limit:
            break
        if perfil_de(caminhos.get(item[0], "")) in ("reuniao", "release"):
            if teto is not None and n_reu >= teto:
                continue
            n_reu += 1
        saida.append(item)
    return saida


def search(db, embedder: Embedder | None, query: str, *, limit: int, profile: str,
           prefixes: list[str], cross_profiles: bool, alpha: float,
           min_cosine: float = MIN_COSINE, peso_perfil: float = PESO_PERFIL,
           reunioes: str = "misto", peso_reunioes: float = PESO_REUNIOES) -> list[dict]:
    """`reunioes`: "misto" (padrão, com peso e teto), "sem" ou "so"."""
    if reunioes == "so":
        prefixes = [PREFIXO_REUNIOES.rstrip("/")]
        peso_reunioes, teto = 1.0, None
    else:
        teto = None if any(p.startswith(PREFIXO_REUNIOES.rstrip("/")) for p in prefixes) else max(1, limit // 2)
    scope, scope_params = scope_sql("path", profile, prefixes, cross_profiles)
    fts_scope, fts_params = scope_sql("c.path", profile, prefixes, cross_profiles)
    if reunioes == "sem":
        extra = "substr({c}, 1, ?) <> ?"
        for nome in ("scope", "fts"):
            col = "path" if nome == "scope" else "c.path"
            clausula = extra.format(c=col)
            if nome == "scope":
                scope = f"{scope} AND {clausula}" if scope else clausula
                scope_params = scope_params + [len(PREFIXO_REUNIOES), PREFIXO_REUNIOES]
            else:
                fts_scope = f"{fts_scope} AND {clausula}" if fts_scope else clausula
                fts_params = fts_params + [len(PREFIXO_REUNIOES), PREFIXO_REUNIOES]
    k = max(limit * CANDIDATE_FACTOR, CANDIDATE_FLOOR)

    # Dois pools quando a busca é mista: o material bruto (`_normalized/`, ~60 mil
    # chunks de reunião e release) e o resto do cofre (poucos milhares). Num pool só,
    # o top-k inteiro sai do bruto e a nota destilada nem entra na disputa — medido
    # em 2026-11-23: "orçamento da casa" não devolvia nenhuma nota de finanças. Cada
    # pool traz seus k candidatos; o ranking que vem depois é um só.
    pools = [(scope, scope_params, fts_scope, fts_params)]
    if reunioes == "misto" and not prefixes:
        pools = []
        for op in ("<>", "="):
            clausula = f"substr({{c}}, 1, ?) {op} ?"
            extra = [len(PREFIXO_BRUTO), PREFIXO_BRUTO]
            pools.append((
                f"{scope} AND {clausula.format(c='path')}" if scope else clausula.format(c="path"),
                scope_params + extra,
                f"{fts_scope} AND {clausula.format(c='c.path')}" if fts_scope else clausula.format(c="c.path"),
                fts_params + extra,
            ))
    vector = embedder.embed_one(query) if embedder is not None else None
    vec_raw: dict[int, float] = {}
    kw_raw: dict[int, float] = {}
    for p_scope, p_params, p_fts, p_fts_params in pools:
        if vector is not None:
            vec_raw.update(vector_candidates(db, vector, k, p_scope, p_params, min_cosine))
        kw_raw.update(keyword_candidates(db, query, k, p_fts, p_fts_params))
    if vector is None:
        # Sem modelo, só palavra-chave: o peso inteiro vai para o BM25, senão todo
        # score sairia multiplicado por 0,3 e o piso de relevância cortaria tudo.
        alpha = 0.0

    vec_norm = min_max(vec_raw)
    kw_norm = min_max(kw_raw)

    combined: list[tuple[int, float, float, float]] = []
    for chunk_id in set(vec_norm) | set(kw_norm):
        v = vec_norm.get(chunk_id, 0.0)
        w = kw_norm.get(chunk_id, 0.0)
        score = alpha * v + (1 - alpha) * w
        # Score zero é o pior candidato de ambos os pools — artefato do min-max,
        # não resultado. Devolvê-lo só enche o topo de ruído.
        if score <= 1e-9:
            continue
        combined.append((chunk_id, score, v, w))
    if not combined:
        return []
    # O peso por perfil precisa do caminho de todo candidato, não só do topo:
    # aplicado depois do corte, ele não poderia promover ninguém para dentro.
    ids = [item[0] for item in combined]
    placeholders = ",".join("?" * len(ids))
    rows = {
        row["id"]: row
        for row in db.execute(
            f"SELECT id, path, heading_path, content, chunk_index FROM chunks "
            f"WHERE id IN ({placeholders})",
            ids,
        )
    }
    caminhos = {chunk_id: row["path"] for chunk_id, row in rows.items()}
    ordenado = aplicar_peso_perfil(combined, caminhos, profile, peso_perfil, peso_reunioes)
    top = limitar_reunioes(ordenado, caminhos, limit, teto)
    results = []
    for chunk_id, score, v, w in top:
        row = rows.get(chunk_id)
        if row is None:
            continue
        results.append(
            {
                "path": row["path"],
                "perfil": perfil_de(row["path"]),
                "heading_path": row["heading_path"],
                "chunk_index": row["chunk_index"],
                "score": round(score, 4),
                "vetorial": round(v, 4),
                "keyword": round(w, 4),
                "similaridade": round(vec_raw.get(chunk_id, 0.0), 4),
                "content": row["content"],
            }
        )
    return results


# --- Saída ------------------------------------------------------------------


def snippet(text: str, width: int = 280) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= width else flat[: width - 1].rstrip() + "…"


def render(results: list[dict], show_snippet: bool) -> str:
    lines: list[str] = []
    for position, item in enumerate(results, start=1):
        title = item["path"]
        if item["heading_path"]:
            title += f" › {item['heading_path']}"
        lines.append(
            f"{position:2}. {title}  ({item['perfil']})  "
            f"[{item['score']:.3f}  vec {item['vetorial']:.2f} · kw {item['keyword']:.2f} "
            f"· sim {item['similaridade']:.2f}]"
        )
        if show_snippet:
            lines.append(f"    {snippet(item['content'])}")
            lines.append("")
    return "\n".join(lines).rstrip()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Busca híbrida (vetorial + palavra-chave) no cofre e no vault PARA."
    )
    parser.add_argument("query", help="a consulta, em linguagem natural")
    parser.add_argument("--limit", type=int, default=10, help="quantos resultados (default: 10)")
    parser.add_argument(
        "--path-prefix",
        dest="path_prefix",
        action="append",
        default=[],
        metavar="PREFIXO",
        help="restringe a um caminho (repetível): memory/respostas, 03-Recursos",
    )
    parser.add_argument(
        "--so-perfil",
        dest="so_perfil",
        action="store_true",
        help="exclui a subárvore do outro perfil (default: busca total)",
    )
    parser.add_argument(
        "--all",
        dest="all_compat",
        action="store_true",
        help="aceito por compatibilidade; a busca já é total",
    )
    parser.add_argument(
        "--peso-perfil",
        dest="peso_perfil",
        type=float,
        default=PESO_PERFIL,
        help=f"multiplicador do score para o perfil ativo (default: {PESO_PERFIL}; 1 = neutro)",
    )
    parser.add_argument(
        "--profile",
        choices=PROFILES,
        default=None,
        help="sobrescreve SECOND_BRAIN_PROFILE nesta busca",
    )
    parser.add_argument(
        "--alpha",
        type=float,
        default=DEFAULT_ALPHA,
        help=f"peso do lado vetorial (default: {DEFAULT_ALPHA})",
    )
    parser.add_argument(
        "--min-cos",
        dest="min_cosine",
        type=float,
        default=MIN_COSINE,
        help=f"piso de similaridade absoluta no lado vetorial (default: {MIN_COSINE})",
    )
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--sem-reunioes", dest="reunioes", action="store_const", const="sem",
                       help="exclui as reuniões normalizadas (Gemini e Notion)")
    grupo.add_argument("--so-reunioes", dest="reunioes", action="store_const", const="so",
                       help="busca só nas reuniões, sem peso nem teto")
    parser.set_defaults(reunioes="misto")
    parser.add_argument(
        "--peso-reunioes",
        dest="peso_reunioes",
        type=float,
        default=PESO_REUNIOES,
        help=f"multiplicador do score das reuniões na busca mista (default: {PESO_REUNIOES})",
    )
    parser.add_argument("--json", action="store_true", help="saída em JSON")
    parser.add_argument("--no-snippet", action="store_true", help="só os caminhos e os scores")
    args = parser.parse_args()

    if not 0.0 <= args.alpha <= 1.0:
        print("--alpha precisa estar entre 0 e 1", file=sys.stderr)
        return 2

    from sb_paths import profile as _perfil_ws

    profile = args.profile or _perfil_ws()
    if profile not in PROFILES:
        profile = "trabalho"
    prefixes = [normalize_prefix(p) for p in args.path_prefix]
    prefixes = [p for p in prefixes if p]

    silence_loguru()
    silence_warnings()
    try:
        db = dbmod.connect(create=False)
    except FileNotFoundError as error:
        print(error, file=sys.stderr)
        return 1

    stored_model = dbmod.get_meta(db, "embed_model")
    embedder: Embedder | None = Embedder()
    if stored_model == SEM_MODELO:
        embedder = None
    elif stored_model and stored_model != DEFAULT_MODEL:
        print(
            f"índice construído com '{stored_model}', busca usaria '{DEFAULT_MODEL}' — "
            "rode memory_index.py para reconstruir",
            file=sys.stderr,
        )
        return 1

    if embedder is not None:
        try:
            embedder.embed_one("aquecimento")
        except Exception as exc:  # o índice tem vetor, mas o modelo não carrega aqui
            print(f"! modelo indisponível ({type(exc).__name__}) — ", end="", file=sys.stderr)
            embedder = None
    if embedder is None:
        print("! busca só por palavra-chave (BM25): sem modelo de embedding, sinônimo e "
              "paráfrase não casam.", file=sys.stderr)

    results = search(
        db,
        embedder,
        args.query,
        limit=args.limit,
        profile=profile,
        prefixes=prefixes,
        cross_profiles=not args.so_perfil,
        alpha=args.alpha,
        min_cosine=args.min_cosine,
        peso_perfil=args.peso_perfil,
        reunioes=args.reunioes,
        peso_reunioes=args.peso_reunioes,
    )
    db.close()

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0

    escopo = f"só o perfil {profile}" if args.so_perfil else f"memória total, peso {args.peso_perfil:g} para {profile}"
    if prefixes:
        escopo += " · " + ", ".join(prefixes)
    escopo += {"sem": " · sem reuniões", "so": " · só reuniões"}.get(args.reunioes, f" · reuniões com peso {args.peso_reunioes:g}")
    if not results:
        print(f"nenhum resultado para {args.query!r} ({escopo})", file=sys.stderr)
        return 0
    print(f"{len(results)} resultado(s) para {args.query!r} ({escopo})\n", file=sys.stderr)
    print(render(results, show_snippet=not args.no_snippet))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
