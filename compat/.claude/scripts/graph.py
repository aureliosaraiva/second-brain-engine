"""O grafo do cofre — medir, manter e adensar as arestas entre as notas.

O cofre nasceu como coleção de arquivos. Busca semântica (Fase 3) acha a nota
certa quando você sabe o que perguntar; o grafo é o que responde a pergunta que
você **não** sabia fazer — "quem mais estava nessa sala", "o que essa decisão
tocou", "o que anda junto disso". Sem aresta, o cofre é um monte de gaveta.

Cinco superfícies, e nenhuma delas decide nada sozinha:

- `status`      — quantos nós, quantas arestas, quantos órfãos. Grava série
                  temporal: é assim que se vê o cofre ficando mais conectado.
- `orfaos`      — a fila de trabalho. Nota sem nenhuma aresta é conhecimento solto.
- `sugerir`     — usa o índice RAG que já existe para propor aresta que falta:
                  duas notas que o embedding considera vizinhas e que não se
                  linkam. Proposta, nunca escrita automática.
- `crase`       — `memory/x/y.md` entre crases **não é aresta**. Converte para
                  wikilink o que aponta para nota que existe de verdade.
- `derivar`     — gera os nós que o dado já conhece e o vault não tem: pessoa,
                  time e série de reunião, a partir de `_normalized/reunioes/`.

Regra que atravessa tudo: **o que foi escrito à mão nunca é reescrito.** O que
esta ferramenta gera vive entre marcadores (`<!-- grafo:auto -->`), e só esse
bloco é atualizado numa segunda passada.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
DATA = ROOT / ".claude" / "data"
# Versionado (F2 do plano cloud): em .claude/data/ a série zerava a cada
# container, e o "delta desde a última medição" nunca tinha a última. As duas
# contas acrescentam linha; o .gitattributes junta por merge=union.
HISTORICO = ROOT / "state" / "graph-historico.ndjson"

MARCADOR_INICIO = "<!-- grafo:auto -->"
MARCADOR_FIM = "<!-- /grafo:auto -->"

# Árvores que são vault. `_raw/` e `_normalized/` ficam de fora de propósito:
# 4,2 milhões de palavras de transcrição não são nó de grafo, são origem.
ESCOPO = [
    "memory",
    "00-Inbox",
    "01-Projetos",
    "02-Areas",
    "03-Recursos",
    "04-Arquivo",
    "05-Modelos-e-Servicos",
    "Templates",
]
ESCOPO_ARQUIVOS = ["Home.md", "README.md"]

# `SOUL.md` é lido, contado e linkado — mas **nunca escrito**. Um hook já nega
# a escrita quando ela vem do agente; esta ferramenta roda por baixo do hook
# (o comando não cita o arquivo), então a proibição precisa existir aqui também.
# Sem isto, uma migração de sintaxe reescreve a identidade do agente em silêncio.
PROTEGIDOS = {"memory/SOUL.md"}

# O dono do cofre não é nó: ele está em toda reunião, e um nó ligado a tudo
# não distingue nada.
DONO = {"aurelio saraiva", "aurelio", "aurélio saraiva"}

# Sala, squad e tribo aparecem na lista de convidados como se fossem gente.
# Viram nó de time, que é hub melhor que pessoa — não viram pessoa.
PADRAO_TIME = re.compile(
    r"\b(squad|tribe|chapter|team|equipe|guild|c[eé]lula|sala|room|comit[êe]|"
    r"core components|foundation)\b",
    re.I,
)


# --------------------------------------------------------------------------
# Texto: slug, frontmatter, links
# --------------------------------------------------------------------------

def slug(texto: str) -> str:
    """`Eduardo Maçan` -> `eduardo-macan`. É como o Obsidian acha o arquivo."""
    t = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-zA-Z0-9]+", "-", t.lower())
    return re.sub(r"-+", "-", t).strip("-")


def apelido(nome: str) -> tuple[str, str | None]:
    """`Marcelo Rodrigues (Marcelinho)` -> (`Marcelo Rodrigues`, `Marcelinho`).

    O apelido entre parênteses é como as pessoas o chamam, e é assim que ele
    aparece escrito num daily log. Jogar fora quebra o link; deixar dentro do
    nome cria dois nós para a mesma pessoa.
    """
    m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", nome.strip())
    if not m:
        return nome.strip(), None
    return m.group(1).strip(), m.group(2).strip()


_FENCE = re.compile(r"^\s*(```|~~~)")


def sem_codigo(texto: str) -> str:
    """Remove bloco cercado e trecho entre crases.

    Sem isto, um exemplo de wikilink dentro de bloco de código vira aresta de
    verdade — e a documentação do próprio vault passa a inventar relação.
    """
    linhas, dentro, fora = texto.splitlines(), False, []
    for ln in linhas:
        if _FENCE.match(ln):
            dentro = not dentro
            continue
        if not dentro:
            fora.append(ln)
    return re.sub(r"`[^`\n]*`", " ", "\n".join(fora))


_LINK = re.compile(r"\[\[([^\]\[|#]+)(?:#[^\]\[|]*)?(?:\|([^\]\[]*))?\]\]")


def extrair_links(texto: str) -> list[str]:
    """Alvos de wikilink, crus — **com** o caminho quando ele veio escrito.

    `[[00-Inbox/README]]` e `[[README]]` não são a mesma coisa: há seis
    `README.md` no vault. Cortar o caminho aqui funde os seis num nó só, e o
    grafo passa a mostrar uma estrela que não existe.
    """
    alvos = []
    for m in _LINK.finditer(sem_codigo(texto)):
        alvo = m.group(1).strip()
        if alvo.lower().endswith(".md"):
            alvo = alvo[:-3]
        if alvo:
            alvos.append(alvo)
    return alvos


def ler_frontmatter(texto: str) -> dict:
    """Parser mínimo — só `chave: valor` e lista. Sem dependência de YAML."""
    if not texto.startswith("---"):
        return {}
    fim = texto.find("\n---", 3)
    if fim == -1:
        return {}
    meta: dict = {}
    chave_lista = None
    for ln in texto[3:fim].splitlines():
        if not ln.strip():
            continue
        if chave_lista and ln.lstrip().startswith("- "):
            meta.setdefault(chave_lista, []).append(ln.lstrip()[2:].strip().strip("\"'"))
            continue
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", ln)
        if not m:
            continue
        chave, valor = m.group(1).strip(), m.group(2).strip()
        if not valor:
            chave_lista = chave
            meta[chave] = []
            continue
        chave_lista = None
        if valor.startswith("[") and valor.endswith("]"):
            meta[chave] = [v.strip().strip("\"'") for v in valor[1:-1].split(",") if v.strip()]
        else:
            meta[chave] = valor.strip("\"'")
    return meta


# --------------------------------------------------------------------------
# O grafo
# --------------------------------------------------------------------------

@dataclass
class Nota:
    caminho: Path
    rel: str          # `memory/trabalho/time/eduardo-macan.md`
    chave: str        # `memory/trabalho/time/eduardo-macan` — identidade do nó
    base: str         # `eduardo-macan` — como se escreve o wikilink
    titulo: str
    tipo: str
    aliases: list[str] = field(default_factory=list)
    saida: set[str] = field(default_factory=set)    # chaves que ela cita
    entrada: set[str] = field(default_factory=set)  # chaves que a citam
    quebrados: list[str] = field(default_factory=list)

    @property
    def grau(self) -> int:
        return len(self.saida) + len(self.entrada)


def arquivos_do_vault() -> list[Path]:
    achados: list[Path] = []
    for d in ESCOPO:
        p = ROOT / d
        if p.is_dir():
            achados += sorted(p.rglob("*.md"))
    for f in ESCOPO_ARQUIVOS:
        p = ROOT / f
        if p.is_file():
            achados.append(p)
    return achados


def carregar() -> tuple[dict[str, Nota], dict[str, str]]:
    """Devolve (notas por chave, índice de resolução).

    A chave é o caminho relativo sem extensão, porque basename não é único —
    há seis `README.md` no vault. O basename ainda resolve, mas **só quando é
    único**; ambíguo, só o link com caminho resolve, que é exatamente o que o
    Obsidian faz.
    """
    notas: dict[str, Nota] = {}
    for caminho in arquivos_do_vault():
        texto = caminho.read_text(encoding="utf-8", errors="replace")
        meta = ler_frontmatter(texto)
        rel = str(caminho.relative_to(ROOT))
        chave = rel[:-3] if rel.lower().endswith(".md") else rel
        al = meta.get("aliases") or meta.get("alias") or []
        if isinstance(al, str):
            al = [al]
        notas[chave] = Nota(
            caminho=caminho,
            rel=rel,
            chave=chave,
            base=caminho.stem,
            titulo=str(meta.get("title") or meta.get("titulo") or meta.get("name") or caminho.stem),
            tipo=str(meta.get("tipo") or meta.get("type") or ""),
            aliases=[str(a) for a in al],
        )

    # Basename ambíguo não resolve sozinho — é o que impede os seis README
    # de virarem um nó só.
    por_base = collections.Counter(n.base.lower() for n in notas.values())
    resolve: dict[str, str] = {}
    for chave, n in notas.items():
        resolve.setdefault(chave.lower(), chave)
        if por_base[n.base.lower()] == 1:
            for forma in (n.base, n.titulo, *n.aliases):
                if not forma:
                    continue
                resolve.setdefault(forma.lower(), chave)
                resolve.setdefault(slug(forma), chave)

    for chave, n in notas.items():
        texto = n.caminho.read_text(encoding="utf-8", errors="replace")
        for alvo in extrair_links(texto):
            destino = resolve.get(alvo.lower()) or resolve.get(slug(alvo))
            if destino is None:
                n.quebrados.append(alvo)
            elif destino != chave:
                n.saida.add(destino)
                notas[destino].entrada.add(chave)
    return notas, resolve


def rotulo(notas: dict[str, Nota], chave: str) -> str:
    """Como escrever o wikilink para esta nota: basename se der, caminho se não.

    O Obsidian aceita os dois; escrever o caminho quando o basename bastaria
    deixa o texto feio, e escrever o basename quando ele é ambíguo cria link
    que aponta para o arquivo errado sem avisar.
    """
    n = notas[chave]
    ambiguo = sum(1 for o in notas.values() if o.base.lower() == n.base.lower()) > 1
    return n.chave if ambiguo else n.base


def metricas(notas: dict[str, Nota]) -> dict:
    arestas = {(b, d) for b, n in notas.items() for d in n.saida}
    orfaos = [b for b, n in notas.items() if n.grau == 0]
    quebrados = sorted({q for n in notas.values() for q in n.quebrados})
    nos = len(notas)
    return {
        "data": date.today().isoformat(),
        "nos": nos,
        "arestas": len(arestas),
        "densidade": round(len(arestas) / nos, 2) if nos else 0.0,
        "orfaos": len(orfaos),
        "orfaos_pct": round(100 * len(orfaos) / nos, 1) if nos else 0.0,
        "sementes": len(quebrados),
        "componentes": len(componentes(notas)),
    }


def componentes(notas: dict[str, Nota]) -> list[set[str]]:
    """Ilhas do grafo, ignorando a direção da aresta."""
    visto: set[str] = set()
    ilhas: list[set[str]] = []
    for base in notas:
        if base in visto:
            continue
        pilha, ilha = [base], set()
        while pilha:
            cur = pilha.pop()
            if cur in visto:
                continue
            visto.add(cur)
            ilha.add(cur)
            pilha += [v for v in (notas[cur].saida | notas[cur].entrada) if v not in visto]
        ilhas.append(ilha)
    return sorted(ilhas, key=len, reverse=True)


# --------------------------------------------------------------------------
# Comandos
# --------------------------------------------------------------------------

def cmd_status(args) -> int:
    notas, _ = carregar()
    m = metricas(notas)

    anterior = None
    if HISTORICO.exists():
        linhas = [json.loads(l) for l in HISTORICO.read_text(encoding="utf-8").splitlines() if l.strip()]
        anterior = next((x for x in reversed(linhas) if x.get("data") != m["data"]), None)

    if args.json:
        print(json.dumps({**m, "anterior": anterior}, ensure_ascii=False, indent=2))
    else:
        def delta(chave: str) -> str:
            if not anterior or chave not in anterior:
                return ""
            d = m[chave] - anterior[chave]
            return f"  ({d:+g} desde {anterior['data']})" if d else ""

        print(f"Grafo do cofre — {m['data']}\n")
        print(f"  nós          {m['nos']:>6}{delta('nos')}")
        print(f"  arestas      {m['arestas']:>6}{delta('arestas')}")
        print(f"  densidade    {m['densidade']:>6}  arestas por nó{delta('densidade')}")
        print(f"  órfãos       {m['orfaos']:>6}  ({m['orfaos_pct']}% do cofre){delta('orfaos')}")
        print(f"  ilhas        {m['componentes']:>6}  componentes desconexos{delta('componentes')}")
        print(f"  sementes     {m['sementes']:>6}  links para nota que ainda não existe")

        hubs = sorted(notas.values(), key=lambda n: n.grau, reverse=True)[:8]
        print("\n  Mais conectadas:")
        for n in hubs:
            print(f"    {n.grau:>4}  {n.chave}   ({len(n.entrada)} ← / {len(n.saida)} →)")

    if not args.sem_historico:
        DATA.mkdir(parents=True, exist_ok=True)
        with HISTORICO.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(m, ensure_ascii=False) + "\n")

    if args.estrito and m["orfaos"]:
        print(f"\n✘ {m['orfaos']} nota(s) sem nenhuma aresta — rode `graph.py orfaos`", file=sys.stderr)
        return 1
    return 0


def cmd_orfaos(args) -> int:
    notas, _ = carregar()
    orfaos = sorted((n for n in notas.values() if n.grau == 0), key=lambda n: n.rel)
    if args.json:
        print(json.dumps([n.rel for n in orfaos], ensure_ascii=False, indent=2))
        return 0
    if not orfaos:
        print("Nenhuma nota órfã. Todo nó do cofre tem ao menos uma aresta.")
        return 0
    print(f"{len(orfaos)} nota(s) sem nenhuma aresta — conhecimento solto:\n")
    for n in orfaos:
        print(f"  {n.rel}")
    print("\n`graph.py sugerir --nota <base>` propõe com quem cada uma se parece.")
    return 0


def cmd_backlinks(args) -> int:
    notas, resolve = carregar()
    base = resolve.get(args.nota.lower()) or resolve.get(slug(args.nota))
    if base is None:
        print(f"Nota não encontrada: {args.nota}", file=sys.stderr)
        return 1
    n = notas[base]
    print(f"{n.rel}\n")
    print(f"  ← entram ({len(n.entrada)}):")
    for b in sorted(n.entrada):
        print(f"      {notas[b].rel}")
    print(f"  → saem ({len(n.saida)}):")
    for b in sorted(n.saida):
        print(f"      {notas[b].rel}")
    return 0


def cmd_vocabulario(args) -> int:
    """O que uma rotina de escrita pode linkar sem inventar nota.

    Existe para ser injetado em prompt: o flush roda sem ferramenta nenhuma e
    não tem como checar se `[[fulano]]` existe. Com a lista em mãos, ele linka
    o que existe e escreve em texto puro o que não existe.
    """
    notas, _ = carregar()
    itens = []
    for chave, n in sorted(notas.items()):
        if args.tipo and n.tipo != args.tipo:
            continue
        itens.append({"base": rotulo(notas, chave), "titulo": n.titulo,
                      "tipo": n.tipo, "aliases": n.aliases, "rel": n.rel})
    if args.json:
        print(json.dumps(itens, ensure_ascii=False, indent=2))
        return 0
    if args.compacto:
        # Formato de injeção em prompt: uma linha por nota, sem cabeçalho de
        # seção. O flush roda sem ferramenta nenhuma — esta lista é a única
        # coisa que o separa de inventar `[[fulano]]` para alguém que não tem
        # nota. Cada byte aqui entra em todo flush do dia.
        for i in sorted(itens, key=lambda x: x["base"]):
            nomes = [n for n in dict.fromkeys([i["titulo"], *i["aliases"]]) if n and n != i["base"]]
            print(f"[[{i['base']}]]" + (f" = {'; '.join(nomes)}" if nomes else ""))
        return 0
    por_tipo: dict[str, list[dict]] = collections.defaultdict(list)
    for i in itens:
        por_tipo[i["tipo"] or "nota"].append(i)
    for tipo in sorted(por_tipo):
        print(f"## {tipo}")
        for i in sorted(por_tipo[tipo], key=lambda x: x["base"]):
            nomes = ", ".join(dict.fromkeys([i["titulo"], *i["aliases"]]))
            print(f"- [[{i['base']}]]{f'  — {nomes}' if nomes and nomes != i['base'] else ''}")
        print()
    return 0


_CRASE = re.compile(r"`([^`\n]+?\.md)`")


def cmd_crase(args) -> int:
    """Converte `caminho/nota.md` em [[nota]] quando a nota existe.

    Só mexe no que resolve. Caminho de script, de `_raw/`, de placeholder com
    `<perfil>` — tudo isso continua em crase, porque não é nó do grafo.
    """
    notas, resolve = carregar()
    total, tocados, pulados = 0, 0, 0
    for n in sorted(notas.values(), key=lambda x: x.rel):
        # `daily/` é append-only. Trocar crase por wikilink não apaga nada — é
        # migração de sintaxe, não reescrita —, mas a regra é dele, então o
        # default a respeita e a exceção é digitada de propósito.
        if n.rel in PROTEGIDOS:
            continue
        if "/daily/" in n.rel and not args.incluir_daily:
            if _CRASE.search(n.caminho.read_text(encoding="utf-8")):
                pulados += 1
            continue
        texto = n.caminho.read_text(encoding="utf-8")
        mudou = False

        def troca(m: re.Match) -> str:
            nonlocal mudou, total
            alvo = m.group(1).split("/")[-1][:-3]
            destino = resolve.get(alvo.lower()) or resolve.get(slug(alvo))
            # Nunca auto-referência, e nunca alvo fora do vault.
            if destino is None or destino == n.chave:
                return m.group(0)
            escrito = rotulo(notas, destino)
            mudou = True
            total += 1
            if not args.aplicar:
                print(f"  {n.rel}\n      `{m.group(1)}`  ->  [[{escrito}]]")
            return f"[[{escrito}]]"

        novo = _CRASE.sub(troca, texto)
        if mudou:
            tocados += 1
            if args.aplicar:
                n.caminho.write_text(novo, encoding="utf-8")
                print(f"  {n.rel}")

    verbo = "convertida(s)" if args.aplicar else "conversível(is)"
    print(f"\n{total} referência(s) {verbo} em {tocados} arquivo(s).")
    if pulados:
        print(f"{pulados} daily log(s) com referência conversível ficaram de fora "
              "(append-only). Use `--incluir-daily` para migrá-los também.")
    if not args.aplicar and total:
        print("Nada foi escrito. Use `--aplicar` para gravar.")
    return 0


# --------------------------------------------------------------------------
# sugerir — o índice RAG propondo aresta
# --------------------------------------------------------------------------

def cmd_sugerir(args) -> int:
    try:
        import numpy as np
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import db as dbmod
    except Exception as exc:  # pragma: no cover
        print(f"Índice RAG indisponível ({exc}).", file=sys.stderr)
        print("Rode: uv run --project .claude/scripts python .claude/scripts/graph.py sugerir", file=sys.stderr)
        return 1

    if not dbmod.DB_PATH.exists():
        print("Índice não existe. Rode `make index` primeiro.", file=sys.stderr)
        return 1

    notas, resolve = carregar()
    conn = dbmod.connect(create=False)
    linhas = conn.execute(
        "SELECT c.path, v.embedding FROM chunks c JOIN chunks_vec v ON v.chunk_id = c.id "
        # Transcrição não é nota do grafo: 1.900 centróides de reunião afogariam
        # a sugestão de aresta entre as notas de verdade.
        "WHERE substr(c.path, 1, 11) <> '_normalized'"
    ).fetchall()
    conn.close()
    if not linhas:
        print("Índice vazio. Rode `make index`.", file=sys.stderr)
        return 1

    # Centróide por arquivo: a nota inteira como um ponto só.
    acc: dict[str, list] = collections.defaultdict(list)
    for path, emb in linhas:
        chave = path[:-3] if path.lower().endswith(".md") else path
        acc[chave].append(np.frombuffer(emb, dtype=np.float32))
    centro, bases = {}, []
    for chave, vs in acc.items():
        if chave not in notas:
            continue
        v = np.mean(np.vstack(vs), axis=0)
        norma = np.linalg.norm(v)
        if norma == 0:
            continue
        centro[chave] = v / norma
        bases.append(chave)

    if args.nota:
        alvo = resolve.get(args.nota.lower()) or resolve.get(slug(args.nota))
        if alvo not in centro:
            print(f"Nota sem vetor no índice: {args.nota}", file=sys.stderr)
            print("Se ela é nova, rode `make index` antes.", file=sys.stderr)
            return 1
        foco = [alvo]
    elif args.orfaos:
        foco = [b for b in bases if notas[b].grau == 0]
        if not foco:
            print("Nenhum órfão para sugerir.")
            return 0
    else:
        foco = bases

    M = np.vstack([centro[b] for b in bases])
    idx = {b: i for i, b in enumerate(bases)}
    propostas = []
    for b in foco:
        sims = M @ centro[b]
        ordem = np.argsort(-sims)
        vizinhos = []
        for j in ordem:
            outro = bases[int(j)]
            if outro == b:
                continue
            s = float(sims[int(j)])
            if s < args.min_cos:
                break
            if outro in notas[b].saida or outro in notas[b].entrada:
                continue
            vizinhos.append((rotulo(notas, outro), round(s, 3)))
            if len(vizinhos) >= args.limit:
                break
        if vizinhos:
            propostas.append({"nota": rotulo(notas, b), "rel": notas[b].rel,
                              "grau": notas[b].grau, "sugestoes": vizinhos})

    propostas.sort(key=lambda p: (p["grau"], -max(s for _, s in p["sugestoes"])))
    if args.json:
        print(json.dumps(propostas, ensure_ascii=False, indent=2))
        return 0
    if not propostas:
        print("Nenhuma aresta faltando acima do corte de similaridade.")
        return 0
    print(f"Arestas propostas pelo índice semântico (corte {args.min_cos}):\n")
    for p in propostas[: args.max_notas]:
        marca = " ÓRFÃ" if p["grau"] == 0 else ""
        print(f"  {p['rel']}{marca}")
        for outro, s in p["sugestoes"]:
            print(f"      {s:.3f}  [[{outro}]]")
        print()
    print("Proposta, não verdade. Linke o que for relação de verdade e ignore o resto.")
    return 0


# --------------------------------------------------------------------------
# derivar — os nós que o dado já conhece e o vault não tem
# --------------------------------------------------------------------------

def _carregar_reunioes() -> list[dict]:
    fontes = [
        ("gemini", ROOT / "_normalized/reunioes/gemini/reunioes.ndjson"),
        ("notion", ROOT / "_normalized/reunioes/notion/reunioes.ndjson"),
    ]
    linhas = []
    for fonte, p in fontes:
        if not p.exists():
            continue
        for l in p.read_text(encoding="utf-8").splitlines():
            if l.strip():
                r = json.loads(l)
                r["_fonte"] = fonte
                linhas.append(r)
    return linhas


def _pessoas_de(r: dict) -> list[str]:
    ausentes = set(r.get("ausentes") or [])
    nomes = list(r.get("convidados") or []) or list(r.get("pessoas") or [])
    return [n for n in nomes if n not in ausentes]


def yaml_valor(v: str) -> str:
    """Cita o que o YAML leria como estrutura em vez de texto.

    Metade dos títulos de reunião começa com colchete — `[Trust] Daily`. Sem
    aspas, o YAML tenta ler uma lista, e o frontmatter inteiro da nota vira
    inválido: no Obsidian a nota perde as propriedades **sem mensagem de erro**.
    """
    s = str(v)
    # A decisão é sobre o valor ORIGINAL. Decidir sobre o já escapado foi o
    # primeiro bug: `o "daily"` vira `o \"daily\"`, cujo primeiro caractere é
    # `o` — nenhuma aspa era acrescentada e os escapes vazavam para o arquivo.
    precisa = (
        s == ""
        or s != s.strip()                         # espaço nas pontas some sem aspas
        or s[0] in "[]{}!&*#?|>%@`'\","
        or (s[0] == "-" and (len(s) == 1 or s[1] == " "))   # `- item` é lista
        or ": " in s or s.endswith(":")
        or " #" in s                              # o resto viraria comentário
        or '"' in s or "\\" in s or "\n" in s or "\t" in s
        or s.lower() in {"true", "false", "null", "yes", "no", "on", "off", "~"}
    )
    if not precisa:
        return s
    esc = (s.replace("\\", "\\\\").replace('"', '\\"')
            .replace("\n", "\\n").replace("\t", "\\t"))
    return f'"{esc}"'


def _escrever_bloco(caminho: Path, frontmatter: str, cabecalho: str, bloco: str) -> str:
    """Grava mantendo intacto tudo que foi escrito à mão.

    Nota nova nasce inteira. Nota existente só tem o bloco entre marcadores
    trocado — e se ela não tiver o bloco ainda, ele é acrescentado no fim.
    """
    try:
        if str(caminho.relative_to(ROOT)) in PROTEGIDOS:
            return "protegida"
    except ValueError:
        pass
    novo_bloco = f"{MARCADOR_INICIO}\n{bloco.rstrip()}\n{MARCADOR_FIM}"
    if not caminho.exists():
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(f"{frontmatter}\n{cabecalho}\n\n{novo_bloco}\n", encoding="utf-8")
        return "criada"
    texto = caminho.read_text(encoding="utf-8")
    if MARCADOR_INICIO in texto and MARCADOR_FIM in texto:
        ini = texto.index(MARCADOR_INICIO)
        fim = texto.index(MARCADOR_FIM) + len(MARCADOR_FIM)
        atualizado = texto[:ini] + novo_bloco + texto[fim:]
        if atualizado == texto:
            return "igual"
        caminho.write_text(atualizado, encoding="utf-8")
        return "atualizada"
    caminho.write_text(texto.rstrip() + "\n\n" + novo_bloco + "\n", encoding="utf-8")
    return "enriquecida"


def cmd_derivar(args) -> int:
    reunioes = _carregar_reunioes()
    if not reunioes:
        print("Nenhuma reunião normalizada encontrada.", file=sys.stderr)
        return 1

    # --- agregação -------------------------------------------------------
    pres = collections.Counter()
    co = collections.defaultdict(collections.Counter)
    datas = collections.defaultdict(list)
    series_de = collections.defaultdict(collections.Counter)
    apelidos: dict[str, set[str]] = collections.defaultdict(set)
    canonico: dict[str, str] = {}

    serie_cont = collections.Counter()
    serie_datas = collections.defaultdict(list)
    serie_pessoas = collections.defaultdict(collections.Counter)
    tema_cont = collections.Counter()
    tema_series = collections.defaultdict(collections.Counter)

    for r in reunioes:
        titulo = (r.get("titulo") or "").strip()
        data = (r.get("data") or "")[:10]
        nomes = []
        for cru in _pessoas_de(r):
            nome, ap = apelido(cru)
            if nome.lower() in DONO:
                continue
            s = slug(nome)
            if not s:
                continue
            canonico.setdefault(s, nome)
            if ap:
                apelidos[s].add(ap)
            nomes.append(s)
        nomes = list(dict.fromkeys(nomes))
        for s in nomes:
            pres[s] += 1
            if data:
                datas[s].append(data)
            if titulo:
                series_de[s][titulo] += 1
            for outro in nomes:
                if outro != s:
                    co[s][outro] += 1
        if titulo:
            serie_cont[titulo] += 1
            if data:
                serie_datas[titulo].append(data)
            for s in nomes:
                serie_pessoas[titulo][s] += 1
        for t in (r.get("temas") or []):
            tema_cont[t] += 1
            if titulo:
                tema_series[t][titulo] += 1

    # Apelido que virou nó próprio: `Tega` ao lado de `Francisco Tega (Tega)`.
    # Funde com evidência — o apelido está declarado no nome longo —, e só aí.
    fusoes: list[tuple[str, str]] = []
    mapa_apelido = {slug(a): s for s, aps in apelidos.items() for a in aps}
    for curto, longo in mapa_apelido.items():
        if curto in pres and curto != longo:
            fusoes.append((curto, longo))
            pres[longo] += pres.pop(curto)
            for k, v in co.pop(curto, {}).items():
                co[longo][k] += v
            datas[longo] += datas.pop(curto, [])
            for k, v in series_de.pop(curto, {}).items():
                series_de[longo][k] += v
    for c, l in fusoes:
        for outro in list(co):
            if c in co[outro]:
                co[outro][l] += co[outro].pop(c)

    pessoas = {s: n for s, n in pres.items() if n >= args.min_pessoa and not PADRAO_TIME.search(canonico.get(s, s))}
    times = {s: n for s, n in pres.items() if n >= args.min_time and PADRAO_TIME.search(canonico.get(s, s))}
    series = {t: n for t, n in serie_cont.items() if n >= args.min_serie}
    temas = {t: n for t, n in tema_cont.items() if n >= args.min_tema}

    print("O que o dado das reuniões conhece e o vault não tem:\n")
    print(f"  pessoas (>= {args.min_pessoa} reuniões)   {len(pessoas):>4}   de {len(pres)} nomes distintos")
    print(f"  times   (>= {args.min_time} reuniões)   {len(times):>4}")
    print(f"  séries  (>= {args.min_serie} ocorrências) {len(series):>4}   de {len(serie_cont)} títulos")
    print(f"  temas   (>= {args.min_tema} reuniões)   {len(temas):>4}   curados no Notion")
    if fusoes:
        print(f"\n  {len(fusoes)} apelido(s) fundido(s) ao nome longo:")
        for c, l in fusoes:
            print(f"      {c}  ->  {l}  ({canonico.get(l, l)})")
    if args.simular:
        print("\n--simular: nada foi escrito.")
        for s, n in sorted(pessoas.items(), key=lambda x: -x[1])[:10]:
            print(f"      {n:>4}  memory/trabalho/time/{s}.md")
        for t, n in sorted(series.items(), key=lambda x: -x[1])[:5]:
            print(f"      {n:>4}  memory/trabalho/reunioes/series/{slug(t)}.md")
        return 0

    notas_atuais, _ = carregar()
    dir_time = ROOT / "memory/trabalho/time"
    dir_serie = ROOT / "memory/trabalho/reunioes/series"
    dir_tema = ROOT / "memory/trabalho/temas"
    contagem = collections.Counter()

    def linka(base: str) -> str:
        return f"[[{base}]]"

    # --- pessoas e times -------------------------------------------------
    for s, n in sorted({**pessoas, **times}.items(), key=lambda x: -x[1]):
        nome = canonico.get(s, s)
        eh_time = s in times
        ds = sorted(datas.get(s, []))
        aps = sorted(apelidos.get(s, []))
        vizinhos = [(o, c) for o, c in co[s].most_common(40)
                    if o in pessoas or o in times][: args.vizinhos]
        suas_series = [(t, c) for t, c in series_de[s].most_common(20) if t in series][:5]

        fm = [
            "---",
            f"tipo: {'time' if eh_time else 'pessoa'}",
            f"name: {yaml_valor(nome)}",
        ]
        if aps:
            fm.append("aliases:")
            for a in aps:
                fm.append(f"  - {yaml_valor(a)}")
        fm += [
            f"reunioes: {n}",
            f"primeira: {ds[0] if ds else ''}",
            f"ultima: {ds[-1] if ds else ''}",
            "---",
        ]
        cab = f"# {nome}"
        corpo = [
            f"**{n} reuniões** com o Aurelio"
            + (f", de {ds[0]} a {ds[-1]}" if ds else "")
            + ". Derivado de `_normalized/reunioes/`.",
        ]
        if suas_series:
            corpo.append("")
            corpo.append("**Séries:** " + ", ".join(f"{linka(slug(t))} ({c})" for t, c in suas_series))
        if vizinhos:
            corpo.append("")
            corpo.append("**Divide sala com:** " + ", ".join(f"{linka(o)} ({c})" for o, c in vizinhos))
        corpo.append("")
        corpo.append(f"Índice das reuniões: {linka('indice-gemini')} · {linka('indice')}")
        estado = _escrever_bloco(dir_time / f"{s}.md", "\n".join(fm), cab, "\n".join(corpo))
        contagem[estado] += 1

    # --- séries ----------------------------------------------------------
    for t, n in sorted(series.items(), key=lambda x: -x[1]):
        s = slug(t)
        ds = sorted(serie_datas.get(t, []))
        gente = [(p, c) for p, c in serie_pessoas[t].most_common(40)
                 if p in pessoas or p in times][: args.vizinhos]
        seus_temas = [tm for tm, cc in tema_series.items() if t in cc and tm in temas]
        fm = "\n".join([
            "---", "tipo: serie-reuniao", f"title: {yaml_valor(t)}", f"ocorrencias: {n}",
            f"primeira: {ds[0] if ds else ''}", f"ultima: {ds[-1] if ds else ''}", "---",
        ])
        corpo = [
            f"**{n} ocorrências**" + (f", de {ds[0]} a {ds[-1]}" if ds else "") + ".",
        ]
        if gente:
            corpo += ["", "**Quem participa:** " + ", ".join(f"{linka(p)} ({c})" for p, c in gente)]
        if seus_temas:
            corpo += ["", "**Temas:** " + ", ".join(linka(slug(tm)) for tm in sorted(seus_temas))]
        corpo += ["", f"Índice: {linka('indice-gemini')} · {linka('indice')}"]
        estado = _escrever_bloco(dir_serie / f"{s}.md", fm, f"# {t}", "\n".join(corpo))
        contagem[estado] += 1

    # --- temas -----------------------------------------------------------
    for t, n in sorted(temas.items(), key=lambda x: -x[1]):
        s = slug(t)
        suas_series = [(x, c) for x, c in tema_series[t].most_common(20) if x in series][:8]
        fm = "\n".join(["---", "tipo: tema", f"title: {yaml_valor(t)}", f"reunioes: {n}", "---"])
        corpo = [f"**{n} reuniões** classificadas neste tema, pela curadoria do Notion."]
        if suas_series:
            corpo += ["", "**Séries:** " + ", ".join(f"{linka(slug(x))} ({c})" for x, c in suas_series)]
        corpo += ["", f"Índice: {linka('indice')}"]
        estado = _escrever_bloco(dir_tema / f"{s}.md", fm, f"# {t}", "\n".join(corpo))
        contagem[estado] += 1

    # Os dois índices recebiam 271 links e não devolviam nenhum — sumidouro,
    # não hub. Com o bloco abaixo, as 1.376 reuniões viram navegáveis pelo
    # grafo: índice -> série -> pessoa, e de volta.
    for nome_idx, dirs in (
        ("memory/trabalho/reunioes/indice-gemini.md", True),
        ("memory/trabalho/reunioes/indice.md", True),
    ):
        alvo = ROOT / nome_idx
        if not alvo.exists() or not dirs:
            continue
        linhas = ["**Séries recorrentes** — " + ", ".join(
            linka(slug(t)) for t, _ in sorted(series.items(), key=lambda x: -x[1]))]
        if temas:
            linhas += ["", "**Temas** — " + ", ".join(
                linka(slug(t)) for t in sorted(temas))]
        linhas += ["", "**Quem mais aparece** — " + ", ".join(
            linka(s_) for s_, _ in sorted({**pessoas, **times}.items(),
                                          key=lambda x: -x[1])[:30])]
        linhas += ["", "_Gerado por `graph.py derivar`. Nó por série, não por"
                   " reunião: 1.376 nós afogariam o grafo._"]
        estado = _escrever_bloco(alvo, "", "", "\n".join(linhas))
        contagem[estado] += 1

    print("\nEscrita:")
    for k in ("criada", "atualizada", "enriquecida", "igual"):
        if contagem[k]:
            print(f"  {contagem[k]:>4}  {k}")
    # "Já existia" não basta: depois da primeira passada todas existem. O que
    # importa é quanta prova humana havia fora do bloco gerado.
    com_prosa = 0
    for s_ in {**pessoas, **times}:
        alvo = dir_time / f"{s_}.md"
        if not alvo.exists():
            continue
        txt = alvo.read_text(encoding="utf-8")
        fora = txt.split(MARCADOR_INICIO)[0]
        if fora.startswith("---"):
            corte = fora.find("\n---", 3)
            fora = fora[corte + 4:] if corte != -1 else fora
        # O `# Título` é gerado junto com o stub; ele não conta como prosa.
        corpo = [l for l in fora.splitlines() if l.strip() and not l.lstrip().startswith("#")]
        if corpo:
            com_prosa += 1
    if com_prosa:
        print(f"\n  {com_prosa} nota(s) com prosa escrita à mão receberam só o bloco")
        print("  `grafo:auto` — o que estava escrito não foi tocado.")
    print("\nReindexe e commite:  make index")
    return 0


# --------------------------------------------------------------------------

def main() -> int:
    p = argparse.ArgumentParser(
        prog="graph.py", description="Grafo do cofre — medir, manter e adensar as arestas."
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="nós, arestas, órfãos, ilhas — com delta desde a última medição")
    s.add_argument("--json", action="store_true")
    s.add_argument("--estrito", action="store_true", help="sai 1 se houver órfão")
    s.add_argument("--sem-historico", action="store_true", help="não grava a medição")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("orfaos", help="notas sem nenhuma aresta — a fila de trabalho")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_orfaos)

    s = sub.add_parser("backlinks", help="quem aponta para uma nota, e para onde ela aponta")
    s.add_argument("nota")
    s.set_defaults(func=cmd_backlinks)

    s = sub.add_parser("vocabulario", help="o que dá para linkar sem inventar nota (para injetar em prompt)")
    s.add_argument("--json", action="store_true")
    s.add_argument("--tipo", help="filtra por tipo do frontmatter")
    s.add_argument("--compacto", action="store_true",
                   help="uma linha por nota, para injetar em prompt")
    s.set_defaults(func=cmd_vocabulario)

    s = sub.add_parser("crase", help="`caminho/nota.md` -> [[nota]] quando a nota existe")
    s.add_argument("--aplicar", action="store_true", help="grava (sem isto, só mostra)")
    s.add_argument("--incluir-daily", action="store_true",
                   help="também migra os daily logs, que são append-only")
    s.set_defaults(func=cmd_crase)

    s = sub.add_parser("sugerir", help="arestas que o índice semântico acha que faltam")
    s.add_argument("--nota", help="só esta nota")
    s.add_argument("--orfaos", action="store_true", help="só as notas sem aresta")
    s.add_argument("--limit", type=int, default=5, help="sugestões por nota")
    s.add_argument("--max-notas", type=int, default=25, help="quantas notas mostrar")
    s.add_argument("--min-cos", type=float, default=0.55, help="corte de similaridade")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_sugerir)

    s = sub.add_parser("derivar", help="gera nós de pessoa, time, série e tema a partir das reuniões")
    s.add_argument("--simular", action="store_true")
    s.add_argument("--min-pessoa", type=int, default=25)
    s.add_argument("--min-time", type=int, default=25)
    s.add_argument("--min-serie", type=int, default=5)
    s.add_argument("--min-tema", type=int, default=2)
    s.add_argument("--vizinhos", type=int, default=6, help="quantos co-participantes citar")
    s.set_defaults(func=cmd_derivar)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
