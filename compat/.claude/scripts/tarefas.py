#!/usr/bin/env python3
"""Gestão de tarefas no GitHub Projects v2 — a fonte da verdade do que precisa ser feito.

O sistema de registro é o projeto `Personal TaskList` (`users/aureliosaraiva/projects/1`),
alimentado por issues do repositório privado `aureliosaraiva/second-brain`. Issue, e não
item de rascunho, porque rascunho não aceita label, não aparece em `gh issue list`, não
recebe comentário e não fecha por commit — e as quatro coisas são usadas aqui.

Duas superfícies de classificação, e isso é deliberado:

- **label** (`area:*`, `tipo:*`) é o que responde barato, por `gh issue list`, sem tocar
  na API do Projects;
- **campo do projeto** (`Área`, `Prioridade`, `Prazo`, `Esforço`, `Status`, `Origem`) é o
  que as views agrupam, ordenam e filtram.

`Área` vive nos dois lugares. Duplicação só é segura com **um escritor** — este arquivo —
e com **conferência**: `doctor` acusa divergência entre a label e o campo, e `--reparar`
a resolve pelo campo. Sem a conferência, a duplicação seria o começo de duas taxonomias.

Sem dependência nova: stdlib mais o `gh`, que o projeto já usa e já autentica.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field as dc_field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

# ─────────────────────────────────────────────────────────────────────────────
# Configuração
# ─────────────────────────────────────────────────────────────────────────────

from sb_paths import setting  # noqa: E402

# Repositório das issues e projeto: configuração do workspace
# (SECOND_BRAIN_TASKS_REPO="dono/repo", SECOND_BRAIN_TASKS_PROJECT_NUMBER).
REPO = setting("TASKS_REPO")
OWNER = REPO.split("/")[0] if REPO else ""
PROJECT_NUMBER = int(setting("TASKS_PROJECT_NUMBER", "1"))
PROJETO_URL = f"https://github.com/users/{OWNER}/projects/{PROJECT_NUMBER}"

TZ_CASA = ZoneInfo("Europe/Madrid")
TZ_TRABALHO = ZoneInfo("America/Sao_Paulo")

from sb_paths import vault_root  # noqa: E402

RAIZ = vault_root()
ESTADO = RAIZ / ".claude" / "data" / "state"
CACHE_SCHEMA = ESTADO / "tarefas-schema.json"

# ─────────────────────────────────────────────────────────────────────────────
# Taxonomia — a única definição. Label e campo derivam daqui.
# ─────────────────────────────────────────────────────────────────────────────

# slug → (rótulo do campo `Área`, cor da label, descrição)
AREAS: dict[str, tuple[str, str, str]] = {
    "creditas": ("Creditas", "1d76db", "Trabalho — Creditas"),
    "pessoal": ("Pessoal", "0e8a16", "Vida pessoal e administrativa"),
    "conteudo": ("Conteúdo", "b60205", "Post, artigo, palestra, publicação"),
    "cerebro": ("Cérebro", "5319e7", "O próprio segundo cérebro — cofre, agente, scripts"),
    "financas": ("Finanças", "fbca04", "Ledger, extrato, conciliação, imposto"),
    "saude": ("Saúde", "d4c5f9", "Exercício, consulta, sono, rotina"),
    "familia": ("Família", "f9a8d4", "Sofia, casa, viagem, presença"),
}

# slug → (cor, descrição)
TIPOS: dict[str, tuple[str, str]] = {
    "tarefa": ("c5def5", "Ação concreta com fim definido"),
    "ideia": ("bfd4f2", "Ainda não é compromisso — precisa de triagem"),
    "decisao": ("d93f0b", "Precisa de posição dele, não de execução"),
    "leitura": ("c2e0c6", "Ler, estudar, assistir"),
    "bug": ("e11d21", "Algo do sistema dele quebrado"),
    "recorrente": ("fef2c0", "Volta sozinho — mensal, semanal"),
}

# Marcadores soltos, ortogonais à área e ao tipo.
MARCADORES: dict[str, tuple[str, str]] = {
    "rapido": ("0e8a16", "Fecha em 15 minutos ou menos"),
    "bloqueado": ("b60205", "Impedido por algo fora do controle dele"),
    "espelho": ("ededed", "Reflexo de um item que vive em outro sistema — não editar o título aqui"),
}

# Formato de peça de conteúdo. Só se aplica a `area:conteudo`, e é o que decide o
# esqueleto do Google Doc — as duas skills de escrita pedem estruturas diferentes.
FORMATOS: dict[str, tuple[str, str]] = {
    "post": ("0a66c2", "Post curto para LinkedIn — 500 a 1.300 caracteres"),
    "artigo": ("6e5494", "Artigo técnico opinativo — ~4.200 palavras"),
}

# A área cujas tarefas exigem um Google Doc vinculado, e o tipo que fica de fora.
# Ideia ainda não é peça: criar documento para toda ideia capturada encheria o Drive
# de esqueleto vazio, e o documento deixaria de significar "isto está sendo escrito".
AREA_COM_DOC = "conteudo"
TIPO_SEM_DOC = "ideia"

STATUS = ["Inbox", "Próximas", "Em andamento", "Aguardando", "Concluído"]
STATUS_CORES = ["GRAY", "BLUE", "YELLOW", "ORANGE", "GREEN"]
STATUS_DESC = [
    "Capturado, ainda não triado",
    "Triado — vai acontecer",
    "Em execução agora",
    "Esperando terceiro, prazo ou resposta",
    "Feito",
]
STATUS_ABERTOS = ["Inbox", "Próximas", "Em andamento", "Aguardando"]
STATUS_FEITO = "Concluído"

PRIORIDADES = ["P0", "P1", "P2", "P3"]
PRIORIDADE_CORES = ["RED", "ORANGE", "YELLOW", "GRAY"]
PRIORIDADE_DESC = [
    "Agora — atravessa o resto do dia",
    "Esta semana",
    "Este mês",
    "Algum dia — sem compromisso de data",
]

ESFORCOS = ["XS", "S", "M", "L", "XL"]
ESFORCO_CORES = ["GREEN", "BLUE", "YELLOW", "ORANGE", "RED"]
ESFORCO_DESC = ["< 15 min", "até 1h", "meio dia", "alguns dias", "semanas"]

# Campos do projeto que este CLI governa. `nome` é o nome final; `de` é o nome que o
# template padrão do GitHub usa, e existe para o bootstrap renomear em vez de criar um
# campo duplicado ao lado do que já está lá.
CAMPOS_SINGLE_SELECT = {
    "Status": {"de": "Status", "opcoes": STATUS, "cores": STATUS_CORES, "desc": STATUS_DESC},
    "Prioridade": {
        "de": "Priority",
        "opcoes": PRIORIDADES,
        "cores": PRIORIDADE_CORES,
        "desc": PRIORIDADE_DESC,
    },
    "Esforço": {"de": "Size", "opcoes": ESFORCOS, "cores": ESFORCO_CORES, "desc": ESFORCO_DESC},
    "Área": {
        "de": None,
        "opcoes": [v[0] for v in AREAS.values()],
        "cores": ["BLUE", "GREEN", "RED", "PURPLE", "YELLOW", "PINK", "ORANGE"],
        "desc": [v[2] for v in AREAS.values()],
    },
}
CAMPO_PRAZO = {"nome": "Prazo", "de": "Target date", "tipo": "DATE"}
CAMPO_ORIGEM = {"nome": "Origem", "de": None, "tipo": "TEXT"}
CAMPO_DOCUMENTO = {"nome": "Documento", "de": None, "tipo": "TEXT"}

AREA_POR_ROTULO = {v[0]: k for k, v in AREAS.items()}


class Erro(Exception):
    """Falha esperada — mensagem para humano, sem stack trace."""


# ─────────────────────────────────────────────────────────────────────────────
# Transporte
# ─────────────────────────────────────────────────────────────────────────────


def _gh(args: list[str], entrada: str | None = None) -> str:
    if not shutil.which("gh"):
        raise Erro("`gh` não está no PATH. Instale com `brew install gh`.")
    proc = subprocess.run(
        ["gh", *args],
        input=entrada,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        saida = (proc.stderr or proc.stdout).strip()
        if "INSUFFICIENT_SCOPES" in saida or "read:project" in saida:
            raise Erro(
                "O token do `gh` não tem o escopo `project`.\n"
                "  A API do Projects v2 exige `read:project` para ler e `project` para escrever.\n"
                "  Gere um PAT novo em https://github.com/settings/tokens com `repo` + `project`\n"
                "  e atualize onde o GITHUB_TOKEN é exportado."
            )
        raise Erro(f"`gh {' '.join(args)}` falhou:\n{saida}")
    return proc.stdout


def modo() -> str:
    """`projeto` (GraphQL + board) ou `issues` (só REST do repositório).

    Na sessão cloud o proxy do GitHub nega GraphQL e todo caminho fora de
    `repos/<owner>/<repo>/…` — o Projects v2 inteiro fica inalcançável (medido em
    2026-11-01). Ali o CLI opera em modo **issues**: tudo pelo REST do repositório,
    com os campos no bloco `sb:campos` do corpo da issue. `SECOND_BRAIN_TAREFAS_MODO`
    força um dos dois, para teste e para depurar o modo cloud no Mac.
    """
    forcado = os.environ.get("SECOND_BRAIN_TAREFAS_MODO", "").strip()
    if forcado in ("projeto", "issues"):
        return forcado
    # O board do Projects foi aposentado em 2026-11-22 (decisão dele): a fila é o
    # repositório, e o board é o arquivo gerado `memory/tarefas.md`. O modo `projeto`
    # só sobrevive para uma reconciliação manual no Mac, forçada pela variável.
    return "issues"


def _rest(metodo: str, caminho: str, corpo: dict | None = None):
    """Uma chamada REST **escopada no repositório**.

    É o único formato que o proxy da cloud deixa passar, e funciona igual no Mac —
    por isso issue, comentário e label vão sempre por aqui, nos dois modos. Os
    subcomandos `gh issue …` usam GraphQL por baixo e morreriam na cloud.
    """
    args = ["api", "-X", metodo, f"repos/{REPO}/{caminho}"]
    if corpo is not None:
        bruto = _gh([*args, "--input", "-"], entrada=json.dumps(corpo))
    else:
        bruto = _gh(args)
    return json.loads(bruto) if bruto.strip() else None


def _rest_paginado(caminho: str) -> list:
    """Paginação **manual**, por `page=N`.

    `gh api --paginate` segue o `Link` do GitHub, que aponta para
    `repositories/<id>/…` — caminho numérico, que o proxy da cloud recusa (403).
    """
    sep = "&" if "?" in caminho else "?"
    tudo: list = []
    pagina = 1
    while True:
        lote = _rest("GET", f"{caminho}{sep}per_page=100&page={pagina}") or []
        tudo.extend(lote)
        if len(lote) < 100:
            return tudo
        pagina += 1


# ─────────────────────────────────────────────────────────────────────────────
# O bloco de campos — a cópia canônica dos campos, dentro da própria issue
# ─────────────────────────────────────────────────────────────────────────────
#
# O Projects v2 só se alcança por GraphQL, e a cloud não tem GraphQL. Para o ciclo
# agendado continuar sabendo prazo, prioridade e status, os campos passam a viver
# **também** num comentário HTML no fim do corpo da issue, que o GitHub não renderiza.
#
# O bloco é canônico nos dois modos: quem escreve um campo escreve o bloco, e o board
# vira visão. No modo `projeto` o `doctor --reparar` empurra o bloco para o board
# (`projeto-divergente`) e semeia o bloco de quem ainda não tem (`sem-bloco`).
#
# `_semeado` lista os campos que vieram do espelho `memory/tarefas.md` por
# `tarefas.py semear`: eles são palpite datado, e onde o board tiver valor o board
# vence. Escrita de verdade tira o campo da lista.

CAMPOS_BLOCO = ("Status", "Prioridade", "Área", "Esforço", "Prazo", "Origem", "Documento")
RE_BLOCO = re.compile(r"\s*<!-- sb:campos (\{.*?\}) -->\s*", re.S)


BOARD = RAIZ / "memory" / "tarefas.md"
BOARD_SUJO = ESTADO / "tarefas-board-sujo"


def marcar_board_sujo() -> None:
    """Toda escrita numa issue deixa o board gerado defasado.

    Regerar a cada escrita custaria uma listagem completa por captura; a marca deixa o
    `sync.sh finish` regerar uma vez só, no mesmo commit do trabalho.
    """
    try:
        ESTADO.mkdir(parents=True, exist_ok=True)
        BOARD_SUJO.touch()
    except OSError:
        pass  # marca é otimização; sem ela o próximo `resumo` resolve


def ler_bloco(corpo: str | None) -> dict:
    m = RE_BLOCO.search(corpo or "")
    if not m:
        return {}
    try:
        dados = json.loads(m.group(1))
    except json.JSONDecodeError:
        return {}  # bloco corrompido é o mesmo que bloco ausente; o doctor acusa
    return dados if isinstance(dados, dict) else {}


def com_bloco(corpo: str | None, bloco: dict) -> str:
    """O corpo com o bloco trocado (ou acrescentado), sempre no fim.

    `>` sai escapado: um `-->` dentro de um valor fecharia o comentário HTML e o
    resto do JSON apareceria na issue.
    """
    sem = RE_BLOCO.sub("\n", corpo or "").rstrip()
    js = json.dumps(bloco, ensure_ascii=False, sort_keys=True).replace(">", "\\u003e")
    return f"{sem}\n\n<!-- sb:campos {js} -->" if sem else f"<!-- sb:campos {js} -->"


def campos_do_bloco(bloco: dict) -> dict[str, str]:
    return {c: bloco[c] for c in CAMPOS_BLOCO if bloco.get(c)}


def mesclar(projeto: dict[str, str], bloco: dict) -> dict[str, str]:
    """Campos efetivos: o bloco vence, menos o que é só semente e o board já tem."""
    if not bloco:
        return dict(projeto)
    semeados = set(bloco.get("_semeado") or [])
    efetivo = dict(projeto)
    for c in CAMPOS_BLOCO:
        if c not in bloco or (c in semeados and projeto.get(c)):
            continue
        if bloco[c]:
            efetivo[c] = bloco[c]
        else:
            efetivo.pop(c, None)  # `null` no bloco é limpeza explícita
    return efetivo


MARCA_CICLO = "<!-- sb:ciclo -->"


def comentar(numero: int, corpo: str) -> None:
    """Comenta numa issue **assinando como ciclo**.

    A assinatura existe porque autoria não distingue nada aqui: o CLI usa o
    `GITHUB_TOKEN` dele, então comentário do agente e comentário dele chegam ao
    GitHub com o mesmo `author.login`. Sem uma marca, não há como o ciclo saber
    qual dos dois escreveu o quê — e ler o próprio registro como se fosse
    orientação dele é a forma mais rápida de o agente obedecer a si mesmo.

    A marca é um comentário HTML: o GitHub não o renderiza, então ele é invisível
    para quem lê a issue e trivial de detectar para quem a processa.

    **A inversão é deliberada: quem assina é o ciclo, não ele.** Exigir um prefixo
    de quem escreve do celular é fricção no lado errado — a orientação some antes
    de ser escrita. Comentário sem assinatura é dele, por construção.
    """
    _rest("POST", f"issues/{numero}/comments", {"body": f"{corpo.rstrip()}\n\n{MARCA_CICLO}"})


def e_do_ciclo(corpo: str) -> bool:
    return MARCA_CICLO in (corpo or "")


def comentarios_de(numero: int) -> tuple[list[dict], list[dict]]:
    """Devolve (orientações dele, registros do ciclo), em ordem cronológica."""
    dele, ciclo = [], []
    for c in _rest_paginado(f"issues/{numero}/comments"):
        corpo = (c.get("body") or "").strip()
        if not corpo:
            continue
        registro = {"quando": c.get("created_at") or c.get("createdAt", ""), "texto": corpo}
        if e_do_ciclo(corpo):
            registro["texto"] = corpo.replace(MARCA_CICLO, "").rstrip()
            ciclo.append(registro)
        else:
            dele.append(registro)
    return dele, ciclo


def graphql(query: str, variables: dict | None = None) -> dict:
    """Uma chamada GraphQL.

    O corpo vai por stdin, e não pelos `-f` do `gh`: variável de array ou objeto — que é
    o caso de toda mutação de opção de campo — não tem como ser expressa em `-f chave=valor`.
    """
    corpo = json.dumps({"query": query, "variables": variables or {}})
    bruto = _gh(["api", "graphql", "--input", "-"], entrada=corpo)
    try:
        resposta = json.loads(bruto)
    except json.JSONDecodeError as exc:  # pragma: no cover - resposta corrompida
        raise Erro(f"resposta GraphQL ilegível: {bruto[:400]}") from exc
    if "errors" in resposta:
        msgs = "; ".join(e.get("message", "?") for e in resposta["errors"])
        raise Erro(f"GraphQL recusou: {msgs}")
    return resposta["data"]


# ─────────────────────────────────────────────────────────────────────────────
# Schema do projeto
# ─────────────────────────────────────────────────────────────────────────────

Q_SCHEMA = """
query($owner:String!, $number:Int!) {
  user(login:$owner) {
    projectV2(number:$number) {
      id
      title
      url
      fields(first:50) {
        nodes {
          __typename
          ... on ProjectV2FieldCommon { id name dataType }
          ... on ProjectV2SingleSelectField { id name options { id name } }
        }
      }
    }
  }
}
"""


@dataclass
class Schema:
    project_id: str
    url: str
    campos: dict[str, dict] = dc_field(default_factory=dict)

    def campo(self, nome: str) -> dict:
        if nome not in self.campos:
            raise Erro(
                f"o projeto não tem o campo `{nome}`. Rode `tarefas.py bootstrap` — "
                "é ele que cria e renomeia os campos."
            )
        return self.campos[nome]

    def opcao(self, campo: str, valor: str) -> str:
        opcoes = self.campo(campo).get("opcoes", {})
        if valor not in opcoes:
            disponiveis = ", ".join(opcoes) or "nenhuma"
            raise Erro(f"`{valor}` não é opção de `{campo}`. Disponíveis: {disponiveis}")
        return opcoes[valor]

    def to_json(self) -> dict:
        return {"project_id": self.project_id, "url": self.url, "campos": self.campos}


def _ler_schema_remoto() -> Schema:
    dados = graphql(Q_SCHEMA, {"owner": OWNER, "number": PROJECT_NUMBER})
    proj = (dados.get("user") or {}).get("projectV2")
    if not proj:
        raise Erro(f"projeto #{PROJECT_NUMBER} de `{OWNER}` não encontrado.")
    campos: dict[str, dict] = {}
    for no in proj["fields"]["nodes"]:
        if not no or "name" not in no:
            continue
        entrada = {"id": no["id"], "tipo": no.get("dataType", "")}
        if no.get("options") is not None:
            entrada["opcoes"] = {o["name"]: o["id"] for o in no["options"]}
        campos[no["name"]] = entrada
    return Schema(project_id=proj["id"], url=proj["url"], campos=campos)


def carregar_schema(forcar: bool = False) -> Schema:
    """Schema do cache, ou da rede.

    O cache existe porque `pendente`/`hoje` rodam a cada ciclo de heartbeat, e uma
    chamada a menos por ciclo é uma chamada a menos. Ele é invalidado por `bootstrap` e
    por qualquer lookup que não ache o que procura.

    No modo `issues` não há schema remoto a ler: devolve um schema vazio, com a URL do
    board só para os textos de saída.
    """
    if modo() == "issues":
        return Schema(project_id="", url=PROJETO_URL, campos={})
    if not forcar and CACHE_SCHEMA.exists():
        try:
            bruto = json.loads(CACHE_SCHEMA.read_text(encoding="utf-8"))
            return Schema(
                project_id=bruto["project_id"], url=bruto["url"], campos=bruto["campos"]
            )
        except (json.JSONDecodeError, KeyError):
            pass  # cache corrompido é o mesmo que cache ausente
    schema = _ler_schema_remoto()
    gravar_cache(schema)
    return schema


def gravar_cache(schema: Schema) -> None:
    ESTADO.mkdir(parents=True, exist_ok=True)
    CACHE_SCHEMA.write_text(
        json.dumps(schema.to_json(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Bootstrap — labels e campos, idempotente
# ─────────────────────────────────────────────────────────────────────────────

M_UPDATE_FIELD = """
mutation($f:ID!, $nome:String, $opcoes:[ProjectV2SingleSelectFieldOptionInput!]) {
  updateProjectV2Field(input:{fieldId:$f, name:$nome, singleSelectOptions:$opcoes}) {
    projectV2Field {
      ... on ProjectV2SingleSelectField { id name options { id name } }
      ... on ProjectV2FieldCommon { id name }
    }
  }
}
"""

M_CREATE_FIELD = """
mutation($p:ID!, $tipo:ProjectV2CustomFieldType!, $nome:String!,
         $opcoes:[ProjectV2SingleSelectFieldOptionInput!]) {
  createProjectV2Field(input:{projectId:$p, dataType:$tipo, name:$nome,
                              singleSelectOptions:$opcoes}) {
    projectV2Field {
      ... on ProjectV2SingleSelectField { id name options { id name } }
      ... on ProjectV2FieldCommon { id name }
    }
  }
}
"""

# As 10 labels que todo repositório nasce com. Nenhuma descreve trabalho dele, e todas
# competem por espaço com a taxonomia real na hora de escolher.
LABELS_PADRAO = [
    "bug",
    "documentation",
    "duplicate",
    "enhancement",
    "good first issue",
    "help wanted",
    "invalid",
    "question",
    "wontfix",
    "accessibility",
]


def labels_desejadas() -> dict[str, tuple[str, str]]:
    alvo: dict[str, tuple[str, str]] = {}
    for slug, (_rotulo, cor, desc) in AREAS.items():
        alvo[f"area:{slug}"] = (cor, desc)
    for slug, (cor, desc) in TIPOS.items():
        alvo[f"tipo:{slug}"] = (cor, desc)
    for slug, (cor, desc) in MARCADORES.items():
        alvo[slug] = (cor, desc)
    for slug, (cor, desc) in FORMATOS.items():
        alvo[f"formato:{slug}"] = (cor, desc)
    return alvo


def cmd_bootstrap(args) -> int:
    if modo() == "issues":
        raise Erro(
            "`bootstrap` mexe nos campos do projeto, que só se alcança por GraphQL — e a\n"
            "  sessão cloud não tem GraphQL. Rode no Mac (modo `projeto`)."
        )
    simular = args.simular
    prefixo = "[simulação] " if simular else ""

    # ── labels ────────────────────────────────────────────────────────────────
    existentes = json.loads(
        _gh(["label", "list", "--repo", REPO, "--limit", "200", "--json", "name,color,description"])
    )
    por_nome = {l["name"]: l for l in existentes}
    alvo = labels_desejadas()

    criadas = atualizadas = removidas = 0
    for nome, (cor, desc) in alvo.items():
        atual = por_nome.get(nome)
        if atual is None:
            print(f"{prefixo}label nova: {nome}")
            criadas += 1
            if not simular:
                _gh(["label", "create", nome, "--repo", REPO, "--color", cor, "--description", desc])
        elif atual["color"].lower() != cor.lower() or (atual["description"] or "") != desc:
            print(f"{prefixo}label ajustada: {nome}")
            atualizadas += 1
            if not simular:
                _gh(
                    ["label", "edit", nome, "--repo", REPO, "--color", cor, "--description", desc]
                )

    if not args.manter_padrao:
        for nome in LABELS_PADRAO:
            if nome in por_nome and nome not in alvo:
                em_uso = json.loads(
                    _gh(
                        [
                            "issue",
                            "list",
                            "--repo",
                            REPO,
                            "--state",
                            "all",
                            "--label",
                            nome,
                            "--limit",
                            "1",
                            "--json",
                            "number",
                        ]
                    )
                )
                if em_uso:
                    print(f"  ! label padrão `{nome}` está em uso — mantida")
                    continue
                print(f"{prefixo}label padrão removida: {nome}")
                removidas += 1
                if not simular:
                    _gh(["label", "delete", nome, "--repo", REPO, "--yes"])

    # ── campos do projeto ─────────────────────────────────────────────────────
    schema = _ler_schema_remoto()
    campos_tocados = 0

    for nome, spec in CAMPOS_SINGLE_SELECT.items():
        opcoes_payload = [
            {"name": o, "color": c, "description": d}
            for o, c, d in zip(spec["opcoes"], spec["cores"], spec["desc"])
        ]
        atual = schema.campos.get(nome)
        origem = schema.campos.get(spec["de"]) if spec["de"] else None

        if atual is None and origem is None:
            print(f"{prefixo}campo novo: {nome} ({', '.join(spec['opcoes'])})")
            campos_tocados += 1
            if not simular:
                graphql(
                    M_CREATE_FIELD,
                    {
                        "p": schema.project_id,
                        "tipo": "SINGLE_SELECT",
                        "nome": nome,
                        "opcoes": opcoes_payload,
                    },
                )
            continue

        campo = atual or origem
        renomear = nome if campo is origem and atual is None else None
        if list((campo.get("opcoes") or {}).keys()) == spec["opcoes"] and renomear is None:
            continue
        rotulo = f"renomeado de `{spec['de']}` e " if renomear else ""
        print(f"{prefixo}campo {rotulo}com opções reescritas: {nome}")
        campos_tocados += 1
        if not simular:
            graphql(
                M_UPDATE_FIELD,
                {"f": campo["id"], "nome": renomear, "opcoes": opcoes_payload},
            )

    for spec in (CAMPO_PRAZO, CAMPO_ORIGEM, CAMPO_DOCUMENTO):
        nome, de, tipo = spec["nome"], spec["de"], spec["tipo"]
        if nome in schema.campos:
            continue
        if de and de in schema.campos:
            print(f"{prefixo}campo renomeado de `{de}`: {nome}")
            campos_tocados += 1
            if not simular:
                graphql(M_UPDATE_FIELD, {"f": schema.campos[de]["id"], "nome": nome, "opcoes": None})
        else:
            print(f"{prefixo}campo novo: {nome} ({tipo})")
            campos_tocados += 1
            if not simular:
                graphql(
                    M_CREATE_FIELD,
                    {"p": schema.project_id, "tipo": tipo, "nome": nome, "opcoes": None},
                )

    if not simular:
        gravar_cache(_ler_schema_remoto())

    print(
        f"\nlabels: {criadas} criadas, {atualizadas} ajustadas, {removidas} removidas · "
        f"campos tocados: {campos_tocados}"
    )
    if simular:
        print("nada foi gravado — tire o `--simular` para aplicar")
    return 0


# ─────────────────────────────────────────────────────────────────────────────
# Itens
# ─────────────────────────────────────────────────────────────────────────────

Q_ITENS = """
query($p:ID!, $cursor:String) {
  node(id:$p) {
    ... on ProjectV2 {
      items(first:100, after:$cursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          content {
            __typename
            ... on Issue {
              id number title url state closedAt createdAt body
              labels(first:30) { nodes { name } }
            }
            ... on DraftIssue { id title }
          }
          fieldValues(first:30) {
            nodes {
              __typename
              ... on ProjectV2ItemFieldSingleSelectValue {
                name field { ... on ProjectV2FieldCommon { name } }
              }
              ... on ProjectV2ItemFieldDateValue {
                date field { ... on ProjectV2FieldCommon { name } }
              }
              ... on ProjectV2ItemFieldTextValue {
                text field { ... on ProjectV2FieldCommon { name } }
              }
            }
          }
        }
      }
    }
  }
}
"""

M_ADD_ITEM = """
mutation($p:ID!, $c:ID!) {
  addProjectV2ItemById(input:{projectId:$p, contentId:$c}) { item { id } }
}
"""

M_SET_SELECT = """
mutation($p:ID!, $i:ID!, $f:ID!, $o:String!) {
  updateProjectV2ItemFieldValue(input:{projectId:$p, itemId:$i, fieldId:$f,
                                       value:{singleSelectOptionId:$o}}) { projectV2Item { id } }
}
"""

M_SET_DATE = """
mutation($p:ID!, $i:ID!, $f:ID!, $d:Date!) {
  updateProjectV2ItemFieldValue(input:{projectId:$p, itemId:$i, fieldId:$f,
                                       value:{date:$d}}) { projectV2Item { id } }
}
"""

M_SET_TEXT = """
mutation($p:ID!, $i:ID!, $f:ID!, $t:String!) {
  updateProjectV2ItemFieldValue(input:{projectId:$p, itemId:$i, fieldId:$f,
                                       value:{text:$t}}) { projectV2Item { id } }
}
"""

M_CLEAR = """
mutation($p:ID!, $i:ID!, $f:ID!) {
  clearProjectV2ItemFieldValue(input:{projectId:$p, itemId:$i, fieldId:$f}) {
    projectV2Item { id }
  }
}
"""


@dataclass
class Item:
    item_id: str
    numero: int | None
    titulo: str
    url: str
    estado: str  # OPEN | CLOSED
    labels: list[str]
    campos: dict[str, str]
    criado: str = ""
    # O bloco `sb:campos` cru, e os campos como o board os tem — os dois só existem
    # para o `doctor` conferir um contra o outro; o resto do CLI lê `campos`.
    bloco: dict = dc_field(default_factory=dict)
    campos_projeto: dict[str, str] = dc_field(default_factory=dict)

    @property
    def status(self) -> str:
        return self.campos.get("Status", "")

    @property
    def prioridade(self) -> str:
        return self.campos.get("Prioridade", "")

    @property
    def area(self) -> str:
        return self.campos.get("Área", "")

    @property
    def prazo(self) -> str:
        return self.campos.get("Prazo", "")

    @property
    def origem(self) -> str:
        return self.campos.get("Origem", "")

    @property
    def documento(self) -> str:
        return self.campos.get("Documento", "")

    @property
    def formato(self) -> str:
        for l in self.labels:
            if l.startswith("formato:"):
                return l[8:]
        return ""

    @property
    def precisa_doc(self) -> bool:
        """Peça de conteúdo exige documento; ideia ainda não é peça."""
        return self.area_label == AREA_COM_DOC and self.tipo != TIPO_SEM_DOC

    @property
    def area_label(self) -> str:
        for l in self.labels:
            if l.startswith("area:"):
                return l[5:]
        return ""

    @property
    def tipo(self) -> str:
        for l in self.labels:
            if l.startswith("tipo:"):
                return l[5:]
        return ""


def _item_de_issue(issue: dict) -> Item:
    """Item a partir do REST: campos só do bloco, com dois fallbacks honestos.

    `Área` cai para a label (as duas superfícies existem justamente por isso), e issue
    fechada sem Status é `Concluído`. Nada mais é inferido: prazo e prioridade que o
    bloco não tem ficam vazios, e o `doctor` acusa `sem-bloco`.
    """
    labels = [l["name"] for l in issue.get("labels") or []]
    bloco = ler_bloco(issue.get("body"))
    campos = campos_do_bloco(bloco)
    if not campos.get("Área"):
        for l in labels:
            if l.startswith("area:") and l[5:] in AREAS:
                campos["Área"] = AREAS[l[5:]][0]
    estado = (issue.get("state") or "open").upper()
    if estado == "CLOSED" and not campos.get("Status"):
        campos["Status"] = STATUS_FEITO
    return Item(
        item_id="",
        numero=issue["number"],
        titulo=issue.get("title", "(sem título)"),
        url=issue.get("html_url", ""),
        estado=estado,
        labels=labels,
        campos=campos,
        criado=issue.get("created_at", ""),
        bloco=bloco,
    )


def buscar_itens(schema: Schema) -> list[Item]:
    if modo() == "issues":
        return [
            _item_de_issue(i)
            for i in _rest_paginado("issues?state=all")
            if "pull_request" not in i  # o endpoint de issues devolve PR junto
        ]
    itens: list[Item] = []
    cursor = None
    while True:
        dados = graphql(Q_ITENS, {"p": schema.project_id, "cursor": cursor})
        bloco = dados["node"]["items"]
        for no in bloco["nodes"]:
            conteudo = no.get("content") or {}
            campos: dict[str, str] = {}
            for fv in no["fieldValues"]["nodes"]:
                nome_campo = (fv.get("field") or {}).get("name")
                if not nome_campo:
                    continue
                valor = fv.get("name") or fv.get("date") or fv.get("text")
                if valor is not None:
                    campos[nome_campo] = valor
            # nome próprio: `bloco` é a página do GraphQL, e o `pageInfo` dela é lido
            # depois do laço — reusar o nome aqui apaga a paginação (F6, 098f7c4)
            bloco_campos = ler_bloco(conteudo.get("body"))
            itens.append(
                Item(
                    item_id=no["id"],
                    numero=conteudo.get("number"),
                    titulo=conteudo.get("title", "(sem título)"),
                    url=conteudo.get("url", ""),
                    estado=conteudo.get("state", "OPEN"),
                    labels=[l["name"] for l in (conteudo.get("labels") or {}).get("nodes", [])],
                    campos=mesclar(campos, bloco_campos),
                    criado=conteudo.get("createdAt", ""),
                    bloco=bloco_campos,
                    campos_projeto=campos,
                )
            )
        if not bloco["pageInfo"]["hasNextPage"]:
            break
        cursor = bloco["pageInfo"]["endCursor"]
    return itens


def item_por_numero(schema: Schema, numero: int, itens: list[Item] | None = None) -> Item:
    for it in itens if itens is not None else buscar_itens(schema):
        if it.numero == numero:
            return it
    if modo() == "issues":
        raise Erro(f"issue #{numero} não existe em {REPO}.")
    raise Erro(f"issue #{numero} não está no projeto. `tarefas.py doctor --reparar` adiciona.")


def validar_valor(campo: str, valor: str | None) -> str | None:
    """A mesma recusa do `schema.opcao`, sem precisar do board."""
    if valor is None:
        return None
    opcoes = {
        "Status": STATUS, "Prioridade": PRIORIDADES, "Esforço": ESFORCOS,
        "Área": [v[0] for v in AREAS.values()],
    }.get(campo)
    if opcoes is not None and valor not in opcoes:
        raise Erro(f"`{valor}` não é opção de `{campo}`. Disponíveis: {', '.join(opcoes)}")
    if campo == "Prazo":
        return validar_data(valor)
    return valor


def gravar_bloco(numero: int, valores: dict[str, str | None], *, semente: bool = False) -> dict:
    """Relê o corpo, troca os campos no bloco e grava. Devolve o bloco novo.

    Relê em vez de usar o corpo que já está em memória porque o corpo pode ter mudado
    desde a listagem — ele edita issue pelo celular —, e sobrescrever com a versão velha
    apagaria a edição dele em silêncio.
    """
    corpo = (_rest("GET", f"issues/{numero}") or {}).get("body") or ""
    bloco = ler_bloco(corpo)
    semeados = set(bloco.get("_semeado") or [])
    for c, v in valores.items():
        bloco[c] = v
        if semente:
            semeados.add(c)
        else:
            semeados.discard(c)
    if semeados:
        bloco["_semeado"] = sorted(semeados)
    else:
        bloco.pop("_semeado", None)
    bloco["_em"] = datetime.now(TZ_CASA).isoformat(timespec="seconds")
    _rest("PATCH", f"issues/{numero}", {"body": com_bloco(corpo, bloco)})
    marcar_board_sujo()
    return bloco


def gravar_campos(schema: Schema, it: Item, valores: dict[str, str | None]) -> None:
    """Escreve campos: no bloco sempre, no board quando o board é alcançável.

    Uma releitura e uma gravação de corpo por chamada, não por campo — por isso recebe
    o lote inteiro.
    """
    valores = {c: validar_valor(c, v) for c, v in valores.items()}
    gravar_bloco(it.numero, valores)
    if modo() == "projeto" and it.item_id:
        for c, v in valores.items():
            definir_campo(schema, it.item_id, c, v)
    for c, v in valores.items():
        if v:
            it.campos[c] = v
        else:
            it.campos.pop(c, None)


def definir_campo(schema: Schema, item_id: str, campo: str, valor: str | None) -> None:
    spec = schema.campo(campo)
    if valor is None:
        graphql(M_CLEAR, {"p": schema.project_id, "i": item_id, "f": spec["id"]})
        return
    if spec.get("opcoes"):
        graphql(
            M_SET_SELECT,
            {
                "p": schema.project_id,
                "i": item_id,
                "f": spec["id"],
                "o": schema.opcao(campo, valor),
            },
        )
    elif spec["tipo"] == "DATE":
        graphql(M_SET_DATE, {"p": schema.project_id, "i": item_id, "f": spec["id"], "d": valor})
    else:
        graphql(M_SET_TEXT, {"p": schema.project_id, "i": item_id, "f": spec["id"], "t": valor})


# ─────────────────────────────────────────────────────────────────────────────
# Helpers de data e apresentação
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Google Docs — a superfície de escrita de conteúdo
# ─────────────────────────────────────────────────────────────────────────────

# O esqueleto não é enfeite: ele carrega para dentro do documento as regras que os
# gates de revisão **não pegam**, porque são da plataforma e não do texto. Custaram um
# post inteiro para serem descobertas, e não adianta estarem só numa skill que ninguém
# lê às 23h no celular.
ESQUELETOS: dict[str, str] = {
    "post": """──────────────────────────────────────────────
