#!/usr/bin/env python3
"""Ingestão da camada `_raw/` — o único caminho de entrada de dado bruto.

Três coisas acontecem aqui e nenhuma delas é copiar arquivo:

1. **Hash antes de mover.** O `sha256` é a chave de deduplicação. Banco reenvia
   e-mail de fatura, e sem isto o mês inteiro entra duas vezes em silêncio.
2. **Destino derivado, não escolhido.** O caminho sai do tipo + fonte + período.
   Deixar o humano escolher a pasta produz `financas/cartao/` e
   `financas/cartao-xyz/` convivendo, e a busca acha metade.
3. **Manifest append-only.** Cada linha é um evento (`ingestao` | `destilacao`),
   nunca uma reescrita. O estado é derivado por replay — assim o histórico
   mostra que uma nota foi regravada, em vez de esconder.

Sem rede, sem credencial. Só disco.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
RAW = ROOT / "_raw"
INBOX = RAW / "_inbox"
MANIFEST = RAW / "manifest.ndjson"

# Tipo → subárvore. É o que impede o mesmo tipo de documento de aparecer em
# dois lugares dependendo de quem ingeriu.
TIPOS = {
    "fatura-cartao": "financas",
    "extrato-conta": "financas",
    "comprovante": "financas",
    "ticket-compra": "financas",
    "transcricao-reuniao": "reunioes",
    "ata-reuniao": "reunioes",
    "documento": "documentos",
    "outro": "documentos",
}

IGNORAR = {".gitkeep", "manifest.ndjson", "README.md", ".DS_Store"}


# --- utilidades ---------------------------------------------------------------


def agora_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def slugify(texto: str) -> str:
    """Kebab-case sem acento — a convenção de nome de arquivo do vault."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", sem_acento.lower())).strip("-")


def sha256_de(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as fh:
        for bloco in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def eventos() -> list[dict]:
    if not MANIFEST.exists():
        return []
    linhas = []
    for numero, linha in enumerate(MANIFEST.read_text().splitlines(), 1):
        linha = linha.strip()
        if not linha:
            continue
        try:
            linhas.append(json.loads(linha))
        except json.JSONDecodeError as erro:
            raise SystemExit(f"manifest.ndjson linha {numero} corrompida: {erro}")
    return linhas


def estado() -> dict[str, dict]:
    """Replay dos eventos → um registro por documento."""
    docs: dict[str, dict] = {}
    for evento in eventos():
        tipo_evento = evento.get("evento", "ingestao")
        ident = evento.get("id")
        if tipo_evento == "ingestao":
            docs[ident] = dict(evento, destilado=False, nota=None)
        elif tipo_evento == "destilacao" and ident in docs:
            docs[ident].update(destilado=True, nota=evento.get("nota"),
                               destilado_em=evento.get("em"))
        elif tipo_evento == "anulacao":
            # Compensação, não borracha. Um registro gravado por engano é um
            # evento que aconteceu de verdade, e apagar a linha faz o manifest
            # mentir sobre a própria história — foi assim que um documento
            # duplicado quase virou "nunca existiu". A anulação tira o id do
            # estado e deixa as duas linhas no log, que continua sendo replay.
            docs.pop(ident, None)
    return docs


def registrar(evento: dict) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(evento, ensure_ascii=False, sort_keys=True) + "\n")


def rel(caminho: Path) -> str:
    """Caminho lógico relativo ao vault.

    `_raw/` pode ser um link para o volume privado do workspace: nesse caso o
    caminho resolvido sai do vault, e o que identifica o documento continua
    sendo o caminho lógico (`_raw/...`), sem seguir o link.
    """
    try:
        return caminho.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return Path(os.path.abspath(caminho)).relative_to(ROOT).as_posix()


# --- add ----------------------------------------------------------------------


def destino_de(tipo: str, fonte: str, periodo: str | None, data: str | None,
               slug: str | None, origem: Path) -> Path:
    dominio = TIPOS[tipo]
    if dominio == "financas":
        # Ticket é um arquivo por compra; extrato é um por mês. Sem essa
        # distinção, 141 tickets colidiriam no mesmo `2026-09.pdf` e só o
        # sufixo de hash os separaria — nome ilegível e ordem inútil.
        if tipo == "ticket-compra":
            if not data:
                raise SystemExit("--data YYYY-MM-DD é obrigatória para ticket-compra")
            return RAW / "financas" / fonte / data[:7] / f"{data}_{slug or fonte}{origem.suffix.lower()}"
        if not periodo:
            raise SystemExit("--periodo YYYY-MM é obrigatório para documento financeiro")
        return RAW / "financas" / fonte / f"{periodo}{origem.suffix.lower()}"
    if dominio == "reunioes":
        if not data:
            raise SystemExit("--data YYYY-MM-DD é obrigatória para documento de reunião")
        pasta = RAW / "reunioes" / f"{data}_{slug or fonte}"
        return pasta / origem.name
    return RAW / "documentos" / (slug or fonte) / origem.name


