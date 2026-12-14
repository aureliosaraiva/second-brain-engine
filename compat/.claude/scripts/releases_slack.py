#!/usr/bin/env python3
"""Releases de produto e engenharia publicadas no Slack — coleta, cofre e índice.

Pedido dele em 2026-11-23: guardar e indexar toda atualização de produto e
engenharia. Elas saem em canais públicos com `releases` no começo ou no fim do
nome (`#core-components-releases`, `#autofin-releases`…), e ele não está em
todos. A busca do Slack só cobre canal público, e é o que basta aqui.

Mesmo desenho das reuniões (Fases 10.9 e 10.10): **o agente busca, o script
persiste**. O conector do Slack vive na sessão, não em disco, então nenhum
script alcança o Slack. O agente chama `slack_search_channels` e
`slack_read_channel`; este script lê os retornos do transcript da sessão (e dos
subagentes) por `json.load`, sem redigitar nada.

Camadas:

| Camada | Onde | O quê |
|---|---|---|
| catálogo | `state/trabalho/releases-canais.json` | id, nome, arquivado, visto em |
| prova | `_raw/releases/<canal>.ndjson` | uma linha por mensagem, texto como veio, dedup por `ts` |
| dado | `_normalized/releases/<canal>/YYYY-MM.md` | o mês do canal, uma seção por release, sem e-mail |
| memória | `memory/trabalho/releases/indice.md` | por canal: quantas, primeira, última |

`_normalized/releases/` entra no índice de busca (`memory_index.py`).

Uso:
    releases_slack.py canais          # catálogo a partir das buscas de canal do transcript
    releases_slack.py plano           # o que ler em cada canal (oldest por canal)
    releases_slack.py colher          # transcript → _raw/releases/
    releases_slack.py normalizar      # _raw → _normalized/releases/
    releases_slack.py indice          # memory/trabalho/releases/indice.md
    releases_slack.py verificar
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
CATALOGO = ROOT / "state" / "trabalho" / "releases-canais.json"
RAW = ROOT / "_raw" / "releases"
NORM = ROOT / "_normalized" / "releases"
INDICE = ROOT / "memory" / "trabalho" / "releases" / "indice.md"
PLANO = ROOT / ".claude" / "data" / "tmp" / "releases" / "plano.json"
TRANSCRIPTS = Path.home() / ".claude" / "projects"

CASA = ZoneInfo("Europe/Madrid")
TRABALHO = ZoneInfo("America/Sao_Paulo")
# Início do acervo, decisão dele: janeiro de 2025.
INICIO = datetime(2025, 1, 1, tzinfo=timezone.utc)
INICIO_TS = f"{INICIO.timestamp():.0f}"

# Canal entra se o nome tem `release` — e não é um destes, que casam a palavra
# sem ser canal de anúncio (encontrados na busca de 2026-11-23).
FORA = {
    "tech-harness", "app", "mexico-home-prod", "mexico-home-tech",
    "mexico-relex-migration-mobile", "home-legal-and-formalization-tech",
}
LINHA_CANAL = re.compile(
    r"#(?P<nome>[\w.-]+) \((?P<id>[CG][A-Z0-9]+)\) - (?P<tipo>\w+)"
    r".*? - (?P<arq>Archived|Not Archived)")
DESVIO = re.compile(r"(?:has been saved to|saved to:)\s*(\S+?\.txt)\b")
CABECALHO_CANAL = re.compile(r"^Channel: #(?P<nome>[\w.-]+) \((?P<id>[A-Z0-9]+)\)", re.M)
BLOCO = re.compile(
    r"^=== Message from (?P<cab>.*?) at (?P<quando>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})"
    r"(?: \S+)? ===[ \t]*\n(?:Message TS: (?P<ts>\d+\.\d+)\n)?",
    re.M)
AUTOR = re.compile(r"^(?P<nome>.*?)(?: <(?P<email>[^>]*)>)?(?: \((?P<uid>[A-Z0-9]+)\))?$")
EMAIL = re.compile(r"\s*<[^<>\s]+@[^<>\s]+>")
SISTEMA = re.compile(r"has (joined|left) the channel|set the channel (topic|description|purpose)|"
                     r"renamed the channel|archived the channel")


def falhar(msg: str) -> int:
    print(f"✘ {msg}", file=sys.stderr)
    return 1


def ler_json(caminho: Path, padrao):
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return padrao


def gravar_json(caminho: Path, dado) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def catalogo() -> dict:
    return ler_json(CATALOGO, {"canais": {}})


# --- Transcript ---------------------------------------------------------------

def retornos(ferramenta: str):
    """(input, texto) de cada chamada a `ferramenta` em todos os transcripts."""
    pedidos: dict[str, dict] = {}
    textos: dict[str, str] = {}
    for origem in sorted(TRANSCRIPTS.rglob("*.jsonl")):
        for linha in origem.read_text(encoding="utf-8", errors="replace").splitlines():
            if ferramenta not in linha and '"tool_result"' not in linha:
                continue
            try:
                evento = json.loads(linha)
            except json.JSONDecodeError:
                continue
            conteudo = (evento.get("message") or {}).get("content")
            if not isinstance(conteudo, list):
                continue
            for bloco in conteudo:
                if not isinstance(bloco, dict):
                    continue
                if bloco.get("type") == "tool_use" and ferramenta in (bloco.get("name") or ""):
                    pedidos[bloco["id"]] = bloco.get("input") or {}
                elif bloco.get("type") == "tool_result":
                    bruto = bloco.get("content")
                    if isinstance(bruto, list):
                        bruto = "".join(p.get("text", "") for p in bruto if isinstance(p, dict))
                    if isinstance(bruto, str) and bruto:
                        textos[bloco.get("tool_use_id")] = bruto
    for tool_id, entrada in pedidos.items():
        bruto = textos.get(tool_id)
        if bruto is None:
            continue
        desviado = DESVIO.search(bruto)
        if desviado and len(bruto) < 4000:
            fora = Path(desviado.group(1))
            if not fora.exists():
                continue
            bruto = fora.read_text(encoding="utf-8", errors="replace")
        yield entrada, bruto


def desembrulhar(bruto: str) -> str:
    try:
        pacote = json.loads(bruto)
    except json.JSONDecodeError:
        return bruto
    if isinstance(pacote, dict):
        return pacote.get("messages") or pacote.get("results") or ""
    return bruto


# --- Comandos -----------------------------------------------------------------

def cmd_canais(args) -> int:
    cat = catalogo()
    canais = cat.setdefault("canais", {})
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    novos = 0
    for _, bruto in retornos("slack_search_channels"):
        for m in LINHA_CANAL.finditer(desembrulhar(bruto)):
            nome, cid = m.group("nome"), m.group("id")
            if "release" not in nome or nome in FORA or m.group("tipo") != "public_channel":
                continue
            item = canais.get(cid)
            if item is None:
                novos += 1
                item = canais[cid] = {"nome": nome, "desde": agora}
            item["nome"] = nome
            item["arquivado"] = m.group("arq") == "Archived"
    cat["atualizado_em"] = agora
    gravar_json(CATALOGO, cat)
    print(f"catálogo: {len(canais)} canais ({novos} novos) → {CATALOGO.relative_to(ROOT)}")
    return 0


def ts_mais_recente(nome: str) -> str | None:
    arq = RAW / f"{nome}.ndjson"
    if not arq.exists():
        return None
    maior = None
    for linha in arq.read_text(encoding="utf-8").splitlines():
        if linha.strip():
            ts = json.loads(linha)["ts"]
            if maior is None or float(ts) > float(maior):
                maior = ts
    return maior


def cmd_plano(args) -> int:
    canais = catalogo().get("canais", {})
    if not canais:
        return falhar("catálogo vazio — rode a busca de canais e `canais` antes")
    plano = []
    for cid, item in sorted(canais.items(), key=lambda kv: kv[1]["nome"]):
        # Arquivado e já lido não muda mais: não gaste chamada nele.
        ultimo = ts_mais_recente(item["nome"])
        if item.get("arquivado") and item.get("lido_em"):
            continue
        plano.append({"channel_id": cid, "nome": item["nome"], "oldest": ultimo or INICIO_TS})
    gravar_json(PLANO, plano)
    print(f"{len(plano)} canal(is) a ler → {PLANO.relative_to(ROOT)}")
    if args.json:
        print(json.dumps(plano, ensure_ascii=False))
    return 0


def partir_mensagens(texto: str):
    marcas = list(BLOCO.finditer(texto))
    for i, m in enumerate(marcas):
        fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(texto)
        corpo = texto[m.end():fim].rstrip("\n")
        if not m.group("ts"):
            continue
        a = AUTOR.match(m.group("cab").strip())
        yield {
            "ts": m.group("ts"),
            "autor": (a.group("nome") if a else m.group("cab")).strip(),
            "autor_id": a.group("uid") if a else None,
            "texto": corpo,
        }


def cmd_colher(args) -> int:
    cat = catalogo()
    canais = cat.setdefault("canais", {})
    por_canal: dict[str, dict[str, dict]] = collections.defaultdict(dict)
    nomes: dict[str, str] = {}
    chamadas = 0
    for entrada, bruto in retornos("slack_read_channel"):
        cid = entrada.get("channel_id")
        if not cid:
            continue
        texto = desembrulhar(bruto)
        cab = CABECALHO_CANAL.search(texto)
        nome = cab.group("nome") if cab else (canais.get(cid) or {}).get("nome")
        if not nome or (cid not in canais and "release" not in nome):
            continue
        nomes[cid] = nome
        chamadas += 1
        for msg in partir_mensagens(texto):
            if float(msg["ts"]) < float(INICIO_TS):
                continue
            por_canal[cid][msg["ts"]] = {"channel_id": cid, "canal": nome, **msg}
    RAW.mkdir(parents=True, exist_ok=True)
    novas_total = 0
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for cid, msgs in por_canal.items():
        nome = nomes[cid]
        arq = RAW / f"{nome}.ndjson"
        atuais = {}
        if arq.exists():
            for linha in arq.read_text(encoding="utf-8").splitlines():
                if linha.strip():
                    r = json.loads(linha)
                    atuais[r["ts"]] = r
        novas = sum(1 for ts in msgs if ts not in atuais)
        # Mensagem editada volta com o mesmo `ts` e texto novo: vale a última leitura.
        atuais.update(msgs)
        linhas = [json.dumps(atuais[ts], ensure_ascii=False) for ts in sorted(atuais, key=float)]
        arq.write_text("\n".join(linhas) + "\n", encoding="utf-8")
        novas_total += novas
        item = canais.setdefault(cid, {"nome": nome, "desde": agora})
        item["lido_em"] = agora
    for cid in nomes:
        canais.setdefault(cid, {"nome": nomes[cid], "desde": agora})["lido_em"] = agora
    gravar_json(CATALOGO, cat)
    print(f"colhidas {novas_total} mensagem(ns) nova(s) de {len(por_canal)} canal(is), "
          f"{chamadas} leitura(s) no transcript")
    return 0


def quando(ts: str) -> tuple[datetime, str, str]:
    d = datetime.fromtimestamp(float(ts), tz=timezone.utc)
    return (d, d.astimezone(CASA).strftime("%Y-%m-%d %H:%M"),
            d.astimezone(TRABALHO).strftime("%Y-%m-%d %H:%M"))


def mensagens_de(arq: Path):
    for linha in arq.read_text(encoding="utf-8").splitlines():
        if not linha.strip():
            continue
        r = json.loads(linha)
        if SISTEMA.search(r["texto"]) and len(r["texto"]) < 300:
            continue
        if not r["texto"].strip():
            continue
        yield r


def cmd_normalizar(args) -> int:
    if not RAW.exists():
        return falhar("nada em _raw/releases/")
    arquivos = 0
    for arq in sorted(RAW.glob("*.ndjson")):
        canal = arq.stem
        por_mes = collections.defaultdict(list)
        for r in mensagens_de(arq):
            d, _, brt = quando(r["ts"])
            por_mes[brt[:7]].append(r)
        destino = NORM / canal
        if destino.exists():
            for velho in destino.glob("*.md"):
                if velho.stem not in por_mes:
                    velho.unlink()
        for mes, msgs in sorted(por_mes.items()):
            linhas = [
                "---",
                f'title: "#{canal} — {mes}"',
                f"canal: {canal}",
                f"channel_id: {msgs[0]['channel_id']}",
                f"mes: {mes}",
                f"mensagens: {len(msgs)}",
                "source: slack-releases",
                f"raw: _raw/releases/{canal}.ndjson",
                "---",
                "",
                f"# #{canal} — {mes}",
                "",
            ]
            for r in msgs:
                _, madrid, brt = quando(r["ts"])
                autor = EMAIL.sub("", r["autor"]).strip()
                linhas += [f"## {brt[:10]} — {autor}", "",
                           f"_{madrid[11:]} Madrid / {brt[11:]} BRT · ts {r['ts']}_", "",
                           EMAIL.sub("", r["texto"]).strip(), ""]
            destino.mkdir(parents=True, exist_ok=True)
            (destino / f"{mes}.md").write_text("\n".join(linhas).rstrip() + "\n", encoding="utf-8")
            arquivos += 1
    print(f"normalizados {arquivos} arquivo(s) mês×canal em {NORM.relative_to(ROOT)}")
    return 0


def resumo():
    canais = catalogo().get("canais", {})
    linhas = []
    for cid, item in sorted(canais.items(), key=lambda kv: kv[1]["nome"]):
        arq = RAW / f"{item['nome']}.ndjson"
        msgs = list(mensagens_de(arq)) if arq.exists() else []
        primeira = quando(msgs[0]["ts"])[2][:10] if msgs else None
        ultima = quando(msgs[-1]["ts"])[2][:10] if msgs else None
        linhas.append((item, len(msgs), primeira, ultima))
    return linhas


def cmd_indice(args) -> int:
    linhas = resumo()
    total = sum(n for _, n, _, _ in linhas)
    hoje = datetime.now(CASA).strftime("%Y-%m-%d")
    saida = [
        "---",
        "title: Índice de releases do Slack",
        "tipo: indice",
        f"atualizado: {hoje}",
        "fonte: slack-releases",
        "---",
        "",
        "# Releases de produto e engenharia",
        "",
        "_Gerado por `releases_slack.py indice` — não edite à mão._ Canais públicos com",
        "`release` no nome, desde 2025-01-01. O texto de cada release está em",
        "`_normalized/releases/<canal>/AAAA-MM.md`, que entra na busca do cofre",
        "(`memory_search.py \"<tema>\" --path-prefix _normalized/releases`).",
        "",
        f"**{total} releases** em {sum(1 for _, n, _, _ in linhas if n)} canais com atividade "
        f"({len(linhas)} no catálogo).",
        "",
        "| Canal | Releases | Primeira | Última | Situação |",
        "|---|---:|---|---|---|",
    ]
    for item, n, p, u in sorted(linhas, key=lambda x: (-x[1], x[0]["nome"])):
        situacao = "arquivado" if item.get("arquivado") else ("nunca lido" if not item.get("lido_em") else "ativo")
        saida.append(f"| `#{item['nome']}` | {n} | {p or '—'} | {u or '—'} | {situacao} |")
    INDICE.parent.mkdir(parents=True, exist_ok=True)
    INDICE.write_text("\n".join(saida) + "\n", encoding="utf-8")
    print(f"escrito {INDICE.relative_to(ROOT)} — {total} releases")
    return 0


def cmd_verificar(args) -> int:
    linhas = resumo()
    nunca = [i["nome"] for i, _, _, _ in linhas if not i.get("lido_em")]
    total = sum(n for _, n, _, _ in linhas)
    print(f"catálogo: {len(linhas)} canais · lidos: {len(linhas) - len(nunca)} · releases: {total}")
    por_mes = collections.Counter()
    for arq in RAW.glob("*.ndjson") if RAW.exists() else []:
        for r in mensagens_de(arq):
            por_mes[quando(r["ts"])[2][:7]] += 1
    if por_mes:
        print("por mês: " + ", ".join(f"{m} {n}" for m, n in sorted(por_mes.items())))
    if nunca:
        print(f"! {len(nunca)} canal(is) nunca lido(s): {', '.join(nunca)}")
        return 1
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("canais").set_defaults(fn=cmd_canais)
    pl = sub.add_parser("plano")
    pl.add_argument("--json", action="store_true")
    pl.set_defaults(fn=cmd_plano)
    sub.add_parser("colher").set_defaults(fn=cmd_colher)
    sub.add_parser("normalizar").set_defaults(fn=cmd_normalizar)
    sub.add_parser("indice").set_defaults(fn=cmd_indice)
    sub.add_parser("verificar").set_defaults(fn=cmd_verificar)
    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