Formato: post curto para LinkedIn · skill `post-curto-linkedin`
Tarefa: #{numero} — {url}

TRÊS REGRAS DE PLATAFORMA QUE A REVISÃO NÃO PEGA
  • O LinkedIn NÃO renderiza Markdown. **negrito**, crase e # saem literais.
  • Toda quebra de linha aqui é quebra literal no post. Não quebre no meio da frase.
  • Teto de 3.000 caracteres, e o gancho tem de caber nos ~140 do corte do celular
    (~210 no desktop). Alvo confortável: 500 a 1.300.
──────────────────────────────────────────────

A PERGUNTA QUE ESTE POST RESPONDE
(uma frase. Se outra peça da fila responde à mesma, são a mesma peça escrita duas
vezes — funda ou descarte uma.)


GANCHO — até 140 caracteres, é o que aparece antes do "ver mais"


CORPO


FECHO


PROVA
(número, fonte e link de cada afirmação que não é opinião. Post sem prova é opinião
com cara de dado.)


──────────────────────────────────────────────
ANTES DE PUBLICAR
  [ ] Os quatro gates: conformidade · verdade · voz · qualidade, nessa ordem
  [ ] `scripts/checar_post.py` passou
  [ ] Se há artigo âncora, ele já está publicado — o link vai no 1º comentário
