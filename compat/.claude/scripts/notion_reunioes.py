#!/usr/bin/env python3
"""Notas de reunião do Notion → `_raw/` e `_normalized/`.

Esta fonte é diferente de todas as outras da camada de dados, e a diferença
manda na arquitetura: **não existe credencial local do Notion**. O acesso vem
pelo conector MCP da conta claude.ai, que só o agente enxerga. Logo não há
`sync` aqui — não há como este script ir à rede buscar reunião nenhuma.

O ciclo é de duas mãos:

1. o **agente** enumera e busca (`notion-fetch` com `include_transcript`), e
   despeja o markdown cru, um arquivo por reunião, num diretório de staging;
2. este **script** persiste: hash, dedup por `page_id`, `_raw/`, manifest,
   parse determinístico e `_normalized/`.

O corte é deliberado. O staging existe porque vários subagentes escrevem em
paralelo, e o `manifest.ndjson` é append-only de processo único — duas mãos
escrevendo nele ao mesmo tempo produzem linha entrelaçada. A ingestão é
sequencial, sempre.

Sem rede, sem credencial. Só disco.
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

import ingest  # noqa: E402  — reuso deliberado: o manifest tem um dono só
from sb_paths import data_dir  # noqa: E402

ROOT = ingest.ROOT
RAW = ROOT / "_raw" / "reunioes"
NORM = ROOT / "_normalized" / "reunioes" / "notion"
STAGING = data_dir() / "tmp" / "notion-reunioes"
CATALOGO_NOTAS = STAGING / "catalogo-notas.json"
CATALOGO_DB = STAGING / "catalogo-db.json"
CATALOGO = NORM / "catalogo.json"
REUNIOES = NORM / "reunioes.ndjson"
INDICE = ROOT / "memory" / "trabalho" / "reunioes" / "indice.md"

TZ_CASA = ZoneInfo("Europe/Madrid")
TZ_TRABALHO = ZoneInfo("America/Sao_Paulo")

# O notetaker separa as colunas do layout com `<empty-block/>` na coluna zero.
# É o único delimitador estável entre o resumo estruturado e a transcrição:
# tentar separar por "onde acabam os bullets" quebra na primeira reunião sem
# tarefas.
SEPARADOR = re.compile(r"^<empty-block/>$", re.MULTILINE)

# Âncoras que o notetaker prega em cada linha do resumo, apontando para o bloco
# da transcrição que a originou. Úteis no Notion, ruído puro em arquivo — e o
# `_raw/` guarda o original com elas intactas.
NOTA_DE_RODAPE = re.compile(r"\s*\[\^[^\]]+\]")

BLOCO_VAZIO = re.compile(r"^\s*<empty-block/>\s*$", re.MULTILINE)
TITULO_CONTEUDO = re.compile(r"^#{2,4}\s+\S", re.MULTILINE)
CONTEUDO = re.compile(r"<content>\n(.*)\n</content>", re.DOTALL)
PROPRIEDADES = re.compile(r"<properties>\n(.*?)\n</properties>", re.DOTALL)
URL_PAGINA = re.compile(r'<page url="([^"]+)"')
ANCESTRAL = re.compile(r'<parent-page url="([^"]+)" title="([^"]*)"')

# Formato de 29/10/2026 em diante (notas no database "Minhas reuniões", #149):
# o retorno ganhou um bloco `<parent-data-source-schema>` DEPOIS de `</page>`, e o
# conteúdo passou a vir em seções nomeadas em vez de colunas separadas por
# `<empty-block/>`. O schema é metadado do database, não da reunião: sai do parse,
# mas fica no `_raw/`, que guarda o retorno como veio.
#
# A marca de documento inteiro continua sendo o `</page>` final. O que este
# padrão aceita depois dele é só o bloco de schema FECHADO — qualquer outra cauda,
# ou um schema cortado no meio, segue sendo coleta truncada.
FIM_DE_PAGINA = re.compile(
    r"</page>\s*(?:<parent-data-source-schema\b[^>]*>.*?</parent-data-source-schema>\s*)?\Z",
    re.DOTALL)
SECAO_NOTAS = re.compile(
    r"<meeting-notes-section-(summary|notes|transcript)>\n?(.*?)\n?</meeting-notes-section-\1>",
    re.DOTALL)
TAG_DATA = re.compile(r"\s*<b>\s*<date\b[^>]*/>\s*</b>|\s*<date\b[^>]*/>")

# Quando a reunião é curta demais, o notetaker não gera resumo: devolve um
# recado ao usuário. Isso não é resumo nem transcrição, e contá-lo como um dos
# dois mente nas duas direções.
AVISO_NOTETAKER = re.compile(
    r"transcri[çc][ãa]o desta reuni[ãa]o ainda est[áa]|ainda est[áa] muito curta",
    re.IGNORECASE,
)


# --- utilidades ---------------------------------------------------------------


def falhar(mensagem: str, codigo: int = 1) -> int:
    print(f"erro: {mensagem}", file=sys.stderr)
    return codigo


def slugify(texto: str) -> str:
    return ingest.slugify(texto)


def hex32(valor: str) -> str:
    """Extrai o id de 32 hex de uma URL ou id do Notion, sem hífen.

    Varre a string original, nunca uma versão com os não-hex removidos: em
    `app.notion.com/p/<id>` as letras `a`, `c`, `e` do domínio também são hex,
    e a limpeza prévia as cola no id — produzindo um id deslocado que continua
    tendo 32 caracteres e por isso passa por válido.
    """
    texto = valor or ""
    com_hifen = re.search(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", texto.lower())
    if com_hifen:
        return com_hifen.group(0).replace("-", "")
    achado = re.findall(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])", texto.lower())
    return achado[0] if achado else ""


def curto(page_id: str) -> str:
    """Sufixo do `page_id` — 8 hex do FIM, nunca do começo.

    O id do Notion é ordenado no tempo: as três notas de 11/09 são
    `3d8ed3be185b8193…`, `3d8ed3be185b819b…` e `3d8ed3be185b81fc…`, com treze
    caracteres iniciais idênticos. Um prefixo de 8 não distingue reunião nenhuma
    do mesmo dia — e como o prefixo entra no nome do arquivo, a segunda nota
    sobrescreve a primeira sem erro nenhum.
    """
    return (page_id or "")[-8:]


def ler_json(caminho: Path) -> list[dict]:
    if not caminho.exists():
        raise SystemExit(f"catálogo ausente: {ingest.rel(caminho)}")
    return json.loads(caminho.read_text(encoding="utf-8"))


def ler_json_ou_vazio(caminho: Path) -> list[dict]:
    """Como `ler_json`, mas ausência é estado legítimo, não erro.

    No caminho incremental não há `catalogo-db.json` novo (a curadoria humana
    parou em 25/08) nem `catalogo.json` na primeira chamada — e os dois casos
    são "nada para casar/mesclar ainda", não falha de quem monta o staging.
    """
    if not caminho.exists():
        return []
    return json.loads(caminho.read_text(encoding="utf-8"))


def fuso_duplo(iso: str | None) -> tuple[str | None, str | None]:
    """Todo horário sai nos dois fusos. O delta oscila entre 4h e 5h no ano —
    calcular é obrigatório, assumir offset fixo erra metade do calendário."""
    if not iso:
        return None, None
    try:
        momento = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None, None
    return (momento.astimezone(TZ_CASA).strftime("%Y-%m-%d %H:%M"),
            momento.astimezone(TZ_TRABALHO).strftime("%Y-%m-%d %H:%M"))


def data_de(iso: str | None) -> str | None:
    """A data da reunião é a do fuso em que ele estava — não a UTC. Uma reunião
    das 00:30 de Madrid é do dia anterior em UTC, e o arquivo iria para a pasta
    errada sem isto."""
    if not iso:
        return None
    try:
        momento = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return momento.astimezone(TZ_CASA).strftime("%Y-%m-%d")


def yaml_escalar(valor) -> str:
    if valor is None:
        return "null"
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, (int, float)):
        return str(valor)
    texto = str(valor)
    if texto == "" or re.search(r'[:#\[\]{}",\n]|^\s|\s$', texto):
        return '"' + texto.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return texto


def yaml_lista(valores) -> str:
    if not valores:
        return "[]"
    return "[" + ", ".join(yaml_escalar(v) for v in valores) + "]"


# --- parse do markdown que o MCP devolve --------------------------------------


def documento_inteiro(texto: str) -> bool:
    """O retorno chegou inteiro? Termina em `</page>`, ou em `</page>` seguido só
    do bloco de schema do database (formato de 29/10/2026 em diante)."""
    return bool(FIM_DE_PAGINA.search(texto or ""))


def corpo_da_pagina(texto: str) -> str:
    """O retorno sem o que vem depois do último `</page>` — o schema do database."""
    fim = texto.rfind("</page>")
    return texto[:fim + len("</page>")] if fim >= 0 else texto


def separar(bruto: str) -> dict:
    """Quebra o retorno do `notion-fetch` em título, resumo e transcrição.

    O contrato é o layout do notetaker, não o texto: `<empty-block/>` na coluna
    zero separa as colunas da página. Classificar cada segmento pelo que ele
    contém (um heading `###` = resumo) é mais estável que confiar na ordem — há
    reunião que só tem transcrição, e reunião que só tem o recado do bot.
    """
    bruto = corpo_da_pagina(bruto)
    corpo = CONTEUDO.search(bruto)
    conteudo = corpo.group(1) if corpo else ""
    # Sem a tag `<content>` não é página vazia — é retorno em formato que este
    # parser não conhece. Os dois viram "reunião sem texto" no fim da linha, e
    # confundi-los esconde uma mudança de contrato do MCP atrás de um estado
    # que o cofre trata como normal.
    formato_desconhecido = corpo is None and len(bruto.strip()) > 400

    titulo = None
    props = PROPRIEDADES.search(bruto)
    if props:
        try:
            valores = json.loads(props.group(1))
            # Formato novo: o título é a propriedade "Nome da reunião", com a
            # data embutida como tag `<date …/>` — que não é título.
            titulo = valores.get("title") or valores.get("Nome da reunião")
            if titulo:
                titulo = TAG_DATA.sub("", titulo).strip() or None
        except (json.JSONDecodeError, AttributeError):
            titulo = None

    url = URL_PAGINA.search(bruto)
    ancestral = ANCESTRAL.search(bruto)

    # Formato novo: as seções já dizem o que são. Resumo e transcrição saem pelo
    # nome; as notas manuais entram no resumo quando têm texto. Sem isto o
    # conteúdo inteiro viraria um segmento só, classificado como resumo — e a
    # transcrição sumiria sem erro nenhum.
    secoes = {nome: texto.strip() for nome, texto in SECAO_NOTAS.findall(conteudo)}
    if secoes:
        limpar = lambda t: BLOCO_VAZIO.sub("", re.sub(r"^<p\s*/>$", "", t, flags=re.M)).strip()
        resumo_novo = limpar(secoes.get("summary", "")) or None
        notas = limpar(secoes.get("notes", ""))
        if notas:
            resumo_novo = f"{resumo_novo}\n\n### Notas\n\n{notas}" if resumo_novo else notas
        transcricao_nova = limpar(secoes.get("transcript", "")) or None
        aviso_novo = None
        if resumo_novo and AVISO_NOTETAKER.search(resumo_novo) and not TITULO_CONTEUDO.search(resumo_novo):
            aviso_novo, resumo_novo = resumo_novo, None
        n = sum(1 for v in (resumo_novo, aviso_novo, transcricao_nova) if v)
        return {
            "titulo": titulo,
            "url": url.group(1) if url else None,
            "wrapper_url": ancestral.group(1) if ancestral else None,
            "wrapper_titulo": ancestral.group(2) if ancestral else None,
            "resumo": NOTA_DE_RODAPE.sub("", resumo_novo) if resumo_novo else None,
            "aviso": aviso_novo,
            "transcricao": transcricao_nova,
            "n_segmentos": n,
            "vazia_na_origem": n == 0,
            "formato_desconhecido": False,
        }

    segmentos = []
    for bruto_segmento in SEPARADOR.split(conteudo):
        limpo = BLOCO_VAZIO.sub("", bruto_segmento)
        # O notetaker indenta o corpo inteiro com um tab de coluna. Tirar só o
        # primeiro nível preserva a indentação real de sub-bullet.
        linhas = [linha[1:] if linha.startswith("\t") else linha
                  for linha in limpo.split("\n")]
        texto = "\n".join(linhas).strip()
        if texto:
            segmentos.append(texto)

    resumo = None
    aviso = None
    restantes = []
    for segmento in segmentos:
        if resumo is None and TITULO_CONTEUDO.search(segmento):
            resumo = segmento
        elif aviso is None and AVISO_NOTETAKER.search(segmento):
            aviso = segmento
        else:
            restantes.append(segmento)

    transcricao = max(restantes, key=len) if restantes else None

    return {
        "titulo": titulo,
        "url": url.group(1) if url else None,
        "wrapper_url": ancestral.group(1) if ancestral else None,
        "wrapper_titulo": ancestral.group(2) if ancestral else None,
        "resumo": NOTA_DE_RODAPE.sub("", resumo) if resumo else None,
        "aviso": aviso,
        "transcricao": transcricao,
        "n_segmentos": len(segmentos),
        # Página que o notetaker criou e nunca preencheu: reunião cancelada, ou
        # gravação que não chegou a começar. Estado legítimo da origem.
        "vazia_na_origem": not segmentos and not formato_desconhecido,
        "formato_desconhecido": formato_desconhecido,
    }


def palavras(texto: str | None) -> int:
    return len(texto.split()) if texto else 0


# --- catálogo -----------------------------------------------------------------


SUFIXO_DATA = re.compile(r"\s+[—–-]\s+\d{1,2}/\d{1,2}/\d{2,4}\s*$")


def normalizar_titulo(titulo: str) -> str:
    """Tira as duas marcas que o Notion prega no mesmo título.

    A nota nativa ganha um ` ‣` no fim; a página-wrapper ganha um
    ` — DD/MM/YYYY`. Medido: comparar título cru casa **zero** de 223 — e o
    resultado não parece defeito, parece uma base sem metadado.
    """
    limpo = (titulo or "").replace("‣", " ")
    return slugify(SUFIXO_DATA.sub("", limpo.strip()))


def instante(iso: str | None) -> str:
    """Timestamp de criação até o segundo, comparável entre as duas pontas.

    O notetaker cria a nota e a wrapper no mesmo instante, e é isso que casa as
    duas — não o título, que difere, nem a data da linha da database, que é o
    dia em que a base foi montada (06/09 para as 112 linhas de uma vez).
    """
    if not iso:
        return ""
    texto = iso.replace("Z", "").replace(" ", "T")
    return texto[:19]


def cmd_catalogo(args) -> int:
    notas = ler_json(CATALOGO_NOTAS)
    linhas_db = ler_json_ou_vazio(CATALOGO_DB)

    # Casamento nota ↔ wrapper. A nota real é filha da página-wrapper e as duas
    # nascem no mesmo instante, pelo mesmo notetaker. Por isso a chave é
    # (título normalizado, dia de criação): título sozinho colide — há sete
    # "Alinhamento Semanal" e quatro "[Orchestration] Daily" na série.
    por_instante: dict[str, list[dict]] = {}
    por_titulo: dict[tuple, list[dict]] = {}
    for linha in linhas_db:
        por_instante.setdefault(instante(linha.get("criado_em")), []).append(linha)
        por_titulo.setdefault(
            (normalizar_titulo(linha.get("titulo", "")), linha.get("data") or ""),
            []).append(linha)

    catalogo = []
    por_chave = {"instante": 0, "titulo+data": 0}
    for nota in notas:
        meta = {}
        origem = None
        candidatas = por_instante.get(instante(nota.get("criado_em"))) or []
        if candidatas:
            meta, origem = candidatas.pop(0), "instante"
        else:
            chave = (normalizar_titulo(nota.get("titulo", "")),
                     data_de(nota.get("criado_em")) or "")
            candidatas = por_titulo.get(chave) or []
            if candidatas:
                meta, origem = candidatas.pop(0), "titulo+data"
        if origem:
            por_chave[origem] += 1
            # A linha já usada sai dos dois índices: sem isto, duas notas do
            # mesmo ritual no mesmo dia herdariam o metadado da mesma wrapper.
            for balde in (por_instante.values(), por_titulo.values()):
                for lista in balde:
                    if meta in lista:
                        lista.remove(meta)
        catalogo.append({
            "page_id": hex32(nota.get("page_id") or nota.get("url", "")),
            "url": nota.get("url"),
            "titulo": nota.get("titulo"),
            "criado_em": nota.get("criado_em"),
            "editado_em": nota.get("editado_em"),
            "data": meta.get("data") or data_de(nota.get("criado_em")),
            "serie": meta.get("serie"),
            "tipo": meta.get("tipo"),
            "idioma": meta.get("idioma"),
            "temas": meta.get("temas") or [],
            "pessoas": meta.get("pessoas") or [],
            "projeto": meta.get("projeto") or [],
            "wrapper_url": meta.get("url"),
            "catalogada": bool(meta),
        })

    # Upsert por `page_id`, nunca reconstrução do zero. No backfill `CATALOGO`
    # ainda não existe (upsert num dict vazio é idêntico a reconstruir); no
    # caminho incremental `CATALOGO_NOTAS` só traz as poucas notas novas do dia
    # — reconstruir do zero apagaria as entradas antigas, curadas ou não.
    existentes = {item["page_id"]: item for item in ler_json_ou_vazio(CATALOGO)}
    novas_ou_atualizadas = {item["page_id"]: item for item in catalogo}
    existentes.update(novas_ou_atualizadas)
    catalogo_final = sorted(
        existentes.values(),
        key=lambda item: (item.get("criado_em") or "", item["page_id"]))

    CATALOGO.parent.mkdir(parents=True, exist_ok=True)
    CATALOGO.write_text(json.dumps(catalogo_final, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")

    casadas = sum(por_chave.values())
    orfas_db = len(linhas_db) - casadas
    print(f"catálogo  {len(catalogo_final)} reuni{'ão' if len(catalogo_final) == 1 else 'ões'}"
          f"  →  {ingest.rel(CATALOGO)}"
          f"  ({len(novas_ou_atualizadas)} nova(s)/atualizada(s) nesta chamada)")
    print(f"  casadas com a database curada   {casadas}"
          f"  ({por_chave['instante']} por instante de criação, "
          f"{por_chave['titulo+data']} por título+data)")
    print(f"  sem metadado curado             {len(catalogo) - casadas}")
    if orfas_db:
        print(f"  ! linhas da database sem nota   {orfas_db}"
              "  (wrapper sem nota nativa correspondente)")
    return 0


# --- plano --------------------------------------------------------------------


def nome_arquivo(item: dict) -> str:
    data = item.get("data") or data_de(item.get("criado_em")) or "sem-data"
    return f"{data}_{slugify(item['titulo'])[:60]}_{curto(item['page_id'])}.md"


def ingeridas() -> dict[str, dict]:
    """page_id → registro do manifest. É o dedup real: sha256 não serve aqui,
    porque o Notion reescreve a nota quando o resumo é regenerado e o mesmo
    encontro voltaria como documento novo."""
    encontrados = {}
    for doc in ingest.estado().values():
        if doc.get("fonte") == "notion" and doc.get("page_id"):
            encontrados[doc["page_id"]] = doc
    return encontrados


def cmd_plano(args) -> int:
    catalogo = ler_json(CATALOGO)
    ja = ingeridas()
    pendentes = [item for item in catalogo if item["page_id"] not in ja]

    if args.tudo:
        pendentes = catalogo

    STAGING.mkdir(parents=True, exist_ok=True)
    lotes = max(1, args.lotes)
    plano = [[] for _ in range(lotes)]
    for posicao, item in enumerate(pendentes):
        plano[posicao % lotes].append({
            "url": item["url"],
            "arquivo": (STAGING / nome_arquivo(item)).as_posix(),
            "titulo": item["titulo"],
        })

    for numero, lote in enumerate(plano, 1):
        destino = STAGING / f"lote-{numero:02d}.json"
        destino.write_text(json.dumps(lote, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")

    print(f"pendentes  {len(pendentes)} de {len(catalogo)}")
    for numero, lote in enumerate(plano, 1):
        if lote:
            print(f"  lote-{numero:02d}.json  {len(lote):>3} reuniões")
    print(f"staging    {ingest.rel(STAGING)}")
    return 0


# --- ingestão -----------------------------------------------------------------


def escrever_normalizado(item: dict, partes: dict, raw_rel: str, raw_id: str) -> Path:
    data = item.get("data") or "sem-data"
    # O id curto no nome não é enfeite: o mesmo ritual gravado duas vezes no
    # mesmo dia ("Guidance de observabilidade - pt.2") daria o mesmo nome, e a
    # segunda gravação apagaria a primeira sem erro nenhum.
    destino = (NORM / data[:7] /
               f"{data}_{slugify(item['titulo'])[:60]}_{curto(item['page_id'])}.md")
    destino.parent.mkdir(parents=True, exist_ok=True)

    casa, trabalho = fuso_duplo(item.get("criado_em"))
    tem_transcricao = bool(partes["transcricao"])

    cabecalho = [
        "---",
        f"title: {yaml_escalar(item['titulo'])}",
        f"date: {yaml_escalar(data)}",
        f"datetime_madrid: {yaml_escalar(casa)}",
        f"datetime_brt: {yaml_escalar(trabalho)}",
        "source: notion-meeting-notes",
        f"notion_page_id: {yaml_escalar(item['page_id'])}",
        f"notion_url: {yaml_escalar(item.get('url'))}",
        f"series: {yaml_escalar(item.get('serie'))}",
        f"type: {yaml_escalar(item.get('tipo'))}",
        f"language: {yaml_escalar(item.get('idioma'))}",
        f"topics: {yaml_lista(item.get('temas'))}",
        f"people: {yaml_lista(item.get('pessoas'))}",
        f"has_summary: {yaml_escalar(bool(partes['resumo']))}",
        f"has_transcript: {yaml_escalar(tem_transcricao)}",
        f"transcript_words: {palavras(partes['transcricao'])}",
        f"raw: {yaml_escalar(raw_rel)}",
        f"raw_id: {yaml_escalar(raw_id)}",
        "---",
        "",
        f"# {item['titulo']}",
        "",
    ]
    corpo = []
    if partes["resumo"]:
        corpo += ["## Resumo", "", partes["resumo"], ""]
    if partes["aviso"]:
        corpo += ["## Aviso do notetaker", "", partes["aviso"], ""]
    if tem_transcricao:
        corpo += ["## Transcrição", "", partes["transcricao"], ""]

    destino.write_text("\n".join(cabecalho + corpo), encoding="utf-8")
    return destino


def cmd_ingerir(args) -> int:
    catalogo = {item["page_id"]: item for item in ler_json(CATALOGO)}
    ja = ingeridas()
    arquivos = sorted(STAGING.glob("*.md"))
    if not arquivos:
        print(f"nada em staging ({ingest.rel(STAGING)})")
        return 0

    novos, pulados, sem_catalogo, vazios, truncados = 0, 0, [], [], []

    for arquivo in arquivos:
        bruto = arquivo.read_text(encoding="utf-8")
        page_id = hex32(arquivo.stem.split("_")[-1]) or hex32(bruto[:400])
        # O nome do arquivo traz só 8 hex; o id inteiro vem do conteúdo.
        completo = URL_PAGINA.search(bruto)
        if completo:
            page_id = hex32(completo.group(1))

        item = catalogo.get(page_id)
        if not item:
            sem_catalogo.append(arquivo.name)
            continue
        if len(bruto.strip()) < 200:
            vazios.append(arquivo.name)
            continue
        # Coleta interrompida no meio da escrita deixa arquivo plausível — com
        # cabeçalho, com resumo, com meia transcrição — e nada acusa. O
        # fechamento `</page>` é a única marca de que o documento chegou
        # inteiro; sem ela o parse funcionaria e a reunião entraria mutilada.
        if not documento_inteiro(bruto):
            truncados.append(arquivo.name)
            continue
        if page_id in ja and not args.forcar:
            pulados += 1
            continue

        partes = separar(bruto)
        data = item.get("data") or "sem-data"
        pasta = RAW / f"{data}_{slugify(item['titulo'])[:60]}"
        pasta.mkdir(parents=True, exist_ok=True)
        alvo = pasta / f"notion-{curto(page_id)}.md"

        if args.simular:
            print(f"  [simulação] {arquivo.name} → {ingest.rel(alvo)}"
                  f"  resumo={'sim' if partes['resumo'] else 'não'}"
                  f"  transcrição={palavras(partes['transcricao'])} palavras")
            continue

        alvo.write_text(bruto, encoding="utf-8")
        digest = ingest.sha256_de(alvo)
        # Reingestão (`--forcar`) é o MESMO documento outra vez, então herda o id.
        # Sem isto `id_de` desvia da colisão e cria `…-2`: dois registros para um
        # arquivo só, o antigo preso ao sha que acabou de ser substituído — e o
        # `verify` acusa adulteração de um original que ninguém adulterou. Foi o
        # que empurrou uma correção anterior a apagar a linha velha do manifest,
        # trocando um log honesto por um estado limpo.
        anterior = ja.get(page_id) or {}
        raw_id = anterior.get("id") or ingest.id_de(
            "ata-reuniao", "notion", None, data,
            slugify(item["titulo"])[:40], set(ingest.estado()))
        ingest.registrar({
            "evento": "ingestao",
            "id": raw_id,
            "tipo": "ata-reuniao",
            "fonte": "notion",
            "periodo": data[:7],
            "data": data,
            "arquivo": ingest.rel(alvo),
            "sha256": digest,
            "bytes": alvo.stat().st_size,
            "nome_original": arquivo.name,
            "page_id": page_id,
            "em": ingest.agora_iso(),
        })
        escrever_normalizado(item, partes, ingest.rel(alvo), raw_id)
        # O dedup tem de enxergar o que ESTA execução acabou de gravar. Medido:
        # um coletor gravou o conteúdo de uma reunião no arquivo destinado a
        # outra, e como `ja` era lido uma vez só, o mesmo `page_id` entrou duas
        # vezes no manifest — a segunda linha apontando para o arquivo da
        # primeira. O nome do arquivo de staging não prova nada; a identidade
        # sai do `<page url=...>` de dentro do conteúdo.
        ja[page_id] = {"arquivo": ingest.rel(alvo), "id": raw_id}
        arquivo.unlink()
        novos += 1

    # O ndjson é reconstruído do zero a partir de `_raw/`, nunca acrescentado.
    # Append faria uma segunda passada (ou um `--forcar`) duplicar linha, e
    # linha duplicada não quebra nada — só infla toda contagem derivada dela.
    if novos and not args.simular:
        cmd_reparse(args)

    print(f"ingeridas  {novos}")
    if pulados:
        print(f"  já no manifest, puladas       {pulados}")
    if sem_catalogo:
        print(f"  ! fora do catálogo            {len(sem_catalogo)}: "
              + ", ".join(sem_catalogo[:5]))
    if vazios:
        print(f"  ! curtas demais para ser nota {len(vazios)}: "
              + ", ".join(vazios[:5]))
    if truncados:
        print(f"  ! sem o </page> final, coleta cortada  {len(truncados)}: "
              + ", ".join(truncados[:5]))
        print("    ficaram no staging de propósito — recoletar por cima resolve")
    return 1 if (sem_catalogo or vazios or truncados) else 0


# --- reparse ------------------------------------------------------------------


def cmd_reparse(args) -> int:
    """Reprocessa `_raw/` → `_normalized/` sem tocar no Notion. É o que se roda
    depois de mexer no `separar()`."""
    catalogo = {item["page_id"]: item for item in ler_json(CATALOGO)}
    docs = [doc for doc in ingest.estado().values() if doc.get("fonte") == "notion"]
    if not docs:
        return falhar("nada ingerido do Notion ainda")

    linhas, ausentes = [], []
    for doc in sorted(docs, key=lambda d: d.get("data") or ""):
        caminho = ROOT / doc["arquivo"]
        if not caminho.exists():
            ausentes.append(doc["arquivo"])
            continue
        item = catalogo.get(doc["page_id"])
        if not item:
            ausentes.append(doc["arquivo"])
            continue
        bruto = caminho.read_text(encoding="utf-8")
        partes = separar(bruto)
        normalizado = escrever_normalizado(item, partes, doc["arquivo"], doc["id"])
        linhas.append({
            "page_id": doc["page_id"],
            "titulo": item["titulo"],
            "data": item.get("data"),
            "criado_em": item.get("criado_em"),
            "serie": item.get("serie"),
            "tipo": item.get("tipo"),
            "idioma": item.get("idioma"),
            "temas": item.get("temas") or [],
            "pessoas": item.get("pessoas") or [],
            "tem_resumo": bool(partes["resumo"]),
            "tem_transcricao": bool(partes["transcricao"]),
            "tem_aviso": bool(partes["aviso"]),
            "vazia_na_origem": partes["vazia_na_origem"],
            "formato_desconhecido": partes["formato_desconhecido"],
            "palavras_transcricao": palavras(partes["transcricao"]),
            "palavras_resumo": palavras(partes["resumo"]),
            "raw": doc["arquivo"],
            "raw_id": doc["id"],
            "normalizado": ingest.rel(normalizado),
            "sha256": doc.get("sha256"),
        })

    REUNIOES.parent.mkdir(parents=True, exist_ok=True)
    REUNIOES.write_text(
        "".join(json.dumps(linha, ensure_ascii=False, sort_keys=True) + "\n"
                for linha in sorted(linhas, key=lambda i: i["criado_em"] or "")),
        encoding="utf-8")

    print(f"reprocessadas  {len(linhas)}")
    if ausentes:
        print(f"  ! sem arquivo ou sem catálogo  {len(ausentes)}")
        return 1
    return 0


# --- auditar ------------------------------------------------------------------
#
# A única conferência que responde "o que está em `_raw/` é o que o Notion
# mandou?". As cinco de `verificar` não respondem: o `sha256` do manifest prova
# que o arquivo não mudou DEPOIS de gravado, não que o que foi gravado é fiel.
# E aqui a cópia passa pela janela de um modelo — o conector entrega o texto ao
# agente, o agente grava —, então o erro de cópia é o modo de falha esperado.
#
# A testemunha é o retorno da ferramenta como o coletor o recebeu, que o harness
# persiste nos transcripts. Ele é lido com `json.loads`, nunca redigitado:
# redigitar 800 KB para medir erro de digitação mede o auditor.
#
# Transcript some com o tempo. Documento sem testemunha não é documento suspeito
# — é documento não auditável, e o comando os conta separado em vez de somar com
# os aprovados.

# O harness troca `/` E `.` por `-` — o ponto de `aurelio.saraiva` incluído.
# Errar a regra não dá erro: dá "sem testemunha" para todo documento, que se lê
# como "os transcripts expiraram" em vez de "o caminho está errado".
TRANSCRIPTS = (Path.home() / ".claude" / "projects" /
               re.sub(r"[/.]", "-", str(ROOT)))
URL_NO_RETORNO = re.compile(
    r'<page url="https://app\.notion\.com/p/([0-9a-f]{32})', re.I)


def _strings(obj):
    """Toda string do evento, desembrulhando JSON aninhado — o retorno do MCP
    chega serializado dentro do campo de texto do `tool_result`."""
    if isinstance(obj, str):
        yield obj
        if obj.lstrip()[:1] in "{[":
            try:
                yield from _strings(json.loads(obj))
            except (json.JSONDecodeError, RecursionError):
                pass
    elif isinstance(obj, dict):
        for valor in obj.values():
            yield from _strings(valor)
    elif isinstance(obj, list):
        for valor in obj:
            yield from _strings(valor)


def retornos_coletados() -> dict[str, str]:
    """page_id → retorno da ferramenta, o mais completo que houver.

    O mais longo ganha: uma coleta interrompida deixa retorno parcial no
    transcript, e o parcial nunca pode ser a régua do inteiro.
    """
    achados: dict[str, str] = {}
    if not TRANSCRIPTS.exists():
        return achados
    for jsonl in sorted(TRANSCRIPTS.rglob("*.jsonl")):
        try:
            linhas = jsonl.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for linha in linhas:
            if "page url=" not in linha:
                continue
            try:
                evento = json.loads(linha)
            except json.JSONDecodeError:
                continue
            for texto in _strings(evento):
                achado = URL_NO_RETORNO.search(texto)
                if achado and documento_inteiro(texto):
                    pid = achado.group(1).lower()
                    if len(texto) > len(achados.get(pid, "")):
                        achados[pid] = texto
    return achados


def cmd_auditar(args) -> int:
    coletados = retornos_coletados()
    arquivos = sorted(RAW.glob("*/notion-*.md"))
    if not arquivos:
        print("nada em _raw/reunioes/")
        return 0

    fieis, divergentes, sem_testemunha = 0, [], 0
    for arquivo in arquivos:
        id8 = arquivo.stem.replace("notion-", "")
        pids = [pid for pid in coletados if pid.endswith(id8)]
        if not pids:
            sem_testemunha += 1
            continue
        origem = coletados[pids[0]]
        atual = arquivo.read_text(encoding="utf-8")
        if atual == origem:
            fieis += 1
        else:
            divergentes.append((arquivo, len(atual) - len(origem)))

    if not TRANSCRIPTS.exists():
        print(f"✘ sem transcripts em {TRANSCRIPTS}")
        print("  Sem a testemunha não há auditoria — e ausência de prova não é "
              "prova de fidelidade.")
        return 1
    print(f"transcripts       {TRANSCRIPTS.name}")
    print(f"fiéis             {fieis}/{fieis + len(divergentes)} auditáveis "
          f"(byte a byte)")
    if sem_testemunha:
        print(f"  sem testemunha  {sem_testemunha} — transcript não guarda o "
              f"retorno; não é divergência, é ausência de prova")
    for arquivo, delta in divergentes:
        print(f"  ✘ {arquivo.parent.name}/{arquivo.name}  {delta:+d} bytes")
    if divergentes:
        print("\n  Reponha pelo caminho normal: grave o retorno do transcript em")
        print(f"  {ingest.rel(STAGING)}/ e rode `ingerir --forcar`. O id é")
        print("  herdado e o manifest ganha um evento novo — nada é apagado.")
        return 1
    return 0


# --- verificar ----------------------------------------------------------------


def cmd_verificar(args) -> int:
    problemas = []
    catalogo = ler_json(CATALOGO) if CATALOGO.exists() else []
    docs = {doc["page_id"]: doc for doc in ingest.estado().values()
            if doc.get("fonte") == "notion" and doc.get("page_id")}
    linhas = []
    if REUNIOES.exists():
        linhas = [json.loads(linha) for linha in
                  REUNIOES.read_text(encoding="utf-8").splitlines() if linha.strip()]
    por_id = {linha["page_id"]: linha for linha in linhas}

    # 1. Cobertura: toda reunião do catálogo virou arquivo.
    faltando = [item for item in catalogo if item["page_id"] not in docs]
    print(f"1. catálogo × manifest      {len(catalogo) - len(faltando)}/{len(catalogo)}")
    if faltando:
        problemas.append(f"{len(faltando)} reuniões do catálogo sem arquivo em _raw/")
        for item in faltando[:5]:
            print(f"   falta  {item.get('data')}  {item['titulo']}")

    # 2. Integridade: o arquivo continua no disco e com o sha do manifest.
    adulterados, sumidos = [], []
    for page_id, doc in docs.items():
        caminho = ROOT / doc["arquivo"]
        if not caminho.exists():
            sumidos.append(doc["arquivo"])
        elif ingest.sha256_de(caminho) != doc.get("sha256"):
            adulterados.append(doc["arquivo"])
    print(f"2. sha256 do _raw/          {len(docs) - len(sumidos) - len(adulterados)}/{len(docs)}")
    if sumidos:
        problemas.append(f"{len(sumidos)} arquivos sumiram do disco")
    if adulterados:
        problemas.append(f"{len(adulterados)} arquivos com sha256 diferente do manifest")

    # 3. Parse: cada bruto tem de render resumo ou transcrição. Zero dos dois é
    #    parser quebrado se passar por "reunião vazia" — e vazio soma zero, que
    #    é justamente o resultado que não levanta suspeita.
    # Reunião de dois minutos não tem resumo nem transcrição de verdade: o
    # notetaker devolve um recado, e isso é estado legítimo. Tratá-la como
    # defeito faria o verificar sair 1 para sempre — e alarme que toca sozinho
    # se aprende a ignorar, junto com o alarme que importa.
    mudos = [linha for linha in linhas if not linha["tem_resumo"]
             and not linha["tem_transcricao"] and not linha.get("tem_aviso")
             and not linha.get("vazia_na_origem")]
    vazias = [linha for linha in linhas if linha.get("vazia_na_origem")]
    formato = [linha for linha in linhas if linha.get("formato_desconhecido")]
    curtas = [linha for linha in linhas if linha.get("tem_aviso")
              and not linha["tem_transcricao"]]
    detalhe = []
    if curtas:
        detalhe.append(f"{len(curtas)} curtas demais")
    if vazias:
        detalhe.append(f"{len(vazias)} vazias na origem")
    print(f"3. parse com conteúdo       {len(linhas) - len(mudos)}/{len(linhas)}"
          + (f"  ({', '.join(detalhe)})" if detalhe else ""))
    for linha in vazias:
        print(f"   vazia  {linha['data']}  {linha['titulo']}")
    if formato:
        problemas.append(f"{len(formato)} arquivos sem a tag <content> — "
                         "o formato do MCP pode ter mudado")
    if mudos:
        problemas.append(f"{len(mudos)} reuniões sem resumo, sem transcrição e sem recado")
        for linha in mudos[:5]:
            print(f"   muda   {linha['data']}  {linha['titulo']}")

    # 4. Normalizado no disco, e bate com o ndjson.
    orfas = [linha for linha in linhas if not (ROOT / linha["normalizado"]).exists()]
    print(f"4. markdown normalizado     {len(linhas) - len(orfas)}/{len(linhas)}")
    if orfas:
        problemas.append(f"{len(orfas)} linhas do ndjson sem markdown no disco")

    # 5. Manifest × ndjson: os dois lados contam a mesma coisa.
    so_manifest = set(docs) - set(por_id)
    so_ndjson = set(por_id) - set(docs)
    print(f"5. manifest × ndjson        {len(set(docs) & set(por_id))} em comum")
    if so_manifest or so_ndjson:
        problemas.append(f"{len(so_manifest)} só no manifest, {len(so_ndjson)} só no ndjson")

    com_transcricao = sum(1 for linha in linhas if linha["tem_transcricao"])
    total_palavras = sum(linha["palavras_transcricao"] for linha in linhas)
    print()
    print(f"   {len(linhas)} reuniões · {com_transcricao} com transcrição · "
          f"{total_palavras:,} palavras".replace(",", "."))

    if problemas:
        print()
        for problema in problemas:
            print(f"   ✘ {problema}")
        return 1
    print("   ✔ sem divergência")
    return 0


# --- índice -------------------------------------------------------------------


def cmd_indice(args) -> int:
    """O índice é a única coisa desta fonte que entra em `memory/`: metadado e
    ponteiro, nunca fala de ninguém. Transcrição literal de terceiro fica em
    `_normalized/`, onde o RAG não alcança."""
    if not REUNIOES.exists():
        return falhar("sem _normalized/reunioes/notion/reunioes.ndjson — rode ingerir")
    linhas = [json.loads(linha) for linha in
              REUNIOES.read_text(encoding="utf-8").splitlines() if linha.strip()]
    if not linhas:
        return falhar("ndjson vazio")

    linhas.sort(key=lambda item: (item.get("data") or "", item.get("criado_em") or ""),
                reverse=True)
    datas = [linha["data"] for linha in linhas if linha.get("data")]
    com_transcricao = sum(1 for linha in linhas if linha["tem_transcricao"])
    palavras_total = sum(linha["palavras_transcricao"] for linha in linhas)

    por_serie: dict[str, int] = {}
    for linha in linhas:
        por_serie[linha.get("serie") or "— sem série"] = \
            por_serie.get(linha.get("serie") or "— sem série", 0) + 1

    texto = [
        "---",
        "title: Índice de reuniões do Notion",
        f"updated: {datetime.now(TZ_CASA).strftime('%Y-%m-%d')}",
        "source: notion-meeting-notes",
        f"count: {len(linhas)}",
        "---",
        "",
        "# Índice de reuniões — notas do Notion",
        "",
        f"{len(linhas)} reuniões entre **{min(datas)}** e **{max(datas)}**, "
        f"{com_transcricao} com transcrição ({palavras_total:,} palavras)."
        .replace(",", "."),
        "",
        "O conteúdo — resumo e transcrição — vive em `_normalized/reunioes/notion/`, "
        "e o original que o Notion devolveu em `_raw/reunioes/`. Aqui só metadado: "
        "transcrição literal de terceiro não entra em `memory/`.",
        "",
        "## Por série",
        "",
        "| Série | Reuniões |",
        "|---|---:|",
    ]
    for serie, quantidade in sorted(por_serie.items(), key=lambda par: -par[1]):
        texto.append(f"| {serie} | {quantidade} |")

    texto += ["", "## Linha do tempo", "",
              "| Data | Reunião | Tipo | Transcrição | Arquivo |",
              "|---|---|---|---:|---|"]
    for linha in linhas:
        marca = f"{linha['palavras_transcricao']:,}".replace(",", ".") \
            if linha["tem_transcricao"] else "—"
        titulo = (linha["titulo"] or "").replace("|", "\\|")
        texto.append(
            f"| {linha.get('data') or '—'} | {titulo} | {linha.get('tipo') or '—'} "
            f"| {marca} | [`{Path(linha['normalizado']).name}`]"
            f"(/{linha['normalizado']}) |")

    INDICE.parent.mkdir(parents=True, exist_ok=True)
    INDICE.write_text("\n".join(texto) + "\n", encoding="utf-8")
    print(f"índice  {len(linhas)} reuniões  →  {ingest.rel(INDICE)}")
    return 0


# --- cli ----------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Notas de reunião do Notion → _raw/ e _normalized/. "
                    "Sem rede: quem busca é o agente, via MCP.")
    sub = parser.add_subparsers(dest="comando", required=True)

    sub.add_parser("catalogo", help="junta os dois catálogos do staging e casa "
                                    "nota ↔ metadado curado").set_defaults(func=cmd_catalogo)

    plano = sub.add_parser("plano", help="divide o que falta buscar em lotes de trabalho")
    plano.add_argument("--lotes", type=int, default=6)
    plano.add_argument("--tudo", action="store_true",
                       help="replaneja tudo, inclusive o já ingerido")
    plano.set_defaults(func=cmd_plano)

    ingerir = sub.add_parser("ingerir", help="staging → _raw/ + manifest + _normalized/")
    ingerir.add_argument("--simular", action="store_true")
    ingerir.add_argument("--forcar", action="store_true",
                         help="reingere page_id já no manifest")
    ingerir.set_defaults(func=cmd_ingerir)

    sub.add_parser("reparse", help="reprocessa _raw/ → _normalized/, sem rede"
                   ).set_defaults(func=cmd_reparse)
    sub.add_parser("verificar", help="as cinco conferências").set_defaults(func=cmd_verificar)
    sub.add_parser("auditar", help="_raw/ × retorno do MCP nos transcripts — "
                                   "a cópia é fiel?").set_defaults(func=cmd_auditar)
    sub.add_parser("indice", help="gera memory/trabalho/reunioes/indice.md"
                   ).set_defaults(func=cmd_indice)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
