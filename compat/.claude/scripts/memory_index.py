#!/usr/bin/env python3
"""Chunking e indexação incremental do markdown do repositório.

Fase 3 do PRD.

Escopo indexado: `memory/**` (cofre do agente), o vault PARA
(`00-Inbox` … `05-Modelos-e-Servicos`, `Templates`) e, desde 2026-11-23, as
reuniões normalizadas (`_normalized/reunioes/**`, Gemini e Notion: resumo e
transcrição literal), por decisão dele. O volume delas (~68 MB, mais que o resto
do cofre somado) é contido na **busca**, não aqui: peso e teto próprios no
`memory_search.py`. Ficam de fora `.claude/`,
`.agent/`, `.git/` e `.obsidian/` — são o agente e as ferramentas, não o
conhecimento.

Chunking: quebra nos cabeçalhos markdown, agrupa seções pequenas até ~400
tokens e janela as grandes com ~50 tokens de sobreposição. Cada chunk guarda
`path`, `heading_path`, `chunk_index` e `mtime`.

Incremental: `mtime` + `size` são o filtro barato (não abre o arquivo); o
sha256 é o desempate (`touch` num arquivo não muda o conteúdo e não deve
custar um re-embed). Arquivo que sumiu do disco sai do índice.

Uso:
    uv run --project .claude/scripts python .claude/scripts/memory_index.py
    uv run --project .claude/scripts python .claude/scripts/memory_index.py --incremental
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import db as dbmod
import embed_cache
from embeddings import DEFAULT_MODEL, Embedder, silence_loguru, silence_warnings

ROOT = dbmod.ROOT

# --- Escopo -----------------------------------------------------------------
INCLUDE_DIRS = (
    "memory",
    "00-Inbox",
    "01-Projetos",
    "02-Areas",
    "03-Recursos",
    "04-Arquivo",
    "05-Modelos-e-Servicos",
    "Templates",
    "_normalized/reunioes",
    "_normalized/releases",
)
EXCLUDE_PARTS = {".claude", ".agent", ".git", ".obsidian", "node_modules", ".venv"}

# --- Chunking ---------------------------------------------------------------
# Não há tokenizer aqui de propósito: carregar o do modelo só para medir
# tamanho custa mais do que a imprecisão da estimativa. 3.5 chars/token é a
# média observada em PT-BR com acento (o inglês fica perto de 4).
CHARS_PER_TOKEN = 3.5
TARGET_TOKENS = 400
OVERLAP_TOKENS = 50
TARGET_CHARS = int(TARGET_TOKENS * CHARS_PER_TOKEN)
OVERLAP_CHARS = int(OVERLAP_TOKENS * CHARS_PER_TOKEN)
MIN_CHUNK_CHARS = 24

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


def iter_markdown(root: Path) -> list[Path]:
    """Todos os .md dentro do escopo, em ordem estável."""
    found: list[Path] = []
    for name in INCLUDE_DIRS:
        base = root / name
        if not base.is_dir():
            continue
        for path in base.rglob("*.md"):
            if EXCLUDE_PARTS & set(path.relative_to(root).parts):
                continue
            if path.is_file():
                found.append(path)
    return sorted(found)


def split_frontmatter(text: str) -> tuple[str, str]:
    """Separa o frontmatter YAML do corpo.

    O frontmatter fica no índice — `type`, `status` e `tags` têm valor em
    português e são exatamente o que alguém busca em `reunioes/`.
    """
    if not text.startswith("---"):
        return "", text
    end = text.find("\n---", 3)
    if end == -1:
        return "", text
    head = text[3:end].strip()
    body = text[end + 4 :].lstrip("\n")
    return head, body


def split_sections(body: str) -> list[tuple[str, str]]:
    """Quebra o corpo em (heading_path, texto), respeitando blocos de código."""
    sections: list[tuple[str, str]] = []
    stack: list[str] = []
    buf: list[str] = []
    current = ""
    in_fence = False

    def flush() -> None:
        text = "\n".join(buf).strip()
        if text:
            sections.append((current, text))
        buf.clear()

    for line in body.splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            buf.append(line)
            continue
        match = None if in_fence else _HEADING_RE.match(line)
        if match:
            flush()
            level = len(match.group(1))
            title = match.group(2).strip()
            del stack[level - 1 :]
            while len(stack) < level - 1:
                stack.append("")
            stack.append(title)
            current = " › ".join(part for part in stack if part)
        else:
            buf.append(line)
    flush()
    return sections


def window(text: str, size: int = TARGET_CHARS, overlap: int = OVERLAP_CHARS) -> list[str]:
    """Janela um texto grande, cortando em parágrafo quando dá."""
    if len(text) <= size:
        return [text]
    pieces: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            # Prefere quebrar num parágrafo dentro do último terço da janela.
            cut = text.rfind("\n\n", start + int(size * 0.6), end)
            if cut == -1:
                cut = text.rfind("\n", start + int(size * 0.6), end)
            if cut != -1:
                end = cut
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return pieces


def chunk_document(text: str) -> list[tuple[str, str]]:
    """Documento → lista de (heading_path, conteúdo).

    Seções pequenas são agrupadas até o alvo — um arquivo com quinze `##` de
    duas linhas cada não deve virar quinze vetores quase vazios. Seções
    grandes são janeladas com sobreposição.
    """
    front, body = split_frontmatter(text)
    sections = split_sections(body)
    if front:
        sections.insert(0, ("frontmatter", front))

    chunks: list[tuple[str, str]] = []
    group: list[tuple[str, str]] = []
    group_len = 0

    def flush_group() -> None:
        nonlocal group, group_len
        if not group:
            return
        # O frontmatter costuma ser agrupado com a primeira seção de verdade;
        # rotular o chunk como "frontmatter" esconderia o título do documento.
        heading = next(
            (h for h, _ in group if h and h != "frontmatter"), group[0][0]
        )
        content = "\n\n".join(part for _, part in group).strip()
        if len(content) >= MIN_CHUNK_CHARS:
            chunks.append((heading, content))
        group = []
        group_len = 0

    for heading, content in sections:
        if len(content) > TARGET_CHARS:
            flush_group()
            for piece in window(content):
                if len(piece) >= MIN_CHUNK_CHARS:
                    chunks.append((heading, piece))
            continue
        if group_len + len(content) > TARGET_CHARS:
            flush_group()
        group.append((heading, content))
        group_len += len(content) + 2
    flush_group()
    return chunks


def embed_text(rel_path: str, heading_path: str, content: str) -> str:
    """Texto que vai para o modelo — com o caminho e o cabeçalho como contexto.

    O conteúdo cru sozinho perde a âncora: um chunk de `memory/respostas/` e
    um de `03-Recursos/` falando do mesmo assunto ficam indistinguíveis no
    espaço vetorial. O prefixo resolve isso de graça.
    """
    prefix = rel_path if not heading_path else f"{rel_path} › {heading_path}"
    return f"{prefix}\n\n{content}"


def file_hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def delete_file(db, rel_path: str) -> None:
    """Remove um arquivo das quatro tabelas. Virtual table não tem cascade."""
    ids = [row[0] for row in db.execute("SELECT id FROM chunks WHERE path = ?", (rel_path,))]
    for chunk_id in ids:
        db.execute("DELETE FROM chunks_fts WHERE rowid = ?", (chunk_id,))
        db.execute("DELETE FROM chunks_vec WHERE chunk_id = ?", (chunk_id,))
    db.execute("DELETE FROM chunks WHERE path = ?", (rel_path,))
    db.execute("DELETE FROM files WHERE path = ?", (rel_path,))


def index_file(db, embedder: Embedder, rel_path: str, text: str, stat, digest: str,
               cache: "embed_cache.Cache | None" = None) -> int:
    """Reindexa um arquivo do zero. Chamador cuida do commit."""
    delete_file(db, rel_path)
    chunks = chunk_document(text)
    if not chunks:
        db.execute(
            "INSERT INTO files(path, mtime, size, hash, n_chunks, indexed_at) "
            "VALUES (?, ?, ?, ?, 0, ?)",
            (rel_path, stat.st_mtime, stat.st_size, digest, _now()),
        )
        return 0

    # Sem modelo (`embedder is None`), o arquivo entra só no FTS5: a busca degrada para
    # palavra-chave, declarada, em vez de o índice inteiro não existir.
    if embedder is not None:
        textos = [embed_text(rel_path, h, c) for h, c in chunks]
        grupo = embed_cache.grupo_de(rel_path) if cache is not None else None
        vectors = [cache.buscar(grupo, t) if grupo else None for t in textos]
        faltam = [i for i, v in enumerate(vectors) if v is None]
        if faltam:
            novos = embedder.embed([textos[i] for i in faltam])
            for i, v in zip(faltam, novos):
                vectors[i] = v
                if grupo:
                    cache.guardar(grupo, textos[i], v)
    else:
        vectors = [None] * len(chunks)
    for index, ((heading, content), vector) in enumerate(zip(chunks, vectors)):
        cursor = db.execute(
            "INSERT INTO chunks(path, chunk_index, heading_path, content, mtime) "
            "VALUES (?, ?, ?, ?, ?)",
            (rel_path, index, heading, content, stat.st_mtime),
        )
        chunk_id = cursor.lastrowid
        db.execute(
            "INSERT INTO chunks_fts(rowid, content, heading_path) VALUES (?, ?, ?)",
            (chunk_id, content, heading),
        )
        if vector is not None:
            db.execute(
                "INSERT INTO chunks_vec(chunk_id, embedding) VALUES (?, ?)",
                (chunk_id, dbmod.serialize(vector)),
            )
    db.execute(
        "INSERT INTO files(path, mtime, size, hash, n_chunks, indexed_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (rel_path, stat.st_mtime, stat.st_size, digest, len(chunks), _now()),
    )
    return len(chunks)


SEM_MODELO = "nenhum"


def carregar_embedder() -> Embedder | None:
    """O modelo, ou `None` se ele não carrega — com aviso, nunca em silêncio.

    Na sessão cloud o proxy do environment nega o `huggingface.co` (403, medido em
    2026-10-31 e 2026-11-01), e o modelo de ~220 MB não baixa. Antes disto o índice
    simplesmente não existia ali, e toda busca do ciclo morria. Agora ele sobe só com
    o FTS5, marcado `embed_model = nenhum`: quando o modelo voltar a carregar, a
    diferença de marca força o rebuild completo, pelo mesmo mecanismo da troca de
    modelo.
    """
    embedder = Embedder()
    try:
        embedder.embed_one("aquecimento")
    except Exception as exc:  # rede, proxy, cache corrompido — todos dão no mesmo
        print(
            f"! modelo de embedding indisponível ({type(exc).__name__}: {str(exc)[:120]}).\n"
            "  Índice só por palavra-chave (BM25). Na cloud, libere huggingface.co na\n"
            "  política de rede do environment ou aqueça o cache no setup script.",
            file=sys.stderr,
        )
        return None
    return embedder


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run(incremental: bool, quiet: bool) -> int:
    started = time.monotonic()
    silence_loguru()
    silence_warnings()
    db = dbmod.connect()

    # Trocar de modelo invalida todo vetor gravado — não dá para comparar
    # espaços diferentes. Nesse caso o incremental vira full, calado.
    embedder = carregar_embedder()
    modelo = DEFAULT_MODEL if embedder is not None else SEM_MODELO
    cache = embed_cache.Cache(DEFAULT_MODEL) if embedder is not None else None

    stored_model = dbmod.get_meta(db, "embed_model")
    if stored_model is not None and stored_model != modelo:
        incremental = False

    if not incremental:
        dbmod.drop_all(db)
        dbmod.ensure_schema(db)

    known = {
        row["path"]: row
        for row in db.execute("SELECT path, mtime, size, hash FROM files")
    }

    files = iter_markdown(ROOT)
    on_disk: set[str] = set()
    indexed = skipped = total_chunks = 0

    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        on_disk.add(rel)
        stat = path.stat()
        previous = known.get(rel)
        if previous and previous["mtime"] == stat.st_mtime and previous["size"] == stat.st_size:
            skipped += 1
            continue

        raw = path.read_bytes()
        digest = file_hash(raw)
        if previous and previous["hash"] == digest:
            # Só o mtime mudou (`touch`, checkout). Atualiza o carimbo e segue.
            db.execute("UPDATE files SET mtime = ? WHERE path = ?", (stat.st_mtime, rel))
            skipped += 1
            continue

        text = raw.decode("utf-8", errors="replace")
        total_chunks += index_file(db, embedder, rel, text, stat, digest, cache)
        indexed += 1
        if not quiet:
            print(f"  indexado  {rel}", file=sys.stderr)

    removed = 0
    for rel in sorted(set(known) - on_disk):
        delete_file(db, rel)
        removed += 1
        if not quiet:
            print(f"  removido  {rel}", file=sys.stderr)

    gravados = cache.gravar(podar=not incremental) if cache is not None else 0
    if cache is not None:
        print(f"cache de embeddings: {cache.acertos} reaproveitado(s), {cache.faltas} calculado(s), "
              f"{gravados} arquivo(s) gravado(s) em state/embeddings/", file=sys.stderr)
    dbmod.set_meta(db, "embed_model", modelo)
    dbmod.set_meta(db, "embed_dim", str(dbmod.EMBED_DIM))
    dbmod.set_meta(db, "indexed_at", _now())
    db.commit()

    counts = dbmod.stats(db)
    elapsed = time.monotonic() - started
    modo = "incremental" if incremental else "full"
    print(
        f"{modo}: {indexed} arquivo(s) indexado(s), {skipped} inalterado(s), "
        f"{removed} removido(s), {total_chunks} chunk(s) novo(s) "
        f"em {elapsed:.1f}s",
        file=sys.stderr,
    )
    print(
        f"índice: {counts['arquivos']} arquivos · {counts['chunks']} chunks · "
        f"{counts['vetores']} vetores · {dbmod.DB_PATH.relative_to(ROOT) if dbmod.DB_PATH.is_relative_to(ROOT) else dbmod.DB_PATH}",
        file=sys.stderr,
    )
    db.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Indexa o markdown do cofre e do vault PARA para busca híbrida."
    )
    parser.add_argument(
        "--incremental",
        action="store_true",
        help="reindexa só o que mudou (default: rebuild completo)",
    )
    parser.add_argument("--quiet", action="store_true", help="omite a lista arquivo a arquivo")
    args = parser.parse_args()
    return run(incremental=args.incremental, quiet=args.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