──────────────────────────────────────────────
""",
    "artigo": """──────────────────────────────────────────────
Formato: artigo técnico opinativo, PT-BR, primeira pessoa
Skill: `artigo-tecnico-opinativo`
Tarefa: #{numero} — {url}

O QUE O CORPUS MEDIU — alvo, não regra
  ~4.200 palavras · ~10 seções H2 · ~22 links externos
Adote a estrutura e a disciplina de recibos. Não adote o idioleto de ninguém.
──────────────────────────────────────────────

TESE
(uma frase, explícita. Se você não consegue escrevê-la, ainda não tem artigo.)


POR QUE AGORA
(o que aconteceu que torna isto publicável esta semana e não em qualquer semana)


DESENVOLVIMENTO

##

##

##


RECIBOS
(cada número com fonte e link. O que não tem recibo vira "na minha experiência",
declarado como tal.)


CONCLUSÃO
(termina com a frase que fica)


──────────────────────────────────────────────
ANTES DE PUBLICAR
  [ ] Os quatro gates: conformidade · verdade · voz · qualidade, nessa ordem
  [ ] Tabela? `publicar_artigo.py` a converte em PNG — o Medium não tem tabela
  [ ] Sai na SEXTA anterior ao post que o ancora
──────────────────────────────────────────────
""",
}


def esqueleto_html(titulo: str, formato: str, numero: int, url: str) -> str:
    """O esqueleto como HTML, que o Drive converte em Doc nativo.

    HTML e não markdown: importar markdown quebra o cabeçalho de tabela e escapa o
    negrito (medido em 2026-10-16). Linha que começa com `##` vira H2; o resto,
    parágrafo, com o texto escapado.
    """
    import html  # noqa: PLC0415

    partes = [f"<h1>{html.escape(titulo)}</h1>"]
    for linha in ESQUELETOS[formato].format(titulo=titulo, numero=numero, url=url).splitlines():
        if linha.startswith("##"):
            partes.append(f"<h2>{html.escape(linha.lstrip('#').strip())}</h2>")
        else:
            partes.append(f"<p>{html.escape(linha) or '&nbsp;'}</p>")
    return ("<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head><body>\n"
            + "\n".join(partes) + "\n</body></html>\n")


def documento_pelo_mcp(titulo: str, formato: str, numero: int, url: str) -> dict:
    """Na cloud não há OAuth próprio: o script prepara, o agente sobe (F5).

    O HTML vai para disco e a chamada sai pronta, com o arquivo por referência
    (`sha256:<hex>:<caminho>`) — o conteúdo não passa pela janela do modelo. Depois
    do upload, `tarefas.py doc <n> --vincular <link>` grava o campo e comenta.
    """
    import hashlib  # noqa: PLC0415

    destino = RAIZ / ".claude" / "data" / "tmp" / f"doc-tarefa-{numero}.html"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(esqueleto_html(titulo, formato, numero, url), encoding="utf-8")
    digest = hashlib.sha256(destino.read_bytes()).hexdigest()
    chamada = {"title": titulo, "contentMimeType": "text/html",
               "base64Content": f"sha256:{digest}:{destino.resolve().as_posix()}"}
    print("documento a criar pelo MCP (conta pessoal):")
    print(f"  mcp__Google_Drive__create_file {json.dumps(chamada, ensure_ascii=False)}")
    print(f"  depois: tarefas.py doc {numero} --vincular <viewUrl do retorno>")
    return {"link": None, "arquivo": str(destino), "chamada": chamada}


def criar_documento(titulo: str, formato: str, numero: int, url: str) -> dict:
    """Cria o Google Doc da peça, na conta **pessoal**.

    Conteúdo autoral é dele, não da empresa — e sobrevive a uma saída. É a mesma conta
    que o `publicar_artigo.py` usa, pelo CLI `gsuite`; o conector MCP do Drive só
    alcança a corporativa.

    O import é tardio de propósito: o heartbeat chama `pendente` e `hoje` a cada ciclo,
    e nenhum dos dois deve pagar o carregamento das libs do Google nem falhar quando a
    credencial pessoal estiver vencida.
    """
    if formato not in ESQUELETOS:
        raise Erro(f"`{formato}` não é formato. Use: {', '.join(FORMATOS)}")
    if modo() == "issues":
        return documento_pelo_mcp(titulo, formato, numero, url)
    sys.path.insert(0, str(Path(__file__).resolve().parent / "gsuite"))
    try:
        import gdocs  # noqa: PLC0415
    except ImportError as exc:
        raise Erro(f"não consegui carregar o CLI do Google pessoal: {exc}") from exc
    try:
        return gdocs.create(
            titulo, ESQUELETOS[formato].format(titulo=titulo, numero=numero, url=url)
        )
    except Exception as exc:  # a lib do Google levanta HttpError e amigos
        raise Erro(
            f"o Google recusou a criação do documento: {exc}\n"
            "  Confira a conta pessoal com `gsuite/cli.py auth status` — em modo Testing\n"
            "  o refresh token expira em 7 dias."
        ) from exc


def normalizar_titulo(titulo: str) -> str:
    """Forma de comparação de título, para o dedup.

    Caixa, acento e pontuação saem: o mesmo item relido de um sistema externo volta com
    variação tipográfica — travessão que virou hífen, maiúscula no meio — e nenhuma
    delas significa tarefa diferente.
    """
    import unicodedata

    sem_acento = "".join(
        c for c in unicodedata.normalize("NFD", titulo.casefold())
        if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"[^a-z0-9]+", " ", sem_acento).strip()


def hoje_madrid() -> date:
    return datetime.now(TZ_CASA).date()


def validar_data(texto: str) -> str:
    """Aceita `YYYY-MM-DD`, `hoje`, `amanha` e `+Nd`.

    Data relativa é resolvida no fuso de **residência**, que é onde ele está quando
    digita. Resolver em UTC desloca o dia inteiro em parte do ano.
    """
    t = texto.strip().lower()
    base = hoje_madrid()
    if t == "hoje":
        return base.isoformat()
    if t in ("amanha", "amanhã"):
        return (base + timedelta(days=1)).isoformat()
    m = re.fullmatch(r"\+(\d+)d", t)
    if m:
        return (base + timedelta(days=int(m.group(1)))).isoformat()
    try:
        return date.fromisoformat(texto.strip()).isoformat()
    except ValueError:
        raise Erro(f"data inválida: `{texto}`. Use YYYY-MM-DD, `hoje`, `amanha` ou `+3d`.")


def dias_ate(prazo: str) -> int | None:
    if not prazo:
        return None
    try:
        return (date.fromisoformat(prazo) - hoje_madrid()).days
    except ValueError:
        return None


def faixa(prazo: str) -> str:
    """A faixa temporal de um prazo.

    É o que o heartbeat usa como `bucket`: alerta se repete enquanto a faixa não muda.
    """
    d = dias_ate(prazo)
    if d is None:
        return "sem-prazo"
    if d < 0:
        return "vencido"
    if d == 0:
        return "hoje"
    if d <= 2:
        return "48h"
    if d <= 7:
        return "7d"
    return "distante"


MARCA_FAIXA = {"vencido": "🔴", "hoje": "🟠", "48h": "🟡", "7d": "⚪", "distante": "  ", "sem-prazo": "  "}


def linha(it: Item) -> str:
    f = faixa(it.prazo)
    prazo = ""
    if it.prazo:
        d = dias_ate(it.prazo)
        if d is not None and d < 0:
            prazo = f" · venceu há {-d}d ({it.prazo})"
        elif d == 0:
            prazo = f" · vence hoje ({it.prazo})"
        else:
            prazo = f" · {it.prazo}"
    prio = f"[{it.prioridade}] " if it.prioridade else ""
    area = f" ({it.area})" if it.area else ""
    return f"{MARCA_FAIXA[f]} #{it.numero} {prio}{it.titulo}{area}{prazo}"


ORDEM_STATUS = {s: i for i, s in enumerate(STATUS)}
ORDEM_PRIO = {p: i for i, p in enumerate(PRIORIDADES)}


def ordenar(itens: list[Item]) -> list[Item]:
    """Vencido primeiro, depois prioridade, depois prazo, depois status.

    O prazo vence a prioridade de propósito: uma P2 que venceu ontem já custou mais que
    uma P1 sem data.
    """
    def chave(it: Item):
        d = dias_ate(it.prazo)
        atrasado = 0 if (d is not None and d < 0) else 1
        return (
            atrasado,
            ORDEM_PRIO.get(it.prioridade, len(PRIORIDADES)),
            d if d is not None else 10_000,
            ORDEM_STATUS.get(it.status, len(STATUS)),
            it.numero or 0,
        )

    return sorted(itens, key=chave)


def abertas(itens: list[Item]) -> list[Item]:
    return [i for i in itens if i.estado == "OPEN" and i.status != STATUS_FEITO]


def para_json(it: Item) -> dict:
    return {
        "numero": it.numero,
        "titulo": it.titulo,
        "url": it.url,
        "estado": it.estado,
        "status": it.status,
        "prioridade": it.prioridade,
        "area": it.area,
        "area_label": it.area_label,
        "tipo": it.tipo,
        "prazo": it.prazo,
        "faixa": faixa(it.prazo),
        "origem": it.origem,
        "documento": it.documento,
        "formato": it.formato,
        "labels": it.labels,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Comandos
# ─────────────────────────────────────────────────────────────────────────────


def montar_corpo(*, contexto=None, esperado=None, sugestao=None, links=(),
                 livre=None, origem=None) -> str:
    """O corpo da tarefa, em seções fixas.

    Um corpo que só reconta o que aconteceu obriga quem lê a reconstruir o resto —
    e quem lê é ele, dias depois, sem o contexto que o ciclo tinha na hora. As três
    seções respondem as três perguntas que faltavam: **o que é isso**, **o que
    esperam de mim**, e **por onde eu começo**.

    `## Fonte` existe porque nenhuma delas substitui o original: o ciclo resume, e
    resumo de terceiro não é prova. Sem o link de volta, conferir custa uma busca.
    """
    partes = []
    if contexto:
        partes.append(f"## Contexto\n\n{contexto.strip()}")
    if esperado:
        partes.append(f"## O que se espera de você\n\n{esperado.strip()}")
    if sugestao:
        partes.append(f"## Sugestão\n\n{sugestao.strip()}")
    if links:
        alvos = "\n".join(f"- {l.strip()}" for l in links if l and l.strip())
        if alvos:
            partes.append(f"## Fonte\n\n{alvos}")
    if livre:
        partes.append(livre.strip())
    if origem:
        partes.append(f"_Origem: `{origem}`_")
    return "\n\n".join(partes)


def aplicar_dados(args) -> None:
    """Preenche os campos de texto a partir de um arquivo JSON.

    Existe porque passar parágrafo e URL por `argv` é frágil de um jeito que não
    dá erro: medido três vezes entre 21 e 22/09, o sistema de permissão negou
    `add` por causa do conteúdo de um argumento — uma vez por uma palavra, duas
    pela flag `--link` — **sem registro em `security.log`**. Em sessão viva isso
    custa uma tentativa; em ciclo headless a captura simplesmente não acontece, e
    o ciclo reporta sucesso porque o resto do ciclo correu.

    Com o texto num arquivo, a linha de comando fica curta e sempre igual, que é o
    que o matcher da allowlist consegue casar de forma estável.

    Flag explícita vence o arquivo: o arquivo é a base, não a lei.
    """
    if not getattr(args, "dados", None):
        return
    caminho = Path(args.dados).expanduser()
    if not caminho.is_file():
        raise Erro(f"`--dados {args.dados}` não é arquivo.")
    try:
        bruto = json.loads(caminho.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise Erro(f"`--dados` não é JSON válido: {exc}") from exc
    if not isinstance(bruto, dict):
        raise Erro("`--dados` espera um objeto JSON no topo.")

    conhecidas = {"titulo", "contexto", "esperado", "sugestao", "corpo", "link", "origem",
                  "area", "tipo", "prioridade", "prazo", "esforco", "status", "formato"}
    if desconhecidas := set(bruto) - conhecidas:
        # Chave errada num arquivo é silenciosa: o campo não chega, e a tarefa nasce
        # incompleta sem ninguém notar. Melhor recusar.
        raise Erro(f"`--dados` tem chave que não existe: {', '.join(sorted(desconhecidas))}")

    for chave, valor in bruto.items():
        if getattr(args, chave, None):
            continue
        setattr(args, chave, [valor] if chave == "link" and isinstance(valor, str) else valor)


def cmd_add(args) -> int:
    aplicar_dados(args)
    schema = carregar_schema()

    if args.area not in AREAS:
        raise Erro(f"`{args.area}` não é área. Use: {', '.join(AREAS)}")
    if args.tipo not in TIPOS:
        raise Erro(f"`{args.tipo}` não é tipo. Use: {', '.join(TIPOS)}")
    if args.espelho and not args.origem:
        # Espelho sem origem não tem identidade: não deduplica, não fecha por
        # `fechar-origem`, e o par com o item original fica irrastreável.
        raise Erro("`--espelho` exige `--origem` — é ela que identifica o item lá fora.")

    # Tarefa capturada por ciclo nasce de algo que ele não viu acontecer, e é lida
    # dias depois sem aquele contexto. Sem `--contexto` e `--esperado` ela chega como
    # um título solto, e o custo de reconstruí-la recai justamente sobre quem menos
    # tem o que a gerou. `--origem` é o que marca essa origem indireta.
    #
    # `ideia` fica de fora: ali a captura tem de custar uma linha, e a triagem é dele.
    if args.origem and args.tipo != TIPO_SEM_DOC:
        faltando = [f for f, v in (("--contexto", args.contexto), ("--esperado", args.esperado))
                    if not (v or "").strip()]
        if faltando:
            raise Erro(
                f"tarefa com `--origem` precisa de {' e '.join(faltando)}.\n"
                "  --contexto  o que aconteceu, quem pediu, quando\n"
                "  --esperado  a ação concreta dele, e o que significa estar pronto\n"
                "  --sugestao  por onde começar, ou as opções com o trade-off\n"
                "  --link      de volta à fonte (repetível)\n"
                "  Para captura crua sem isso, `--tipo ideia`."
            )

    # A regra de conteúdo: toda peça nasce com o documento onde ela vai ser escrita.
    # Exigir o formato aqui, antes de tocar no GitHub, é o que evita a tarefa nascer e
    # o documento não — estado que ninguém percebe até a hora de escrever.
    peca_de_conteudo = args.area == AREA_COM_DOC and args.tipo != TIPO_SEM_DOC
    if peca_de_conteudo and not args.formato and not args.documento and not args.sem_doc:
        raise Erro(
            "tarefa de conteúdo precisa de `--formato post|artigo` — é ele que decide o\n"
            "  esqueleto do Google Doc. Use `--documento <url>` para vincular um que já\n"
            "  existe, ou `--sem-doc` se esta peça é exceção (e diga por quê no --corpo)."
        )
    if args.formato and args.area != AREA_COM_DOC:
        raise Erro(f"`--formato` só faz sentido em `--area {AREA_COM_DOC}`.")

    # Dedup — e a chave depende do papel que `--origem` está exercendo, porque ela tem
    # dois, e tratá-los igual perde tarefa em silêncio:
    #
    # - **identidade** (`jira:PESD-88`): o item existe fora e tem uma tarefa só. O
    #   título vem do sistema de origem e pode ser reescrito lá; dedup por origem,
    #   `--espelho`;
    # - **proveniência** (`reuniao:<slug>`, `briefing`): a mesma fonte gera várias
    #   tarefas diferentes. Dedup por origem sozinha engoliria da segunda em diante —
    #   medido semeando o board em 2026-09-18, três tarefas distintas viraram uma.
    #
    # Daí a chave ser (origem, título) por padrão, e só origem com `--espelho`.
    if args.origem:
        alvo = normalizar_titulo(args.titulo)
        for it in buscar_itens(schema):
            if it.estado != "OPEN" or it.origem != args.origem:
                continue
            if args.espelho or normalizar_titulo(it.titulo) == alvo:
                print(f"já existe: #{it.numero} {it.titulo}\n{it.url}")
                return 0

    labels = [f"area:{args.area}", f"tipo:{args.tipo}"]
    if args.rapido:
        labels.append("rapido")
    if args.espelho:
        labels.append("espelho")
    if args.formato:
        labels.append(f"formato:{args.formato}")
    for m in args.marcador or []:
        if m not in MARCADORES:
            raise Erro(f"`{m}` não é marcador. Use: {', '.join(MARCADORES)}")
        labels.append(m)

    corpo = montar_corpo(
        contexto=args.contexto,
        esperado=args.esperado,
        sugestao=args.sugestao,
        links=args.link or [],
        livre=args.corpo,
        origem=args.origem,
    )


    # Os campos nascem no bloco, dentro do próprio corpo: uma chamada cria a issue já
    # completa, e o modo `issues` (cloud) não perde nada que o modo `projeto` grava.
    campos = {"Área": AREAS[args.area][0], "Status": validar_valor("Status", args.status)}
    if args.prioridade:
        campos["Prioridade"] = validar_valor("Prioridade", args.prioridade)
    if args.esforco:
        campos["Esforço"] = validar_valor("Esforço", args.esforco)
    if args.prazo:
        campos["Prazo"] = validar_data(args.prazo)
    if args.origem:
        campos["Origem"] = args.origem
    bloco = dict(campos, _em=datetime.now(TZ_CASA).isoformat(timespec="seconds"))

    criada = _rest("POST", "issues", {
        "title": args.titulo, "body": com_bloco(corpo, bloco), "labels": labels,
    })
    numero, url = criada["number"], criada["html_url"]
    marcar_board_sujo()

    item_id = ""
    if modo() == "projeto":
        item_id = graphql(M_ADD_ITEM, {"p": schema.project_id, "c": criada["node_id"]})[
            "addProjectV2ItemById"]["item"]["id"]
        for c, v in campos.items():
            definir_campo(schema, item_id, c, v)

    print(f"#{numero} criada — {args.titulo}\n{url}")
    if modo() == "issues":
        print("  (modo issues: fora do board até um `doctor --reparar` no Mac)")

    # O documento vem **depois** de a issue existir, e não antes, porque o esqueleto
    # cita o número e a URL dela. Falha aqui não desfaz a tarefa: ela fica sem doc, o
    # `doctor` a acusa, e `tarefas.py doc <n> --criar` conserta.
    doc_url = args.documento
    if not doc_url and peca_de_conteudo and args.formato and not args.sem_doc:
        try:
            doc = criar_documento(args.titulo, args.formato, numero, url)
            doc_url = doc["link"]
            if doc_url:
                print(f"documento: {doc_url}")
        except Erro as exc:
            print(f"! a tarefa foi criada, mas o documento não: {exc}", file=sys.stderr)
            print(f"  conserte com: tarefas.py doc {numero} --criar", file=sys.stderr)
    if doc_url:
        nova = Item(item_id=item_id, numero=numero, titulo=args.titulo, url=url,
                    estado="OPEN", labels=labels, campos=dict(campos))
        gravar_campos(schema, nova, {"Documento": doc_url})
        comentar(numero, f"📄 Rascunho: {doc_url}")
    return 0


def fechar_issue(numero: int) -> None:
    _rest("PATCH", f"issues/{numero}", {"state": "closed", "state_reason": "completed"})
    marcar_board_sujo()


def por_label(numero: int, label: str) -> None:
    _rest("POST", f"issues/{numero}/labels", {"labels": [label]})
    marcar_board_sujo()


def tirar_label(numero: int, label: str) -> None:
    from urllib.parse import quote  # noqa: PLC0415
    _rest("DELETE", f"issues/{numero}/labels/{quote(label, safe='')}")


def cmd_doc(args) -> int:
    """Cria ou vincula o Google Doc de uma tarefa de conteúdo.

    Existe para os dois casos que `add` não cobre: a ideia que foi promovida a peça
    depois, e o documento que já existia antes da tarefa.
    """
    schema = carregar_schema()
    it = item_por_numero(schema, args.numero)

    if args.vincular:
        gravar_campos(schema, it, {"Documento": args.vincular})
        comentar(it.numero, f"📄 Rascunho: {args.vincular}")
        print(f"#{it.numero} → {args.vincular}")
        return 0

    if not args.criar:
        if it.documento:
            print(it.documento)
            return 0
        print(f"#{it.numero} não tem documento. Use `--criar --formato post|artigo`.")
        return 1

    if it.documento and not args.forcar:
        raise Erro(
            f"#{it.numero} já tem documento: {it.documento}\n"
            "  `--forcar` cria outro e substitui o vínculo — o antigo continua no Drive."
        )

    formato = args.formato or it.formato
    if not formato:
        raise Erro("diga o formato: `--formato post` ou `--formato artigo`.")

    doc = criar_documento(it.titulo, formato, it.numero, it.url)
    if formato != it.formato:
        if it.formato:
            tirar_label(it.numero, f"formato:{it.formato}")
        por_label(it.numero, f"formato:{formato}")
    if not doc["link"]:
        return 0  # cloud: o agente sobe e volta com `--vincular`
    gravar_campos(schema, it, {"Documento": doc["link"]})
    comentar(it.numero, f"📄 Rascunho: {doc['link']}")
    print(f"#{it.numero} → {doc['link']}")
    return 0


def _filtrar(itens: list[Item], args) -> list[Item]:
    sel = itens if getattr(args, "todas", False) else abertas(itens)
    if getattr(args, "area", None):
        rotulo = AREAS[args.area][0] if args.area in AREAS else args.area
        sel = [i for i in sel if i.area == rotulo or i.area_label == args.area]
    if getattr(args, "tipo", None):
        sel = [i for i in sel if i.tipo == args.tipo]
    if getattr(args, "status", None):
        sel = [i for i in sel if i.status == args.status]
    if getattr(args, "prioridade", None):
        sel = [i for i in sel if i.prioridade == args.prioridade]
    if getattr(args, "marcador", None):
        sel = [i for i in sel if args.marcador in i.labels]
    if getattr(args, "vencendo", None) is not None:
        limite = args.vencendo
        sel = [i for i in sel if (d := dias_ate(i.prazo)) is not None and d <= limite]
    return sel


def cmd_listar(args) -> int:
    schema = carregar_schema()
    sel = ordenar(_filtrar(buscar_itens(schema), args))

    if args.json:
        print(json.dumps([para_json(i) for i in sel], ensure_ascii=False, indent=2))
        return 0

    if not sel:
        print("nada aberto com esses filtros.")
        return 0

    if args.agrupar:
        chave = {"area": lambda i: i.area or "(sem área)", "status": lambda i: i.status or "(sem status)"}[
            args.agrupar
        ]
        grupos: dict[str, list[Item]] = {}
        for it in sel:
            grupos.setdefault(chave(it), []).append(it)
        for nome in sorted(grupos):
            print(f"\n## {nome} ({len(grupos[nome])})")
            for it in grupos[nome]:
                print(f"  {linha(it)}")
    else:
        for it in sel:
            print(linha(it))
    print(f"\n{len(sel)} item(ns) · {schema.url}")
    return 0


def cmd_hoje(args) -> int:
    """O recorte que o briefing consome: o que exige decisão hoje.

    Vencido, vencendo em até 48h, tudo que está em andamento, e toda P0. Nada mais —
    uma lista que cabe na tela é lida; a completa está em `listar`.
    """
    schema = carregar_schema()
    itens = abertas(buscar_itens(schema))
    sel = [
        i
        for i in itens
        if faixa(i.prazo) in ("vencido", "hoje", "48h")
        or i.status == "Em andamento"
        or i.prioridade == "P0"
    ]
    sel = ordenar(sel)

    if args.json:
        print(json.dumps([para_json(i) for i in sel], ensure_ascii=False, indent=2))
        return 0

    if not sel:
        print("nada exigindo decisão hoje.")
        return 0
    for it in sel:
        print(linha(it))
    return 0


def cmd_pendente(args) -> int:
    """Existe algo vencido ou vencendo? Sai 1 se sim.

    É o gatilho barato do ciclo, no mesmo formato do `nubank.py pendente`: uma pergunta
    de sim ou não, para não pagar coleta quando não há o que reportar.
    """
    schema = carregar_schema()
    sel = [i for i in abertas(buscar_itens(schema)) if faixa(i.prazo) in ("vencido", "hoje", "48h")]
    if not args.quieto:
        if sel:
            for it in ordenar(sel):
                print(linha(it))
        else:
            print("nenhuma tarefa vencida ou vencendo em 48h.")
    return 1 if sel else 0


def cmd_mover(args) -> int:
    schema = carregar_schema()
    it = item_por_numero(schema, args.numero)
    gravar_campos(schema, it, {"Status": args.status})
    print(f"#{it.numero} → {args.status}")
    return 0


def cmd_prioridade(args) -> int:
    schema = carregar_schema()
    it = item_por_numero(schema, args.numero)
    gravar_campos(schema, it, {"Prioridade": args.valor})
    print(f"#{it.numero} → {args.valor}")
    return 0


def cmd_prazo(args) -> int:
    schema = carregar_schema()
    it = item_por_numero(schema, args.numero)
    if args.limpar:
        gravar_campos(schema, it, {"Prazo": None})
        print(f"#{it.numero} — prazo removido")
        return 0
    valor = validar_data(args.data)
    gravar_campos(schema, it, {"Prazo": valor})
    print(f"#{it.numero} → prazo {valor}")
    return 0


def cmd_esforco(args) -> int:
    schema = carregar_schema()
    it = item_por_numero(schema, args.numero)
    gravar_campos(schema, it, {"Esforço": args.valor})
    print(f"#{it.numero} → {args.valor}")
    return 0


def _fechar_item(schema: Schema, it: Item, comentario: str | None) -> None:
    """Fecha a issue **e** grava o Status.

    Os dois passos, sempre, mesmo que o workflow nativo do projeto ("Item closed →
    Done") já faça o segundo. Medido em 2026-09-18: reescrever as opções de um campo
    single-select regenera o ID de **todas** elas, inclusive as de nome inalterado — e
    a API não expõe a que opção o workflow aponta, então não há como conferir se ele
    sobreviveu. Depender dele seria depender de algo que não dá para medir.
    """
    if comentario:
        comentar(it.numero, comentario)
    fechar_issue(it.numero)
    gravar_campos(schema, it, {"Status": STATUS_FEITO})


def cmd_fechar(args) -> int:
    schema = carregar_schema()
    itens = buscar_itens(schema)
    for numero in args.numeros:
        it = item_por_numero(schema, numero, itens)
        _fechar_item(schema, it, args.comentario)
        print(f"#{it.numero} fechada — {it.titulo}")
    return 0


def cmd_fechar_origem(args) -> int:
    """Fecha pelo identificador da origem, sem precisar saber o número da issue.

    É o que permite ao ciclo fechar o espelho de um item externo — `jira:PESD-88` saiu
    para Done lá — sem manter um mapa de correspondência em lugar nenhum.
    """
    schema = carregar_schema()
    alvo = [i for i in abertas(buscar_itens(schema)) if i.origem == args.origem]
    if not alvo:
        print(f"nada aberto com origem `{args.origem}`.")
        return 0
    for it in alvo:
        _fechar_item(schema, it, args.comentario)
        print(f"#{it.numero} fechada — {it.titulo}")
    return 0


def cmd_reabrir(args) -> int:
    schema = carregar_schema()
    it = item_por_numero(schema, args.numero)
    _rest("PATCH", f"issues/{args.numero}", {"state": "open"})
    it.estado = "OPEN"
    gravar_campos(schema, it, {"Status": args.status})
    print(f"#{it.numero} reaberta → {args.status}")
    return 0


def cmd_comentar(args) -> int:
    comentar(args.numero, args.texto)
    print(f"#{args.numero} — comentário gravado")
    return 0


def cmd_ver(args) -> int:
    schema = carregar_schema()
    it = item_por_numero(schema, args.numero)
    dele, ciclo = comentarios_de(it.numero)
    if args.json:
        dados = para_json(it)
        dados["orientacoes"] = dele
        dados["registros"] = ciclo
        print(json.dumps(dados, ensure_ascii=False, indent=2))
        return 0
    print(f"#{it.numero} — {it.titulo}")
    print(f"  {it.url}")
    print(f"  estado    {it.estado}")
    for c in ("Status", "Prioridade", "Área", "Esforço", "Prazo", "Origem", "Documento"):
        if it.campos.get(c):
            print(f"  {c:<9} {it.campos[c]}")
    print(f"  labels    {', '.join(it.labels) or '—'}")

    # A orientação vem antes do registro, e separada dele, porque as duas coisas
    # têm peso diferente: o que ele escreveu direciona a execução; o que o ciclo
    # escreveu é só histórico do que já foi feito.
    if dele:
        print("\n  ── orientação dele ──")
        for c in dele:
            print(f"  [{c['quando'][:10]}]")
            for linha in c["texto"].splitlines():
                print(f"    {linha}")
    if ciclo and args.tudo:
        print("\n  ── registro do ciclo ──")
        for c in ciclo:
            print(f"  [{c['quando'][:10]}] {c['texto'].splitlines()[0][:100]}")
    elif ciclo:
        print(f"\n  ({len(ciclo)} registro(s) do ciclo — `--tudo` para ver)")
    return 0


# ─────────────────────────────────────────────────────────────────────────────
# Conferência
# ─────────────────────────────────────────────────────────────────────────────


def cmd_doctor(args) -> int:
    """As conferências entre repositório, board, bloco e taxonomia.

    Nenhuma delas é hipotética: cada uma cobre um estado que o sistema alcança sozinho —
    issue criada pela UI do GitHub sem passar por aqui, item fechado por commit, campo
    preenchido à mão, espelho cujo original sumiu, tarefa criada na cloud fora do board.

    No modo `issues` o board é inalcançável: as conferências dele (`fora-do-projeto`,
    `projeto-divergente`, semear o bloco a partir do board) só rodam no modo `projeto`.
    """
    no_board = modo() == "projeto"
    schema = carregar_schema(forcar=no_board)
    itens = buscar_itens(schema)
    problemas: list[tuple[str, str, callable]] = []

    def acusar(codigo: str, msg: str, reparo=None):
        problemas.append((codigo, msg, reparo))

    if no_board:
        # 1. issue aberta no repo que não está no projeto — inclusive toda tarefa
        #    criada na cloud. O reparo põe no board **com** os campos do bloco.
        no_projeto = {i.numero for i in itens if i.numero}
        for issue in _rest_paginado("issues?state=open"):
            if "pull_request" in issue or issue["number"] in no_projeto:
                continue
            def reparo(_iss=issue):
                item_id = graphql(M_ADD_ITEM, {"p": schema.project_id, "c": _iss["node_id"]})[
                    "addProjectV2ItemById"]["item"]["id"]
                for c, v in campos_do_bloco(ler_bloco(_iss.get("body"))).items():
                    definir_campo(schema, item_id, c, v)
            acusar("fora-do-projeto", f"#{issue['number']} `{issue['title']}` não está no projeto", reparo)

    for it in itens:
        if it.numero is None:
            acusar("rascunho", f"item de rascunho `{it.titulo}` — rascunho não aceita label", None)
            continue

        # 2. issue fechada com Status ≠ Concluído — o workflow nativo não pegou
        if it.estado == "CLOSED" and it.status != STATUS_FEITO:
            def r(_i=it):
                gravar_campos(schema, _i, {"Status": STATUS_FEITO})
            acusar("fechada-sem-status", f"#{it.numero} está fechada com Status `{it.status or '—'}`", r)

        # 3. Status Concluído com issue aberta
        if it.estado == "OPEN" and it.status == STATUS_FEITO:
            acusar("status-sem-fechar", f"#{it.numero} tem Status `Concluído` mas a issue está aberta",
                   lambda _i=it: fechar_issue(_i.numero))

        if it.estado != "OPEN":
            continue

        # 4. o bloco é a cópia canônica dos campos; issue aberta sem ele é invisível
        #    para o modo `issues`. Só o board sabe semeá-lo.
        semeados = [c for c in it.bloco.get("_semeado") or [] if it.campos_projeto.get(c)]
        if not it.bloco or semeados:
            r = None
            if no_board and it.campos_projeto:
                def r(_i=it):
                    gravar_bloco(_i.numero, {c: _i.campos_projeto.get(c) for c in CAMPOS_BLOCO
                                             if _i.campos_projeto.get(c) or c in _i.bloco})
            elif not no_board and not it.bloco:
                # Board aposentado: os campos que só ele tinha não voltam. O que se sabe
                # (Área pela label) vira bloco, a tarefa cai em Inbox, e a triagem da
                # reflexão decide status, prioridade e prazo como faria com qualquer
                # captura nova. Marcado como semente, para não fingir que foi decidido.
                def r(_i=it):
                    base = {"Status": "Inbox"}
                    if _i.area:
                        base["Área"] = _i.area
                    gravar_bloco(_i.numero, base, semente=True)
            if not it.bloco:
                acusar("sem-bloco", f"#{it.numero} `{it.titulo}` não tem bloco de campos", r)
            else:
                acusar("bloco-semeado", f"#{it.numero} tem {', '.join(semeados)} do espelho; o board manda", r)

        # 5. bloco e board discordam — escrita feita na cloud que o board ainda não viu
        if no_board and it.item_id and it.bloco:
            diverge = {c: v for c, v in it.campos.items()
                       if c in CAMPOS_BLOCO and it.campos_projeto.get(c) != v}
            diverge.update({c: None for c in CAMPOS_BLOCO
                            if it.campos_projeto.get(c) and not it.campos.get(c)})
            if diverge:
                def r(_i=it, _d=diverge):
                    for c, v in _d.items():
                        definir_campo(schema, _i.item_id, c, v)
                acusar("projeto-divergente",
                       f"#{it.numero} board atrás do bloco em {', '.join(sorted(diverge))}", r)

        # 6. a invariante da duplicação: label `area:` e campo `Área` têm de concordar
        rotulo_do_campo = it.area
        slug_do_campo = AREA_POR_ROTULO.get(rotulo_do_campo, "")
        if slug_do_campo and it.area_label and slug_do_campo != it.area_label:
            def r(_i=it, _s=slug_do_campo):
                for l in _i.labels:
                    if l.startswith("area:"):
                        tirar_label(_i.numero, l)
                por_label(_i.numero, f"area:{_s}")
            acusar(
                "area-divergente",
                f"#{it.numero} tem campo `{rotulo_do_campo}` e label `area:{it.area_label}`",
                r,
            )
        elif slug_do_campo and not it.area_label:
            acusar("area-sem-label", f"#{it.numero} tem campo `{rotulo_do_campo}` e nenhuma label de área",
                   lambda _i=it, _s=slug_do_campo: por_label(_i.numero, f"area:{_s}"))
        elif not it.area_label and not slug_do_campo:
            acusar("sem-area", f"#{it.numero} `{it.titulo}` não tem área", None)

        # 7. sem tipo
        if not it.tipo:
            acusar("sem-tipo", f"#{it.numero} `{it.titulo}` não tem tipo", None)

        # 8. sem status — item entrou pelo auto-add e nunca foi triado. Sem bloco no
        #    modo `issues` o status é desconhecido, não ausente: já acusado em 4.
        if not it.status and (no_board or it.bloco):
            def r(_i=it):
                gravar_campos(schema, _i, {"Status": "Inbox"})
            acusar("sem-status", f"#{it.numero} `{it.titulo}` está sem Status", r)

        # 9. peça de conteúdo sem o documento onde ela é escrita.
        #
        # Reparável só quando o formato já está declarado: sem ele não há esqueleto a
        # escolher, e escolher um por inferência produziria um documento com a
        # estrutura errada — que é pior que documento nenhum, porque parece pronto.
        if it.precisa_doc and not it.documento and (no_board or it.bloco):
            reparo_doc = None
            if it.formato:
                def reparo_doc(_i=it):
                    doc = criar_documento(_i.titulo, _i.formato, _i.numero, _i.url)
                    if not doc["link"]:
                        return  # cloud: a chamada foi impressa; `doc --vincular` fecha
                    gravar_campos(schema, _i, {"Documento": doc["link"]})
                    comentar(_i.numero, f"📄 Rascunho: {doc['link']}")
            falta = "" if it.formato else " (e sem `formato:`, então diga qual)"
            acusar(
                "conteudo-sem-doc",
                f"#{it.numero} `{it.titulo}` é peça de conteúdo e não tem Google Doc{falta}",
                reparo_doc,
            )

    if args.json:
        print(
            json.dumps(
                {
                    "total": len(itens),
                    "abertas": len(abertas(itens)),
                    "problemas": [{"codigo": c, "mensagem": m, "reparavel": r is not None}
                                  for c, m, r in problemas],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1 if problemas else 0

    print(f"{len(itens)} item(ns) · {len(abertas(itens))} aberto(s) · modo {modo()}")
    if not problemas:
        print("✔ nenhuma divergência")
        return 0

    reparados = 0
    for codigo, msg, reparo in problemas:
        if args.reparar and reparo is not None:
            reparo()
            reparados += 1
            print(f"✔ reparado [{codigo}] {msg}")
        else:
            marca = "✘" if reparo is None else "!"
            print(f"{marca} [{codigo}] {msg}")

    restantes = len(problemas) - reparados
    if args.reparar:
        print(f"\n{reparados} reparado(s), {restantes} pede(m) decisão dele")
    else:
        reparaveis = sum(1 for _, _, r in problemas if r is not None)
        print(f"\n{len(problemas)} divergência(s) · {reparaveis} resolvida(s) por `--reparar`")
    return 1 if restantes else 0


# ─────────────────────────────────────────────────────────────────────────────
# Resumo para o cofre
# ─────────────────────────────────────────────────────────────────────────────


COLUNAS_BOARD = ["Em andamento", "Próximas", "Aguardando", "Inbox"]


def montar_board(itens: list[Item], agora: datetime) -> str:
    """O board, em markdown: atenção primeiro, depois uma seção por Status.

    Substitui o board do GitHub Projects, aposentado em 2026-11-22 (decisão dele): o
    Projects só se alcança por GraphQL, a cloud não tem GraphQL, e um board que só se
    atualiza quando alguém abre o Mac mente para quem o lê. Este arquivo é gerado a
    cada sessão que mexe em tarefa e vai para o git junto com o trabalho.

    Só metadado: título, área, prioridade, prazo e link. O corpo da issue fica no GitHub.
    """
    abertos = ordenar(abertas(itens))
    atencao = [i for i in abertos if faixa(i.prazo) in ("vencido", "hoje", "48h")
               or i.prioridade == "P0"]
    sem_campos = [i for i in abertos if not i.bloco]

    def lin(it: Item) -> str:
        partes = []
        if it.prioridade:
            partes.append(f"`{it.prioridade}`")
        if it.area:
            partes.append(it.area)
        if it.prazo:
            d = dias_ate(it.prazo)
            partes.append(f"venceu há {-d}d ({it.prazo})" if d is not None and d < 0
                          else f"prazo {it.prazo}")
        if it.documento:
            partes.append(f"[rascunho]({it.documento})")
        extra = f" — {' · '.join(partes)}" if partes else ""
        return f"- [#{it.numero} {it.titulo}]({it.url}){extra}"

    linhas = [
        "---",
        "type: indice",
        "titulo: Board de tarefas",
        "fonte: github-issues",
        f"atualizado: {agora.date().isoformat()}",
        "---",
        "",
        "# Board de tarefas",
        "",
        f"_**Gerado** por `tarefas.py resumo` a partir das issues de "
        f"[`{REPO}`](https://github.com/{REPO}/issues). **Não edite aqui**: a fonte são as "
        "issues, e toda edição manual se perde na próxima regeneração. O board do GitHub "
        "Projects foi aposentado em 2026-11-22; este arquivo é o board._",
        "",
        f"_{len(abertos)} aberta(s) · {len(atencao)} pedindo atenção · gerado "
        f"{agora:%H:%M} Madrid / {agora.astimezone(TZ_TRABALHO):%H:%M} BRT._",
        "",
    ]
    if atencao:
        linhas += ["## ⚠️ Atenção — vencidas, vencendo em 48h e P0", ""]
        linhas += [lin(i) for i in atencao] + [""]
    por_status: dict[str, list[Item]] = {}
    for it in abertos:
        por_status.setdefault(it.status if it.status in COLUNAS_BOARD else "Inbox", []).append(it)
    for col in COLUNAS_BOARD:
        grupo = por_status.get(col, [])
        linhas += [f"## {col} ({len(grupo)})", ""]
        linhas += [lin(i) for i in grupo] if grupo else ["_vazio_"]
        linhas.append("")
    if sem_campos:
        linhas += [
            f"_{len(sem_campos)} issue(s) sem bloco de campos aparecem em Inbox e sem prazo: "
            "os campos delas ficaram no board antigo. `tarefas.py ver <n>` mostra o corpo._",
            "",
        ]
    return "\n".join(linhas)


def cmd_resumo(args) -> int:
    """Regera o board (`memory/tarefas.md`). `--saida -` imprime em vez de gravar."""
    itens = buscar_itens(carregar_schema())
    texto = montar_board(itens, datetime.now(TZ_CASA))
    if args.saida == "-":
        print(texto)
        return 0
    destino = Path(args.saida) if args.saida else BOARD
    if not destino.is_absolute():
        destino = RAIZ / destino
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(texto, encoding="utf-8")
    try:
        BOARD_SUJO.unlink()
    except OSError:
        pass
    rotulo = destino.relative_to(RAIZ) if destino.is_relative_to(RAIZ) else destino
    print(f"{rotulo} — {len(abertas(itens))} aberta(s)")
    return 0


RE_LINHA_ESPELHO = re.compile(
    r"^- \[(?P<titulo>.+)\]\(https://github\.com/[^/]+/[^/]+/issues/(?P<n>\d+)\)"
    r"(?: `(?P<prio>P\d)`)?(?: — (?P<status>[^·\n]+?))?(?: · prazo (?P<prazo>\d{4}-\d{2}-\d{2}))?"
    r"(?: · \[rascunho\]\((?P<doc>[^)]+)\))?\s*$"
)


def ler_espelho(texto: str) -> dict[int, dict[str, str]]:
    """Os campos de cada issue como o espelho `memory/tarefas.md` os registrou."""
    por_numero: dict[int, dict[str, str]] = {}
    area = ""
    for ln in texto.splitlines():
        if ln.startswith("## "):
            area = ln[3:].strip()
            continue
        m = RE_LINHA_ESPELHO.match(ln)
        if not m:
            continue
        campos = {"Área": area} if area in AREA_POR_ROTULO else {}
        for chave, campo in (("prio", "Prioridade"), ("status", "Status"),
                             ("prazo", "Prazo"), ("doc", "Documento")):
            if m.group(chave):
                campos[campo] = m.group(chave).strip()
        if campos.get("Status") not in STATUS:
            campos.pop("Status", None)
        por_numero[int(m.group("n"))] = campos
    return por_numero


def cmd_semear(args) -> int:
    """Semeia o bloco `sb:campos` das issues abertas a partir do espelho do cofre.

    Existe para a cloud nascer sabendo prazo e prioridade: lá o board é inalcançável, e
    o espelho versionado é a única cópia legível dos campos. Os valores são **palpite
    datado** — o espelho tem a data em que foi gerado —, então entram marcados em
    `_semeado`, e onde o board tiver valor o board vence (`doctor` no Mac).

    Só toca issue aberta **sem** bloco. Nunca sobrescreve o que alguém já gravou.
    """
    caminho = Path(args.espelho)
    if not caminho.is_absolute():
        caminho = RAIZ / caminho
    if not caminho.is_file():
        raise Erro(f"espelho não encontrado: {caminho}")
    espelho = ler_espelho(caminho.read_text(encoding="utf-8"))
    alvo = [i for i in abertas(buscar_itens(carregar_schema())) if not i.bloco]
    semeadas = 0
    for it in alvo:
        campos = espelho.get(it.numero)
        if not campos:
            print(f"  #{it.numero} fora do espelho — fica sem bloco · {it.titulo[:60]}")
            continue
        if args.simular:
            print(f"[simulação] #{it.numero} ← {campos}")
        else:
            gravar_bloco(it.numero, campos, semente=True)
            print(f"#{it.numero} ← {', '.join(f'{c}={v}' for c, v in campos.items() if c != 'Documento')}")
        semeadas += 1
    print(f"\n{semeadas} semeada(s) de {len(alvo)} aberta(s) sem bloco")
    return 0


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────


def montar_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tarefas.py",
        description="Gestão de tarefas no GitHub Projects — a fonte da verdade do que precisa ser feito.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            f"áreas:      {', '.join(AREAS)}\n"
            f"tipos:      {', '.join(TIPOS)}\n"
            f"marcadores: {', '.join(MARCADORES)}\n"
            f"formatos:   {', '.join(FORMATOS)}  (só em area=conteudo)\n"
            f"status:     {', '.join(STATUS)}\n"
            f"prioridade: {', '.join(PRIORIDADES)}\n"
            f"esforço:    {', '.join(ESFORCOS)}\n"
        ),
    )
    sub = p.add_subparsers(dest="comando", required=True)

    b = sub.add_parser("bootstrap", help="cria/ajusta labels e campos do projeto (idempotente)")
    b.add_argument("--simular", action="store_true", help="mostra o que faria, sem gravar")
    b.add_argument(
        "--manter-padrao", action="store_true", help="não remove as labels padrão do GitHub"
    )
    b.set_defaults(func=cmd_bootstrap)

    a = sub.add_parser("add", help="cria uma tarefa")
    a.add_argument("titulo")
    a.add_argument("--area", required=True, choices=list(AREAS))
    a.add_argument("--tipo", default="tarefa", choices=list(TIPOS))
    a.add_argument("--prioridade", choices=PRIORIDADES)
    a.add_argument("--prazo", help="YYYY-MM-DD, `hoje`, `amanha` ou `+3d`")
    a.add_argument("--esforco", choices=ESFORCOS)
    a.add_argument("--status", default="Inbox", choices=STATUS)
    a.add_argument("--corpo", help="texto livre extra, depois das seções")
    a.add_argument("--contexto",
                   help="o que aconteceu, quem pediu, quando — obrigatório com --origem")
    a.add_argument("--esperado",
                   help="a ação concreta dele e o que significa estar pronto — "
                        "obrigatório com --origem")
    a.add_argument("--sugestao", help="por onde começar, ou as opções com o trade-off")
    a.add_argument("--link", action="append",
                   help="URL de volta à fonte; repetível")
    a.add_argument("--dados", metavar="ARQUIVO.json",
                   help="lê titulo/contexto/esperado/sugestao/link/corpo de um JSON. "
                        "Use isto em ciclo headless: texto longo e URL em `argv` já foram "
                        "negados pela allowlist três vezes, sem deixar rastro. "
                        "Flag explícita vence o arquivo")
    a.add_argument(
        "--origem",
        help="de onde veio: `jira:PESD-88`, `reuniao:<slug>`, `slack:<ts>`, `briefing`. "
        "Deduplica por (origem, título) — a mesma fonte pode gerar várias tarefas",
    )
    a.add_argument(
        "--espelho",
        action="store_true",
        help="reflexo de item que vive em outro sistema: deduplica só pela origem, "
        "ignorando o título, que pode ser reeditado lá. Marca com `espelho`",
    )
    a.add_argument("--rapido", action="store_true", help="marca como `rapido` (≤ 15 min)")
    a.add_argument("--marcador", action="append", choices=list(MARCADORES))
    a.add_argument(
        "--formato",
        choices=list(FORMATOS),
        help=f"peça de conteúdo: decide o esqueleto do Google Doc, criado junto com a "
        f"tarefa. Obrigatório em `--area {AREA_COM_DOC}`, salvo `--tipo {TIPO_SEM_DOC}`",
    )
    a.add_argument("--documento", help="vincula um Google Doc que já existe, em vez de criar")
    a.add_argument(
        "--sem-doc",
        action="store_true",
        help="exceção explícita: peça de conteúdo sem documento. Diga o porquê no --corpo",
    )
    a.set_defaults(func=cmd_add)

    dc = sub.add_parser("doc", help="cria ou vincula o Google Doc de uma peça de conteúdo")
    dc.add_argument("numero", type=int)
    dc.add_argument("--criar", action="store_true", help="cria o documento com o esqueleto")
    dc.add_argument("--formato", choices=list(FORMATOS))
    dc.add_argument("--vincular", metavar="URL", help="vincula um documento que já existe")
    dc.add_argument("--forcar", action="store_true", help="cria outro mesmo já havendo um")
    dc.set_defaults(func=cmd_doc)

    l = sub.add_parser("listar", help="lista as tarefas")
    l.add_argument("--area", choices=list(AREAS))
    l.add_argument("--tipo", choices=list(TIPOS))
    l.add_argument("--status", choices=STATUS)
    l.add_argument("--prioridade", choices=PRIORIDADES)
    l.add_argument("--marcador", choices=list(MARCADORES))
    l.add_argument("--vencendo", type=int, metavar="N", help="com prazo em até N dias")
    l.add_argument("--todas", action="store_true", help="inclui as concluídas")
    l.add_argument("--agrupar", choices=["area", "status"])
    l.add_argument("--json", action="store_true")
    l.set_defaults(func=cmd_listar)

    h = sub.add_parser("hoje", help="o que exige decisão hoje — vencido, 48h, em andamento, P0")
    h.add_argument("--json", action="store_true")
    h.set_defaults(func=cmd_hoje)

    pe = sub.add_parser("pendente", help="há algo vencido ou vencendo? sai 1 se sim")
    pe.add_argument("--quieto", action="store_true")
    pe.set_defaults(func=cmd_pendente)

    m = sub.add_parser("mover", help="muda o Status")
    m.add_argument("numero", type=int)
    m.add_argument("status", choices=STATUS)
    m.set_defaults(func=cmd_mover)

    pr = sub.add_parser("prioridade", help="muda a Prioridade")
    pr.add_argument("numero", type=int)
    pr.add_argument("valor", choices=PRIORIDADES)
    pr.set_defaults(func=cmd_prioridade)

    pz = sub.add_parser("prazo", help="define ou limpa o Prazo")
    pz.add_argument("numero", type=int)
    pz.add_argument("data", nargs="?", help="YYYY-MM-DD, `hoje`, `amanha` ou `+3d`")
    pz.add_argument("--limpar", action="store_true")
    pz.set_defaults(func=cmd_prazo)

    es = sub.add_parser("esforco", help="define o Esforço")
    es.add_argument("numero", type=int)
    es.add_argument("valor", choices=ESFORCOS)
    es.set_defaults(func=cmd_esforco)

    f = sub.add_parser("fechar", help="fecha a issue e grava Status Concluído")
    f.add_argument("numeros", type=int, nargs="+")
    f.add_argument("--comentario", help="comentário antes de fechar — o porquê")
    f.set_defaults(func=cmd_fechar)

    fo = sub.add_parser("fechar-origem", help="fecha pelo identificador de origem")
    fo.add_argument("origem")
    fo.add_argument("--comentario")
    fo.set_defaults(func=cmd_fechar_origem)

    re_ = sub.add_parser("reabrir", help="reabre uma issue fechada")
    re_.add_argument("numero", type=int)
    re_.add_argument("--status", default="Próximas", choices=STATUS)
    re_.set_defaults(func=cmd_reabrir)

    c = sub.add_parser("comentar", help="comenta numa tarefa")
    c.add_argument("numero", type=int)
    c.add_argument("texto")
    c.set_defaults(func=cmd_comentar)

    v = sub.add_parser("ver", help="detalhe de uma tarefa, com a orientação dele")
    v.add_argument("numero", type=int)
    v.add_argument("--json", action="store_true")
    v.add_argument("--tudo", action="store_true",
                   help="mostra também o registro do ciclo, não só a orientação dele")
    v.set_defaults(func=cmd_ver)

    d = sub.add_parser("doctor", help="as conferências entre repo, board, bloco de campos e taxonomia")
    d.add_argument("--reparar", action="store_true", help="corrige o que é corrigível sozinho")
    d.add_argument("--json", action="store_true")
    d.set_defaults(func=cmd_doctor)

    r = sub.add_parser("resumo", help="regera o board (memory/tarefas.md), que substitui o Projects")
    r.add_argument("--saida", help="caminho do arquivo (padrão memory/tarefas.md); `-` imprime")
    r.set_defaults(func=cmd_resumo)

    se = sub.add_parser("semear", help="semeia o bloco de campos a partir do espelho do cofre")
    se.add_argument("--espelho", default="memory/tarefas.md")
    se.add_argument("--simular", action="store_true")
    se.set_defaults(func=cmd_semear)

    return p


def main(argv: list[str] | None = None) -> int:
    args = montar_parser().parse_args(argv)
    try:
        return args.func(args)
    except Erro as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # pragma: no cover
        return 130


if __name__ == "__main__":
    sys.exit(main())