def id_de(tipo: str, fonte: str, periodo: str | None, data: str | None,
          slug: str | None, existentes: set[str]) -> str:
    dominio = TIPOS[tipo]
    prefixo = {"financas": "fin", "reunioes": "reu", "documentos": "doc"}[dominio]
    marca = (data if tipo == "ticket-compra" else periodo) or data \
        or datetime.now().strftime("%Y-%m-%d")
    base = f"{prefixo}-{marca}-{slug or fonte}"
    if base not in existentes:
        return base
    contador = 2
    while f"{base}-{contador}" in existentes:
        contador += 1
    return f"{base}-{contador}"


def cmd_add(args) -> int:
    origem = Path(args.arquivo).expanduser().resolve()
    if not origem.is_file():
        return falhar(f"não é um arquivo: {origem}")

    digest = sha256_de(origem)
    docs = estado()
    for ident, doc in docs.items():
        if doc.get("sha256") == digest and not args.forcar:
            return falhar(
                f"já ingerido como '{ident}' ({doc.get('arquivo')}).\n"
                "       Mesmo sha256 — provavelmente o mesmo e-mail reenviado.\n"
                "       Use --forcar se for mesmo um documento distinto.", 3)

    fonte = slugify(args.fonte)
    slug = slugify(args.slug) if args.slug else None
    alvo = destino_de(args.tipo, fonte, args.periodo, args.data, slug, origem)
    if alvo.exists() and sha256_de(alvo) != digest:
        alvo = alvo.with_name(f"{alvo.stem}-{digest[:8]}{alvo.suffix}")

    alvo.parent.mkdir(parents=True, exist_ok=True)
    if args.copiar:
        shutil.copy2(origem, alvo)
    else:
        shutil.move(str(origem), alvo)

    registro = {
        "evento": "ingestao",
        "id": id_de(args.tipo, fonte, args.periodo, args.data, slug, set(docs)),
        "tipo": args.tipo,
        "fonte": fonte,
        "periodo": args.periodo,
        "data": args.data,
        "arquivo": rel(alvo),
        "sha256": digest,
        "bytes": alvo.stat().st_size,
        "nome_original": origem.name,
        "em": agora_iso(),
    }
    if args.nota:
        registro["nota_prevista"] = args.nota
    registrar(registro)

    if args.json:
        print(json.dumps(registro, ensure_ascii=False, indent=2))
    else:
        print(f"ingerido  {registro['id']}")
        print(f"  arquivo  {registro['arquivo']}")
        print(f"  sha256   {digest[:16]}…  ({registro['bytes']} bytes)")
        print("  pendente de destilação — 'ingest.py status --pendentes' lista")
    return 0


# --- destilado ----------------------------------------------------------------


def cmd_destilado(args) -> int:
    docs = estado()
    if args.id not in docs:
        return falhar(f"id desconhecido: {args.id}")
    nota = Path(args.nota)
    if not (ROOT / nota).exists():
        return falhar(f"a nota não existe: {nota}")
    registrar({"evento": "destilacao", "id": args.id,
               "nota": nota.as_posix(), "em": agora_iso()})
    print(f"{args.id} → {nota}")
    return 0


# --- status -------------------------------------------------------------------


def cmd_status(args) -> int:
    docs = estado()
    pendentes = [doc for doc in docs.values() if not doc["destilado"]]

    if args.json:
        print(json.dumps(
            {"total": len(docs), "pendentes": len(pendentes),
             "documentos": list(docs.values())}, ensure_ascii=False, indent=2))
        return 0

    if args.pendentes:
        if not pendentes:
            print("nada pendente de destilação")
            return 0
        print(f"{len(pendentes)} pendente(s) de destilação:")
        for doc in sorted(pendentes, key=lambda d: d["em"]):
            print(f"  {doc['id']:<34} {doc['tipo']:<20} {doc['arquivo']}")
        return 0

    por_tipo: dict[str, int] = {}
    por_fonte: dict[str, int] = {}
    for doc in docs.values():
        por_tipo[doc["tipo"]] = por_tipo.get(doc["tipo"], 0) + 1
        por_fonte[doc["fonte"]] = por_fonte.get(doc["fonte"], 0) + 1

    print(f"{len(docs)} documento(s) no manifest · {len(pendentes)} pendente(s) de destilação")
    if por_tipo:
        print("\npor tipo")
        for chave, valor in sorted(por_tipo.items()):
            print(f"  {chave:<22} {valor}")
        print("\npor fonte")
        for chave, valor in sorted(por_fonte.items()):
            print(f"  {chave:<22} {valor}")
    return 0


