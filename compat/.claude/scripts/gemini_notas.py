#!/usr/bin/env python3
"""Notas de reunião do Gemini (Google Drive) → `_raw/` e `_normalized/`.

Terceira fonte de reunião do cofre, e a segunda sem credencial local: o Drive
corporativo só existe pelo conector MCP da conta claude.ai. Como em
`notion_reunioes.py`, o ciclo é de duas mãos:

1. o **agente** enumera (`catalogo`) e busca o conteúdo, despejando o retorno
   do MCP num staging gitignored;
2. este **script** persiste: hash, dedup por `drive_id`, `_raw/`, manifest,
   parse determinístico e `_normalized/`.

A ingestão é sequencial sempre — o `manifest.ndjson` é append-only de processo
único, e coletores concorrentes entrelaçariam linha.

O que o Gemini produz é diferente do que o Notion produz, e o nome engana: um
único documento "Notes by Gemini" carrega **duas** seções — o resumo e, quando
a transcrição estava ligada, a fala literal com timestamp e falante. Não há
documento de transcrição separado no Drive.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ingest  # noqa: E402
from sb_paths import data_dir  # noqa: E402

ROOT = ingest.ROOT
RAW = ROOT / "_raw" / "reunioes"
NORM = ROOT / "_normalized" / "reunioes" / "gemini"
STAGING = data_dir() / "tmp" / "gemini"
CATALOGO = STAGING / "catalogo-2026.ndjson"
NDJSON = NORM / "reunioes.ndjson"

CASA = ZoneInfo("Europe/Madrid")
TRABALHO = ZoneInfo("America/Sao_Paulo")

TIPO = "transcricao-reuniao"
FONTE = "gemini"

# O título do Drive termina em " - YYYY/MM/DD HH:MM <TZ> - Notes by Gemini",
# às vezes com um sufixo de idioma "(English)" / "(Portuguese)". Dono com a UI
# em português gera " - Anotações do Gemini" (medido em 2026-11-23: dezenas de
# notas nunca catalogadas porque a busca só procurava a grafia em inglês), e as
# notas de 2024 usam travessão "–" no lugar do hífen. A data do
# título é a da REUNIÃO; `createdTime` é a de quando o Gemini gravou o arquivo,
# e os dois divergem quando a nota sai depois da meia-noite.
SUFIXO = re.compile(
    r"(?:\s*[-–]\s*|(?<=Meeting started)\s+)(?P<data>\d{4}/\d{2}/\d{2})\s+(?P<hora>\d{2}:\d{2})\s+(?P<tz>\S+)"
    r"\s*[-–]\s*(?:Notes by Gemini|Anotações do Gemini|Notas (?:de|do) Gemini)"
    r"(?:\s*\((?P<idioma>[^)]+)\))?\s*$"
)

# As seções mudam de rótulo conforme a UI de QUEM É DONO do documento, não
# conforme o idioma falado na reunião. Medir a presença de transcrição por uma
# frase em um idioma só subconta — foi o erro que esta fase cometeu antes de
# ler o conteúdo.
CABECALHOS = {
    "resumo": ("Summary", "Resumo", "Resumen"),
    "detalhes": ("Details", "Detalhes", "Detalles"),
    "proximos": ("Suggested next steps", "Próximas etapas sugeridas",
                 "Próximos passos sugeridos", "Siguientes pasos sugeridos"),
}
# O `#` de primeiro nível separa Notes de Transcript. O emoji vem mojibake no
# retorno do MCP (`ð`), então o casamento ignora o que vier antes da palavra.
# A partir de 2026-06-29 o Gemini passou a embrulhar TODO cabeçalho em
# negrito (`# **📝 Observações**`, `### **Resumo**`) e a escapar colchete no
# título. O rótulo é normalizado antes de comparar — sem isso o parser perde
# tudo dali em diante, e perderia em silêncio se o estado
# `formato_desconhecido` não existisse para acusar.
BLOCO = re.compile(
    r"^#\s+(?P<rotulo>.+?)\s*$", re.MULTILINE)
NOTAS_ROTULOS = ("notes", "notas", "anotacoes", "observacoes", "apuntes")
TRANSCRICAO_ROTULOS = ("transcript", "transcricao", "transcripcion")
SECAO = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)
FIM_TRANSCRICAO = re.compile(
    r"^###\s+(Transcription ended after|A transcri[çc][ãa]o terminou|"
    r"Transcri[çc][ãa]o (?:encerrada|finalizada)|La transcripci[óo]n termin[óo])",
    re.MULTILINE | re.IGNORECASE)
FALANTE = re.compile(r"^\*\*(?P<nome>[^*]+?):\*\*", re.MULTILINE)
RODAPE = re.compile(
    r"\*You should review Gemini|\*Voc[êe] deve revisar|"
    r"\*How is the quality of|Please provide feedback about using Gemini|"
    r"This editable transcript was computer generated|"
    r"Esta transcri[çc][ãa]o edit[áa]vel foi gerada por computador",
    re.IGNORECASE)


def rotulo_limpo(texto: str) -> str:
    """Rótulo de cabeçalho → minúsculo, sem acento, sem negrito nem escape."""
    texto = re.sub(r"[*\\`#]", " ", texto or "")
    texto = unicodedata.normalize("NFKD", texto)
    texto = texto.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"\s+", " ", texto).strip()


def falhar(mensagem: str, codigo: int = 1) -> int:
    print(f"erro: {mensagem}", file=sys.stderr)
    return codigo


def slugify(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = texto.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", texto)).strip("-") or "sem-titulo"


def curto(drive_id: str) -> str:
    """Os últimos 8 do id do Drive.

    A 10.9 mostrou que o PREFIXO do id do Notion é derivado do relógio, então
    duas reuniões do mesmo dia colidiam. O id do Drive não tem essa
    propriedade, mas usar o fim custa o mesmo e não depende de o Google manter
    a promessa.
    """
    return (drive_id or "")[-8:] or "00000000"


def ler_ndjson(caminho: Path) -> list[dict]:
    if not caminho.exists():
        return []
    linhas = []
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if linha:
            linhas.append(json.loads(linha))
    return linhas


def yaml_escalar(valor) -> str:
    if valor is None or valor == "":
        return "null"
    if isinstance(valor, bool):
        return "true" if valor else "false"
    texto = str(valor)
    if re.search(r'[:#\[\]{}",\n]|^\s|\s$', texto):
        return '"' + texto.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return texto


def yaml_lista(valores) -> str:
    if not valores:
        return "[]"
    return "[" + ", ".join(yaml_escalar(v) for v in valores) + "]"


def partir_titulo(titulo: str) -> dict:
    """Título do Drive → título limpo, data da reunião e idioma da nota."""
    m = SUFIXO.search(titulo or "")
    if not m:
        return {"titulo": (titulo or "").strip(), "data": None,
                "hora": None, "tz": None, "idioma": None}
    return {
        "titulo": titulo[: m.start()].strip(),
        "data": m.group("data").replace("/", "-"),
        "hora": m.group("hora"),
        "tz": m.group("tz"),
        "idioma": (m.group("idioma") or "").strip() or None,
    }


def fuso_duplo(iso: str | None) -> tuple[str | None, str | None]:
    if not iso:
        return None, None
    try:
        quando = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None, None
    return (quando.astimezone(CASA).strftime("%Y-%m-%d %H:%M"),
            quando.astimezone(TRABALHO).strftime("%Y-%m-%d %H:%M"))


def limpar(texto: str) -> str:
    linhas = [l.rstrip() for l in (texto or "").splitlines()]
    linhas = [l for l in linhas if not RODAPE.search(l)]
    saida, vazias = [], 0
    for linha in linhas:
        if linha.strip():
            vazias = 0
            saida.append(linha)
        else:
            vazias += 1
            if vazias == 1 and saida:
                saida.append("")
    return "\n".join(saida).strip()


def separar(bruto: str) -> dict:
    """Um documento do Gemini → resumo, detalhes, próximos passos, transcrição.

    O corte de primeiro nível é o `#` que separa Notes de Transcript. Um
    documento sem a segunda parte é reunião em que a transcrição não estava
    ligada — não é parse quebrado, e tratar os dois casos igual esconderia uma
    futura mudança de contrato do Gemini.
    """
    bruto = bruto or ""
    marcas = list(BLOCO.finditer(bruto))
    notas, transcricao = bruto, ""

    primeiro = True
    for i, marca in enumerate(marcas):
        fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(bruto)
        trecho = bruto[marca.end(): fim]
        rotulo = rotulo_limpo(marca.group("rotulo"))
        if any(t in rotulo for t in TRANSCRICAO_ROTULOS):
            transcricao = trecho
        elif any(n in rotulo for n in NOTAS_ROTULOS):
            if primeiro:
                notas = trecho
                primeiro = False

    partes = {"resumo": "", "detalhes": "", "proximos": "",
              "transcricao": "", "convidados": [], "ausentes": [], "falantes": [],
              "duracao": None, "sem_resumo": False}

    secoes = list(SECAO.finditer(notas))
    for i, secao in enumerate(secoes):
        fim = secoes[i + 1].start() if i + 1 < len(secoes) else len(notas)
        corpo = limpar(notas[secao.end(): fim])
        rotulo = rotulo_limpo(secao.group(1))
        for chave, nomes in CABECALHOS.items():
            if any(rotulo.startswith(rotulo_limpo(n)) for n in nomes):
                partes[chave] = corpo
                break

    # O Gemini escreve um recado no lugar do resumo quando a reunião foi curta
    # demais ou o idioma não era suportado. Contar isso como resumo faria
    # `has_summary` mentir.
    if re.search(r"summary wasn't produced|n[ãa]o foi poss[íi]vel|"
                 r"wasn't enough conversation|weren't produced",
                 partes["resumo"] + partes["detalhes"], re.IGNORECASE):
        partes["sem_resumo"] = True

    # O formato de junho/2026 escreve "convidado" em minúsculo e no singular.
    # Sem IGNORECASE a lista de participantes sai vazia — sem erro.
    convidados = re.search(
        r"^(?:Invited|Convidad[oa]s?|Participantes|Invitad[oa]s?)\s+(.+)$",
        notas, re.MULTILINE | re.IGNORECASE)
    if convidados:
        # O Gemini risca (`~~Nome~~`) quem foi convidado e não compareceu.
        # Deixar o marcador no nome sujaria a lista e quebraria qualquer
        # cruzamento por pessoa; jogar fora perderia quem faltou, que é
        # justamente o que distingue convite de presença.
        presentes, ausentes = set(), set()
        for nome in re.findall(r"\[([^\]]+)\]\(mailto:", convidados.group(1)):
            nome = nome.strip()
            if not nome:
                continue
            riscado = re.fullmatch(r"~~(.+?)~~", nome)
            (ausentes if riscado else presentes).add(
                riscado.group(1).strip() if riscado else nome)
        partes["convidados"] = sorted(presentes)
        partes["ausentes"] = sorted(ausentes)

    if transcricao:
        fim = FIM_TRANSCRICAO.search(transcricao)
        duracao = re.search(r"(\d{2}:\d{2}:\d{2})", transcricao[fim.start():]) if fim else None
        partes["duracao"] = duracao.group(1) if duracao else None
        corpo = transcricao[: fim.start()] if fim else transcricao
        corpo = SECAO.sub(lambda m: f"### {m.group(1)}", corpo)
        partes["transcricao"] = limpar(corpo)
        partes["falantes"] = sorted({
            m.group("nome").strip() for m in FALANTE.finditer(partes["transcricao"])
        })

    return partes


def palavras(texto: str | None) -> int:
    if not texto:
        return 0
    return len(re.findall(r"\S+", re.sub(r"^\*\*[^*]+:\*\*", " ", texto, flags=re.MULTILINE)))


# --- catalogo -----------------------------------------------------------------


def cmd_catalogo(args) -> int:
    """Perfila o catálogo que o agente despejou no staging."""
    itens = ler_ndjson(CATALOGO)
    if not itens:
        return falhar(f"catálogo ausente ou vazio: {ingest.rel(CATALOGO)}")

    docs = [i for i in itens if "document" in (i.get("mimeType") or "")]
    atalhos = [i for i in itens if "shortcut" in (i.get("mimeType") or "")]

    por_mes: dict[str, int] = {}
    idiomas: dict[str, int] = {}
    for item in docs:
        partido = partir_titulo(item.get("title", ""))
        chave = (partido["data"] or item.get("createdTime", ""))[:7]
        por_mes[chave] = por_mes.get(chave, 0) + 1
        if partido["idioma"]:
            idiomas[partido["idioma"]] = idiomas.get(partido["idioma"], 0) + 1

    print(f"catálogo: {len(itens)} entradas")
    print(f"  documentos legíveis : {len(docs)}")
    # Atalho devolve `{}` no `read_file_content` — vazio, SEM erro. Numa
    # ingestão ingênua ele entra como "reunião sem conteúdo" e ninguém nota.
    print(f"  atalhos (ilegíveis) : {len(atalhos)}")
    if idiomas:
        print("  variantes de idioma : " +
              ", ".join(f"{k}={v}" for k, v in sorted(idiomas.items())))
    print("\npor mês da reunião:")
    for mes in sorted(por_mes):
        print(f"  {mes}  {por_mes[mes]:4d}")
    return 0


def ingeridas() -> dict[str, dict]:
    """drive_id → registro, lido do estado do manifest."""
    vistos = {}
    for registro in ingest.estado().values():
        extra = registro.get("extra") or {}
        if extra.get("fonte_doc") == FONTE and extra.get("drive_id"):
            vistos[extra["drive_id"]] = registro
    return vistos


def cmd_plano(args) -> int:
    """Divide o que falta buscar em lotes. É o único comando, com o `catalogo`,
    que depende do agente — a busca do conteúdo não tem caminho sem MCP."""
    itens = [i for i in ler_ndjson(CATALOGO) if "document" in (i.get("mimeType") or "")]
    if not itens:
        return falhar("catálogo vazio — rode a enumeração primeiro")

    ja = ingeridas()
    staged = {c.stem for c in STAGING.glob("*.json")}
    falta = [i for i in itens if i["id"] not in ja and i["id"] not in staged]
    falta.sort(key=lambda i: i.get("createdTime") or "")

    if not falta:
        print("nada a buscar — tudo já ingerido ou em staging")
        return 0

    lotes = max(1, int(args.lotes))
    tamanho = (len(falta) + lotes - 1) // lotes
    destino = STAGING / "planos"
    destino.mkdir(parents=True, exist_ok=True)
    for antigo in destino.glob("lote-*.json"):
        antigo.unlink()

    print(f"faltam {len(falta)} de {len(itens)} documentos — {lotes} lote(s) de até {tamanho}")
    for n in range(lotes):
        fatia = falta[n * tamanho: (n + 1) * tamanho]
        if not fatia:
            continue
        caminho = destino / f"lote-{n + 1:02d}.json"
        caminho.write_text(json.dumps(
            [{"id": i["id"], "title": i.get("title")} for i in fatia],
            ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  {ingest.rel(caminho)}  {len(fatia)} documentos")
    return 0


# --- colher -------------------------------------------------------------------


TRANSCRIPTS = Path.home() / ".claude" / "projects"
# "Output has been saved to <caminho>" — o desvio do harness para retorno
# grande. O `\S+` ingênuo engole o PONTO FINAL da frase e devolve um
# caminho que não existe — mesma família do gotcha da Fase 7, em que o
# ponto de fim de frase virava parte de um host. Ancorar na extensão.
# O harness tem DOIS formatos de desvio, e só se descobre o segundo
# medindo: "Output has been saved to <p>" na sessão principal e
# "<persisted-output> ... Full output saved to: <p>" nos subagentes.
# Cobrir só um perde em silêncio justamente os documentos grandes de
# quem coleta em paralelo.
DESVIO = re.compile(r"(?:has been saved to|saved to:)\s*(\S+?\.txt)\b")


def cmd_colher(args) -> int:
    """Extrai do transcript da sessão os retornos de `read_file_content`.

    É o que resolve o defeito estrutural da 10.9: lá o conteúdo passava pela
    janela do modelo e era reescrito à mão — medido, 5 arquivos em 191
    divergiram do original (uma entidade `&amp;` "consertada", duas falas
    puladas). Aqui o agente só dispara as chamadas; os bytes vão do transcript
    ao staging por `json.load`, sem nunca serem redigitados.
    """
    # Sem `--transcript`, varre TODOS — inclusive `subagents/*.jsonl`. Ler só
    # o mais recente perderia tudo que os coletores paralelos buscaram, e
    # perderia em silêncio: o comando terminaria dizendo "colhidos 0".
    if args.transcript:
        origens = [Path(args.transcript)]
        if not origens[0].exists():
            return falhar(f"transcript inexistente: {origens[0]}")
    else:
        origens = sorted(TRANSCRIPTS.rglob("*.jsonl"))
        if not origens:
            return falhar("nenhum transcript encontrado")

    por_tool_use: dict[str, str] = {}
    resultados: dict[str, str] = {}

    for origem in origens:
        for linha in origem.read_text(encoding="utf-8", errors="replace").splitlines():
            linha = linha.strip()
            if not linha:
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
                if bloco.get("type") == "tool_use" and "read_file_content" in (bloco.get("name") or ""):
                    alvo = (bloco.get("input") or {}).get("fileId")
                    if alvo:
                        por_tool_use[bloco["id"]] = alvo
                elif bloco.get("type") == "tool_result":
                    bruto = bloco.get("content")
                    if isinstance(bruto, list):
                        bruto = "".join(p.get("text", "") for p in bruto
                                        if isinstance(p, dict))
                    if isinstance(bruto, str) and bruto:
                        resultados[bloco.get("tool_use_id")] = bruto

    STAGING.mkdir(parents=True, exist_ok=True)
    novos, vazios, ilegiveis = 0, [], 0
    for tool_id, drive_id in por_tool_use.items():
        bruto = resultados.get(tool_id)
        if bruto is None:
            continue
        # Retorno grande não chega inteiro ao transcript: o harness o desvia
        # para um arquivo e deixa só o aviso. E são justamente os documentos
        # MAIORES — os de transcrição longa, os mais valiosos — que caem aqui.
        # Tratá-los como "não era JSON" perderia em silêncio o melhor do
        # acervo. De quebra, esse arquivo é a cópia mais fiel que existe:
        # nunca passou pela janela do modelo.
        desviado = DESVIO.search(bruto)
        if desviado:
            fora = Path(desviado.group(1))
            if not fora.exists():
                ilegiveis += 1
                continue
            bruto = fora.read_text(encoding="utf-8", errors="replace")
        try:
            pacote = json.loads(bruto)
        except json.JSONDecodeError:
            ilegiveis += 1
            continue
        conteudo = pacote.get("fileContent")
        if conteudo is None:
            # Atalho do Drive devolve `{}` — vazio, e SEM erro. Registrar é o
            # que impede que ele passe por "reunião sem conteúdo".
            vazios.append(drive_id)
            continue
        destino = STAGING / f"{drive_id}.json"
        if destino.exists() and not args.forcar:
            continue
        destino.write_text(json.dumps(
            {"drive_id": drive_id, "fileContent": conteudo},
            ensure_ascii=False), encoding="utf-8")
        novos += 1

    print(f"colhidos {novos} documentos de {len(origens)} transcript(s)")
    if vazios:
        print(f"  {len(vazios)} sem conteúdo (atalho do Drive)")
    if ilegiveis:
        print(f"  {ilegiveis} retornos não eram JSON")
    return 0


# --- ingerir ------------------------------------------------------------------


def escrever_normalizado(item: dict, partes: dict, raw_rel: str, raw_id: str) -> Path:
    partido = partir_titulo(item.get("title", ""))
    data = partido["data"] or (item.get("createdTime") or "")[:10] or "sem-data"
    destino = (NORM / data[:7] /
               f"{data}_{slugify(partido['titulo'])[:60]}_{curto(item['id'])}.md")
    destino.parent.mkdir(parents=True, exist_ok=True)

    casa, trabalho = fuso_duplo(item.get("createdTime"))
    tem_transcricao = bool(partes["transcricao"])
    tem_resumo = bool(partes["resumo"]) and not partes["sem_resumo"]

    cabecalho = [
        "---",
        f"title: {yaml_escalar(partido['titulo'])}",
        f"date: {yaml_escalar(data)}",
        f"datetime_madrid: {yaml_escalar(casa)}",
        f"datetime_brt: {yaml_escalar(trabalho)}",
        "source: gemini-meet-notes",
        f"drive_id: {yaml_escalar(item['id'])}",
        f"drive_url: {yaml_escalar(item.get('viewUrl'))}",
        f"owner: {yaml_escalar(item.get('owner'))}",
        f"language: {yaml_escalar(partido['idioma'])}",
        f"guests: {yaml_lista(partes['convidados'])}",
        f"absent: {yaml_lista(partes['ausentes'])}",
        f"speakers: {yaml_lista(partes['falantes'])}",
        f"has_summary: {yaml_escalar(tem_resumo)}",
        f"has_transcript: {yaml_escalar(tem_transcricao)}",
        f"transcript_words: {palavras(partes['transcricao'])}",
        f"transcript_duration: {yaml_escalar(partes['duracao'])}",
        f"raw: {yaml_escalar(raw_rel)}",
        f"raw_id: {yaml_escalar(raw_id)}",
        "---",
        "",
        f"# {partido['titulo']}",
        "",
    ]
    corpo = []
    if tem_resumo:
        corpo += ["## Resumo", "", partes["resumo"], ""]
    if partes["detalhes"] and not partes["sem_resumo"]:
        corpo += ["## Detalhes", "", partes["detalhes"], ""]
    if partes["proximos"]:
        corpo += ["## Próximos passos", "", partes["proximos"], ""]
    if partes["sem_resumo"]:
        corpo += ["## Aviso do notetaker", "",
                  "O Gemini não produziu resumo para esta reunião.", ""]
    if tem_transcricao:
        corpo += ["## Transcrição", "", partes["transcricao"], ""]

    destino.write_text("\n".join(cabecalho + corpo), encoding="utf-8")
    return destino


def estado_do(partes: dict, conteudo: str) -> str:
    if not conteudo.strip():
        return "vazia_na_origem"
    if not partes["resumo"] and not partes["transcricao"] and not partes["detalhes"]:
        return "formato_desconhecido"
    if partes["sem_resumo"] and not partes["transcricao"]:
        return "sem_resumo_na_origem"
    return "ok"


def cmd_ingerir(args) -> int:
    catalogo = {i["id"]: i for i in ler_ndjson(CATALOGO)}
    ja = ingeridas()
    arquivos = sorted(STAGING.glob("*.json"))
    if not arquivos:
        print(f"nada em staging ({ingest.rel(STAGING)})")
        return 0

    novos, pulados, sem_catalogo, incompletos = 0, 0, [], []
    existentes = {r["id"] for r in ingest.estado().values()}

    for arquivo in arquivos:
        try:
            pacote = json.loads(arquivo.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            incompletos.append(f"{arquivo.name}: JSON inválido")
            continue

        # A identidade vem de DENTRO do pacote, nunca do nome do arquivo. A
        # 10.9 pegou um coletor gravando o conteúdo de uma reunião no arquivo
        # destinado a outra; só isto impediu a troca de se propagar.
        drive_id = (pacote.get("drive_id") or "").strip()
        conteudo = pacote.get("fileContent")
        if not drive_id or conteudo is None:
            incompletos.append(f"{arquivo.name}: falta drive_id ou fileContent")
            continue

        item = catalogo.get(drive_id)
        if not item:
            sem_catalogo.append(drive_id)
            continue
        if drive_id in ja and not args.forcar:
            pulados += 1
            continue

        partido = partir_titulo(item.get("title", ""))
        data = partido["data"] or (item.get("createdTime") or "")[:10]
        slug = slugify(partido["titulo"])[:60]
        pasta = RAW / f"{data}_{slug}"
        destino = pasta / f"gemini-{curto(drive_id)}.md"

        if args.simular:
            print(f"[simular] {drive_id} → {ingest.rel(destino)}")
            novos += 1
            continue

        pasta.mkdir(parents=True, exist_ok=True)
        destino.write_text(conteudo, encoding="utf-8")
        sha = ingest.sha256_de(destino)

        anterior = ja.get(drive_id)
        # Reingestão é o MESMO documento outra vez, não um documento novo:
        # herdar o id evita o `…-2` que a 10.9 produziu e que fazia o `verify`
        # acusar adulteração de um original que ninguém adulterou.
        raw_id = anterior["id"] if anterior else ingest.id_de(
            TIPO, FONTE, None, data, slug, existentes)
        existentes.add(raw_id)

        partes = separar(conteudo)
        ingest.registrar({
            "evento": "ingestao",
            "id": raw_id,
            "tipo": TIPO,
            "fonte": FONTE,
            "data": data,
            "arquivo": ingest.rel(destino),
            "sha256": sha,
            "bytes": destino.stat().st_size,
            "registrado_em": ingest.agora_iso(),
            "destilado": False,
            "extra": {
                "fonte_doc": FONTE,
                "drive_id": drive_id,
                "titulo": partido["titulo"],
                "idioma": partido["idioma"],
                "tem_transcricao": bool(partes["transcricao"]),
            },
        })
        escrever_normalizado(item, partes, ingest.rel(destino), raw_id)
        novos += 1

    if not args.simular:
        reconstruir_ndjson(catalogo)

    print(f"ingeridos {novos}, pulados {pulados} (já no manifest)")
    if sem_catalogo:
        print(f"sem entrada no catálogo: {len(sem_catalogo)}")
        for item in sem_catalogo[:5]:
            print(f"  {item}")
    if incompletos:
        print(f"pacotes inutilizáveis: {len(incompletos)}")
        for item in incompletos[:5]:
            print(f"  {item}")
    return 0


def reconstruir_ndjson(catalogo: dict) -> None:
    """O ndjson é reconstruído de `_raw/`, nunca acrescentado — senão ele
    diverge do disco sem que nada acuse.

    `owner` e `idioma` só existem no catálogo, e o catálogo vive no staging, que na
    sessão cloud **zera a cada container**: lá ele só tem as reuniões novas. Sem cair
    para a linha anterior do próprio ndjson, toda ingestão na cloud zeraria esses dois
    campos nas reuniões antigas, em silêncio. Medido em 2026-11-01 (F6): `owner` já era
    nulo nas 1.153; o que se perderia era o `idioma` de 16. Pequeno hoje, e cresce a cada
    catálogo que o Mac ainda tem e a cloud não.
    """
    anteriores = {l.get("drive_id"): l for l in ler_ndjson(NDJSON)}
    linhas = []
    for registro in sorted(ingest.estado().values(), key=lambda r: r.get("data") or ""):
        extra = registro.get("extra") or {}
        if extra.get("fonte_doc") != FONTE:
            continue
        caminho = ROOT / registro["arquivo"]
        if not caminho.exists():
            continue
        conteudo = caminho.read_text(encoding="utf-8")
        partes = separar(conteudo)
        item = catalogo.get(extra.get("drive_id"), {})
        antes = anteriores.get(extra.get("drive_id"), {})
        partido = partir_titulo(item.get("title", "") or extra.get("titulo", ""))
        linhas.append({
            "drive_id": extra.get("drive_id"),
            "raw_id": registro["id"],
            "titulo": partido["titulo"] or extra.get("titulo"),
            "data": registro.get("data"),
            "idioma": partido["idioma"] if item else antes.get("idioma"),
            "owner": item.get("owner") or antes.get("owner"),
            "arquivo": registro["arquivo"],
            "estado": estado_do(partes, conteudo),
            "tem_resumo": bool(partes["resumo"]) and not partes["sem_resumo"],
            "tem_transcricao": bool(partes["transcricao"]),
            "palavras_transcricao": palavras(partes["transcricao"]),
            "duracao": partes["duracao"],
            "falantes": partes["falantes"],
            "convidados": partes["convidados"],
            "ausentes": partes["ausentes"],
        })
    NDJSON.parent.mkdir(parents=True, exist_ok=True)
    NDJSON.write_text(
        "\n".join(json.dumps(l, ensure_ascii=False, sort_keys=True) for l in linhas) + "\n",
        encoding="utf-8")


def cmd_reparse(args) -> int:
    """Reprocessa `_raw/` → `_normalized/` sem tocar no Drive. É o que se roda
    após mexer no parser."""
    catalogo = {i["id"]: i for i in ler_ndjson(CATALOGO)}
    feitos, ausentes = 0, 0
    for registro in ingest.estado().values():
        extra = registro.get("extra") or {}
        if extra.get("fonte_doc") != FONTE:
            continue
        caminho = ROOT / registro["arquivo"]
        if not caminho.exists():
            ausentes += 1
            continue
        conteudo = caminho.read_text(encoding="utf-8")
        item = catalogo.get(extra.get("drive_id")) or {
            "id": extra.get("drive_id"), "title": extra.get("titulo"),
            "createdTime": registro.get("data")}
        escrever_normalizado(item, separar(conteudo), registro["arquivo"], registro["id"])
        feitos += 1
    reconstruir_ndjson(catalogo)
    print(f"reprocessados {feitos}" + (f", {ausentes} sem arquivo em _raw/" if ausentes else ""))
    return 0


def cmd_verificar(args) -> int:
    """As quatro conferências, sem rede."""
    catalogo = {i["id"]: i for i in ler_ndjson(CATALOGO)}
    docs = {k: v for k, v in catalogo.items() if "document" in (v.get("mimeType") or "")}
    registros = ler_ndjson(NDJSON)
    problemas = 0

    # 1. O catálogo inteiro chegou ao cofre?
    ingeridos = {r["drive_id"] for r in registros}
    faltando = set(docs) - ingeridos
    print(f"1. catálogo × cofre: {len(ingeridos)}/{len(docs)} ingeridos")
    if faltando:
        problemas += 1
        print(f"   faltam {len(faltando)} — rode `plano` e colete")

    # 2. Manifest × disco, delegado a quem é dono da pergunta.
    sumidos = [r for r in registros if not (ROOT / r["arquivo"]).exists()]
    print(f"2. arquivos em _raw/: {len(registros) - len(sumidos)}/{len(registros)} presentes")
    if sumidos:
        problemas += 1
        for r in sumidos[:5]:
            print(f"   sumiu: {r['arquivo']}")

    # 3. Parse: o que não deu para entender é problema; o que veio vazio da
    #    origem, não. Somar os dois esconderia uma mudança de contrato do MCP.
    por_estado: dict[str, int] = {}
    for r in registros:
        por_estado[r["estado"]] = por_estado.get(r["estado"], 0) + 1
    print("3. estado do parse: " +
          ", ".join(f"{k}={v}" for k, v in sorted(por_estado.items())))
    if por_estado.get("formato_desconhecido"):
        problemas += 1
        print(f"   {por_estado['formato_desconhecido']} em formato desconhecido — parser desatualizado?")

    # 4. Um arquivo de `_raw/` por drive_id, sem id duplicado.
    ids = [r["raw_id"] for r in registros]
    arquivos = [r["arquivo"] for r in registros]
    dup_id = len(ids) - len(set(ids))
    dup_arq = len(arquivos) - len(set(arquivos))
    print(f"4. unicidade: {dup_id} raw_id repetido, {dup_arq} arquivo repetido")
    if dup_id or dup_arq:
        problemas += 1

    # 5. Todo atalho aponta para documento que já está no cofre?
    #
    # Atalho do Drive devolve `{}` no `read_file_content` — vazio, sem erro —,
    # então ele nunca é ingerido, e uma contagem "1153/1153" podia esconder 37
    # reuniões que só existissem sob essa forma. Não é o caso, e isto é o que
    # prova: cada atalho tem título IDÊNTICO a exatamente um documento, criado
    # ~25 s antes dele, e esse documento está ingerido.
    #
    # O conector não expõe `shortcutDetails.targetId`, então o ponteiro em si
    # não é verificável por aqui. Isto é evidência forte, não prova do
    # ponteiro — e a diferença fica dita, porque a 10.9 mostrou que casar
    # reunião por título falha feio quando os títulos divergem.
    atalhos = [i for i in catalogo.values() if "shortcut" in (i.get("mimeType") or "")]
    if atalhos:
        por_titulo: dict[str, list[dict]] = {}
        for item in docs.values():
            por_titulo.setdefault(item.get("title") or "", []).append(item)
        resolvidos, ambiguos, orfaos = 0, 0, []
        for atalho in atalhos:
            alvos = por_titulo.get(atalho.get("title") or "", [])
            if len(alvos) != 1:
                (ambiguos := ambiguos + 1) if alvos else orfaos.append(atalho)
                continue
            if alvos[0]["id"] in ingeridos:
                resolvidos += 1
            else:
                orfaos.append(atalho)
        print(f"5. atalhos: {resolvidos}/{len(atalhos)} apontam para documento já ingerido")
        if ambiguos:
            problemas += 1
            print(f"   {ambiguos} com título ambíguo — não dá para resolver por título")
        if orfaos:
            problemas += 1
            print(f"   {len(orfaos)} sem documento correspondente no cofre:")
            for atalho in orfaos[:5]:
                print(f"     {atalho.get('title', '')[:70]}")

    com_transcricao = sum(1 for r in registros if r["tem_transcricao"])
    total_palavras = sum(r["palavras_transcricao"] for r in registros)
    print(f"\ntranscrição: {com_transcricao}/{len(registros)} reuniões, "
          f"{total_palavras:,} palavras".replace(",", "."))
    return 1 if problemas else 0


def cmd_auditar(args) -> int:
    """`_raw/` × retorno do MCP nos transcripts, byte a byte.

    O `sha256` do manifest prova que o arquivo não mudou DEPOIS de gravado;
    não prova que o que foi gravado é o que o Drive mandou. Só esta
    conferência responde isso — e ela conta o não auditável em linha separada,
    porque somar "não tive como conferir" com "conferi e passou" reporta uma
    cobertura que não existe.
    """
    porid = {}
    for registro in ingest.estado().values():
        extra = registro.get("extra") or {}
        if extra.get("fonte_doc") == FONTE and extra.get("drive_id"):
            porid[extra["drive_id"]] = registro
    if not porid:
        print("nada ingerido do Gemini")
        return 0

    usos, resultados = {}, {}
    for transcript in TRANSCRIPTS.rglob("*.jsonl"):
        for linha in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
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
                if bloco.get("type") == "tool_use" and "read_file_content" in (bloco.get("name") or ""):
                    usos[bloco["id"]] = (bloco.get("input") or {}).get("fileId")
                elif bloco.get("type") == "tool_result":
                    bruto = bloco.get("content")
                    if isinstance(bruto, list):
                        bruto = "".join(p.get("text", "") for p in bruto if isinstance(p, dict))
                    if isinstance(bruto, str):
                        resultados[bloco.get("tool_use_id")] = bruto

    fieis, divergentes, com_testemunha = 0, [], set()
    for tool_id, drive_id in usos.items():
        registro = porid.get(drive_id)
        if not registro:
            continue
        bruto = resultados.get(tool_id) or ""
        # O retorno desviado para disco também é testemunha — e a melhor
        # delas, porque nunca passou pela janela do modelo. Ignorá-lo
        # reportaria como "sem testemunha" justamente os documentos maiores.
        desviado = DESVIO.search(bruto)
        if desviado and Path(desviado.group(1)).exists():
            bruto = Path(desviado.group(1)).read_text(encoding="utf-8", errors="replace")
        try:
            pacote = json.loads(bruto)
        except json.JSONDecodeError:
            continue
        original = pacote.get("fileContent")
        if original is None:
            continue
        caminho = ROOT / registro["arquivo"]
        if not caminho.exists():
            continue
        com_testemunha.add(drive_id)
        if caminho.read_text(encoding="utf-8") == original:
            fieis += 1
        else:
            divergentes.append((drive_id, registro["arquivo"]))

    sem_testemunha = len(porid) - len(com_testemunha)
    print(f"auditados : {fieis} fiéis, {len(divergentes)} divergentes "
          f"(de {len(com_testemunha)} com testemunha)")
    print(f"não auditáveis: {sem_testemunha} — o transcript não guardou o retorno")
    for drive_id, arquivo in divergentes[:10]:
        print(f"  DIVERGE {drive_id} → {arquivo}")
    return 1 if divergentes else 0


def cmd_indice(args) -> int:
    """Gera o índice em `memory/` — só metadado e ponteiro.

    A transcrição NÃO entra no cofre nem no índice RAG: um milhão de palavras
    de fala literal afogariam a busca, pelo mesmo argumento que manteve os
    itens da Mercadona (10.1) e as reuniões do Notion (10.9) fora.
    """
    registros = ler_ndjson(NDJSON)
    if not registros:
        return falhar("nada em _normalized/ — rode `ingerir` primeiro")

    destino = ROOT / "memory" / "trabalho" / "reunioes" / "indice-gemini.md"
    destino.parent.mkdir(parents=True, exist_ok=True)

    por_mes: dict[str, list[dict]] = {}
    for r in sorted(registros, key=lambda r: (r.get("data") or "", r.get("titulo") or "")):
        por_mes.setdefault((r.get("data") or "sem-data")[:7], []).append(r)

    com = sum(1 for r in registros if r["tem_transcricao"])
    palavras_total = sum(r["palavras_transcricao"] for r in registros)

    linhas = [
        "---",
        "title: Índice de reuniões — Gemini (Google Meet)",
        f"updated: {datetime.now(CASA).strftime('%Y-%m-%d')}",
        "source: gemini-meet-notes",
        "---",
        "",
        "# Reuniões gravadas pelo Gemini",
        "",
        f"{len(registros)} reuniões · {com} com transcrição literal · "
        f"{palavras_total:,} palavras".replace(",", "."),
        "",
        "Só metadado e ponteiro. O conteúdo vive em `_normalized/reunioes/gemini/`",
        "e o original em `_raw/reunioes/`.",
        "",
    ]
    for mes in sorted(por_mes, reverse=True):
        linhas += [f"## {mes}", ""]
        for r in por_mes[mes]:
            marca = "🎙" if r["tem_transcricao"] else "—"
            linhas.append(f"- {marca} **{r['data']}** · {r['titulo']} "
                          f"→ `{r['arquivo']}`")
        linhas.append("")

    destino.write_text("\n".join(linhas), encoding="utf-8")
    print(f"escrito {ingest.rel(destino)} — {len(registros)} reuniões")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gemini_notas.py",
        description="Notas de reunião do Gemini (Drive) → _raw/ e _normalized/")
    sub = parser.add_subparsers(dest="comando", required=True)

    sub.add_parser("catalogo", help="perfila o catálogo do staging"
                   ).set_defaults(func=cmd_catalogo)
    plano = sub.add_parser("plano", help="divide o que falta buscar em lotes")
    plano.add_argument("--lotes", type=int, default=12)
    plano.set_defaults(func=cmd_plano)
    colher = sub.add_parser("colher", help="transcript da sessão → staging, sem redigitar")
    colher.add_argument("--transcript", help="caminho do .jsonl (default: o mais recente)")
    colher.add_argument("--forcar", action="store_true", help="regrava staging já existente")
    colher.set_defaults(func=cmd_colher)
    ingerir = sub.add_parser("ingerir", help="staging → _raw/ + manifest + _normalized/")
    ingerir.add_argument("--simular", action="store_true")
    ingerir.add_argument("--forcar", action="store_true",
                         help="reingere documento já no manifest, herdando o id")
    ingerir.set_defaults(func=cmd_ingerir)
    sub.add_parser("reparse", help="reprocessa _raw/ → _normalized/, sem rede"
                   ).set_defaults(func=cmd_reparse)
    sub.add_parser("verificar", help="as quatro conferências"
                   ).set_defaults(func=cmd_verificar)
    sub.add_parser("auditar", help="_raw/ × retorno do MCP nos transcripts, byte a byte"
                   ).set_defaults(func=cmd_auditar)
    sub.add_parser("indice", help="gera memory/trabalho/reunioes/indice-gemini.md"
                   ).set_defaults(func=cmd_indice)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
