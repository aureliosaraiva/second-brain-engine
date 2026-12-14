"""Conexão SQLite, schema e carga da extensão sqlite-vec.

Fase 3 do PRD. Um banco único em `.claude/data/memory.db` (gitignored) guarda
todo o markdown do repositório — cofre do agente e vault PARA — em três
tabelas que trabalham juntas:

- `chunks`      — texto e metadados, a fonte da verdade
- `chunks_fts`  — índice de palavra-chave (FTS5)
- `chunks_vec`  — índice vetorial (sqlite-vec, float[384])

`chunks_fts.rowid` e `chunks_vec.chunk_id` são sempre iguais a `chunks.id`.
As tabelas virtuais não participam de foreign key: quem apaga de `chunks`
apaga das outras três na mesma transação (ver `delete_file` em memory_index).

Nota sobre o tokenizer: `unicode61` puro NÃO serve para português — sem
`remove_diacritics 2` a busca por "decisao" não casa com "decisão" e metade
das consultas em PT falha em silêncio. A opção fica gravada na criação da
tabela virtual, então mudá-la exige rebuild; por isso SCHEMA_VERSION.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import sqlite_vec

# Raiz do repositório: .claude/scripts/db.py -> sobe dois níveis.
from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
DB_PATH = ROOT / ".claude" / "data" / "memory.db"

EMBED_DIM = 384
SCHEMA_VERSION = 1

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- Um registro por arquivo indexado. `hash` é o sha256 do conteúdo; `mtime` e
-- `size` são o atalho barato do modo incremental (só lê o arquivo quando um
-- dos dois muda).
CREATE TABLE IF NOT EXISTS files (
  path       TEXT PRIMARY KEY,
  mtime      REAL    NOT NULL,
  size       INTEGER NOT NULL,
  hash       TEXT    NOT NULL,
  n_chunks   INTEGER NOT NULL DEFAULT 0,
  indexed_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
  id           INTEGER PRIMARY KEY,
  path         TEXT    NOT NULL,
  chunk_index  INTEGER NOT NULL,
  heading_path TEXT    NOT NULL DEFAULT '',
  content      TEXT    NOT NULL,
  mtime        REAL    NOT NULL,
  UNIQUE (path, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_chunks_path ON chunks(path);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  content,
  heading_path,
  tokenize = "unicode61 remove_diacritics 2"
);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0(
  chunk_id  INTEGER PRIMARY KEY,
  embedding float[{EMBED_DIM}]
);
"""


def connect(path: Path | str | None = None, *, create: bool = True) -> sqlite3.Connection:
    """Abre o banco com a extensão sqlite-vec carregada e o schema garantido."""
    db_path = Path(path) if path is not None else DB_PATH
    if create:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    elif not db_path.exists():
        raise FileNotFoundError(
            f"índice não encontrado em {db_path} — rode memory_index.py primeiro"
        )

    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)

    db.execute("PRAGMA journal_mode = WAL")
    db.execute("PRAGMA synchronous = NORMAL")

    if create:
        ensure_schema(db)
    return db


def ensure_schema(db: sqlite3.Connection) -> None:
    """Cria o schema, ou o derruba e recria quando a versão gravada é antiga.

    As tabelas virtuais congelam suas opções na criação (o tokenizer do FTS5,
    a dimensão do vec0). `CREATE ... IF NOT EXISTS` manteria em silêncio uma
    tabela criada com opções velhas — daí a checagem de versão explícita.
    """
    db.executescript(_SCHEMA)
    current = get_meta(db, "schema_version")
    if current is not None and int(current) != SCHEMA_VERSION:
        drop_all(db)
        db.executescript(_SCHEMA)
    set_meta(db, "schema_version", str(SCHEMA_VERSION))
    db.commit()


def drop_all(db: sqlite3.Connection) -> None:
    """Zera o índice inteiro, preservando a tabela `meta`."""
    for table in ("chunks_vec", "chunks_fts", "chunks", "files"):
        db.execute(f"DROP TABLE IF EXISTS {table}")
    db.commit()


def get_meta(db: sqlite3.Connection, key: str) -> str | None:
    row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(db: sqlite3.Connection, key: str, value: str) -> None:
    db.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def serialize(vector) -> bytes:
    """Empacota um vetor no formato binário que o vec0 espera."""
    return sqlite_vec.serialize_float32(list(map(float, vector)))


def stats(db: sqlite3.Connection) -> dict[str, int]:
    return {
        "arquivos": db.execute("SELECT count(*) FROM files").fetchone()[0],
        "chunks": db.execute("SELECT count(*) FROM chunks").fetchone()[0],
        "vetores": db.execute("SELECT count(*) FROM chunks_vec").fetchone()[0],
    }