# --- verify -------------------------------------------------------------------


def cmd_verify(args) -> int:
    docs = estado()
    faltando, adulterados = [], []
    registrados = set()

    for doc in docs.values():
        caminho = ROOT / doc["arquivo"]
        registrados.add(caminho.resolve())
        if not caminho.exists():
            faltando.append(doc)
        elif sha256_de(caminho) != doc["sha256"]:
            adulterados.append(doc)

    orfaos = []
    for caminho in RAW.rglob("*"):
        if not caminho.is_file() or caminho.name in IGNORAR:
            continue
        if INBOX in caminho.parents:
            continue
        if caminho.resolve() not in registrados:
            orfaos.append(rel(caminho))

    if args.json:
        print(json.dumps({"total": len(docs), "faltando": faltando,
                          "adulterados": adulterados, "orfaos": orfaos},
                         ensure_ascii=False, indent=2))
        return 1 if (faltando or adulterados or orfaos) else 0

    print(f"{len(docs)} documento(s) no manifest")
    for doc in faltando:
        print(f"  ✘ SUMIU        {doc['id']} → {doc['arquivo']}")
    for doc in adulterados:
        print(f"  ✘ SHA NÃO BATE {doc['id']} → {doc['arquivo']}")
        print("                 raw é imutável. Se mudou, alguém editou o original.")
    for caminho in orfaos:
        print(f"  ! ÓRFÃO        {caminho}")
        print("                 no disco e fora do manifest — entrou sem 'ingest.py add'")
    if not (faltando or adulterados or orfaos):
        print("  ✔ manifest e disco batem")
        return 0
    return 1


# --- inbox --------------------------------------------------------------------


def cmd_inbox(args) -> int:
    arquivos = [c for c in sorted(INBOX.glob("*")) if c.is_file() and c.name not in IGNORAR]
    if not arquivos:
        print(f"{rel(INBOX)} está vazio")
        return 0
    print(f"{len(arquivos)} arquivo(s) esperando ingestão em {rel(INBOX)}:")
    for caminho in arquivos:
        print(f"  {caminho.name:<50} {caminho.stat().st_size:>10} bytes")
    return 0


# --- plumbing -----------------------------------------------------------------


def falhar(mensagem: str, codigo: int = 2) -> int:
    print(f"erro: {mensagem}", file=sys.stderr)
    return codigo


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ingest.py", description="Ingestão da camada _raw/ do segundo cérebro")
    parser.add_argument("--json", action="store_true", help="saída em JSON")
    sub = parser.add_subparsers(dest="comando", required=True)

    p = sub.add_parser("add", help="registra um arquivo na camada raw")
    p.add_argument("arquivo")
    p.add_argument("--tipo", required=True, choices=sorted(TIPOS))
    p.add_argument("--fonte", required=True, help="conta, pessoa ou origem — vira slug")
    p.add_argument("--periodo", help="YYYY-MM — obrigatório em documento financeiro")
    p.add_argument("--data", help="YYYY-MM-DD — obrigatória em documento de reunião")
    p.add_argument("--slug", help="nome curto; default é a fonte")
    p.add_argument("--nota", help="caminho previsto da nota destilada")
    p.add_argument("--copiar", action="store_true", help="copia em vez de mover")
    p.add_argument("--forcar", action="store_true", help="ingere mesmo com sha256 repetido")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("destilado", help="marca um documento como destilado")
    p.add_argument("id")
    p.add_argument("--nota", required=True, help="caminho da nota gerada")
    p.set_defaults(func=cmd_destilado)

    p = sub.add_parser("status", help="o que há no manifest")
    p.add_argument("--pendentes", action="store_true", help="só o que falta destilar")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("verify", help="manifest × disco")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("inbox", help="o que espera em _raw/_inbox/")
    p.set_defaults(func=cmd_inbox)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
