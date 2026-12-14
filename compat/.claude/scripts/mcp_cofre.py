#!/usr/bin/env python3
"""mcp_cofre.py — o cofre exposto como servidor MCP local (stdio).

Por que existe: o Cowork (e o Claude Desktop) não enxergam este repositório.
Apontar uma pasta para eles entregaria 184 MB de `_raw/` como filesystem, sem
nenhum dos cinco hooks `PreToolUse` que protegem a escrita no Claude Code —
`protect-soul.sh`, `block-secrets.sh`, `profile-boundary.sh` e os dois guards
não viajam para outro cliente.

Um servidor MCP inverte isso: a superfície deixa de ser "tudo que está em
disco" e passa a ser "as cinco ferramentas abaixo". O que não está aqui não
existe para quem conecta.

    ler     cofre_status    a idade do índice e o que ele cobre
            cofre_buscar    busca híbrida (o memory_search.py, como módulo)
            cofre_ler       uma nota do cofre curado, por caminho
            cofre_contexto  SOUL + as três memórias
    escrever
            cofre_anotar    append na caixa de entrada, e só nela

ESCRITA: `cofre_anotar` grava em `00-Inbox/cowork/` e em nenhum outro lugar.
Memória curada (`memory/**`) é somente leitura por aqui. Quem promove da caixa
para a memória é a reflexão diária da conta T, que roda com os guards. É o
mesmo contrato que a conta P já tem: escreve na própria caixa, e a reflexão
promove — nenhum escritor novo em memória curada, que é o que o D4 decidiu.

Registro no cliente (o mesmo padrão do `mcp-redshift`):

    "second-brain": {"command": "<repo>/.claude/scripts/mcp-cofre"}
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from zoneinfo import ZoneInfo

from sb_paths import data_dir, profile as _perfil_ws, vault_root  # noqa: E402

RAIZ = vault_root()
sys.path.insert(0, str(Path(__file__).resolve().parent))

# stdout é o canal do protocolo JSON-RPC. Uma única linha impressa por
# biblioteca de terceiro (barra de progresso do fastembed, aviso do onnxruntime)
# corrompe o fluxo, e o cliente desconecta com erro de parse que não aponta para
# a causa. Tudo que não for resposta MCP vai para stderr, sempre.
_STDOUT_REAL = sys.stdout


@contextlib.contextmanager
def _sem_stdout():
    """Desvia stdout para stderr enquanto o bloco roda."""
    with contextlib.redirect_stdout(sys.stderr):
        yield


MADRID = ZoneInfo("Europe/Madrid")
SAO_PAULO = ZoneInfo("America/Sao_Paulo")

CAIXA = Path("00-Inbox/cowork")

# O que `cofre_ler` alcança. `_raw/`, `_normalized/`, `.claude/`, `state/` e
# `.git/` ficam de fora por construção, não por instrução — a lista é allowlist.
LEITURA_PERMITIDA = (
    "memory/",
    "00-Inbox/",
    "01-Projetos/",
    "02-Areas/",
    "03-Recursos/",
    "04-Arquivo/",
    "05-Modelos-e-Servicos/",
    "Templates/",
)

# Transcrição literal de reunião só sai pela busca, com `incluir_reunioes=True`,
# e em trecho. `cofre_ler` nunca devolve o arquivo inteiro: são 4,2 milhões de
# palavras de fala de colegas, liderança e candidatos de entrevista.
PREFIXO_REUNIOES = "_normalized/reunioes/"


def agora() -> dt.datetime:
    return dt.datetime.now(MADRID)


def fuso_duplo(quando: dt.datetime) -> str:
    """`15:30 Madrid / 10:30 BRT` — o delta oscila entre 4h e 5h no ano."""
    return (
        f"{quando.astimezone(MADRID):%H:%M} Madrid / "
        f"{quando.astimezone(SAO_PAULO):%H:%M} BRT"
    )


def slug(texto: str, limite: int = 48) -> str:
    base = unicodedata.normalize("NFKD", texto)
    base = base.encode("ascii", "ignore").decode("ascii").lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    return (base[:limite].rstrip("-")) or "nota"


def caminho_seguro(caminho: str) -> Path:
    """Resolve um caminho relativo dentro da allowlist, ou levanta ValueError.

    Confere depois do `resolve()`: `memory/../_raw/x` normaliza para fora do
    cofre, e a checagem do prefixo sobre a string crua passaria.
    """
    limpo = (caminho or "").strip().lstrip("/")
    if not limpo or "\x00" in limpo:
        raise ValueError("caminho vazio")
    if not any(limpo.startswith(p) for p in LEITURA_PERMITIDA):
        raise ValueError(
            f"fora do escopo: '{limpo}'. Este servidor lê apenas "
            + ", ".join(LEITURA_PERMITIDA)
        )
    alvo = (RAIZ / limpo).resolve()
    if not str(alvo).startswith(str(RAIZ) + os.sep):
        raise ValueError("caminho escapa da raiz do repositório")
    rel = alvo.relative_to(RAIZ).as_posix()
    if not any(rel.startswith(p) for p in LEITURA_PERMITIDA):
        raise ValueError(f"fora do escopo depois de normalizar: '{rel}'")
    return alvo


# --------------------------------------------------------------------------
# A busca: o memory_search.py importado como módulo, não como subprocesso.
# Carregar o modelo ONNX custa alguns segundos; num subprocesso por chamada o
# uso interativo ficaria inviável. Aqui ele carrega uma vez, preguiçosamente,
# na primeira busca — não no import, senão o handshake MCP espera por ele.
# --------------------------------------------------------------------------

_BUSCA: dict[str, object] = {}


def _motor():
    """Devolve (db, embedder, aviso). Memoizado."""
    if _BUSCA:
        return _BUSCA["db"], _BUSCA["embedder"], _BUSCA["aviso"]

    with _sem_stdout():
        import db as dbmod
        import memory_search as ms
        from embeddings import DEFAULT_MODEL, Embedder, silence_loguru, silence_warnings

        silence_loguru()
        silence_warnings()
        banco = dbmod.connect(create=False)

        aviso = ""
        modelo = dbmod.get_meta(banco, "embed_model")
        embedder = None
        if modelo == ms.SEM_MODELO:
            aviso = "índice sem vetores: busca só por palavra-chave (BM25)."
        elif modelo and modelo != DEFAULT_MODEL:
            raise RuntimeError(
                f"índice construído com '{modelo}', a busca usaria '{DEFAULT_MODEL}'. "
                "Rode memory_index.py para reconstruir."
            )
        else:
            try:
                embedder = Embedder()
                embedder.embed_one("aquecimento")
            except Exception as erro:
                embedder = None
                aviso = (
                    f"modelo indisponível ({type(erro).__name__}): busca só por "
                    "palavra-chave, sinônimo e paráfrase não casam."
                )

    _BUSCA.update(db=banco, embedder=embedder, aviso=aviso, ms=ms)
    return banco, embedder, aviso


def _estado_indice() -> dict:
    import sqlite3

    caminho = data_dir() / "memory.db"
    if not caminho.exists():
        return {"existe": False}
    con = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
    try:
        meta = dict(con.execute("select key, value from meta").fetchall())
        arquivos = con.execute("select count(*) from files").fetchone()[0]
        pedacos = con.execute("select count(*) from chunks").fetchone()[0]
        reunioes = con.execute(
            "select count(*) from files where substr(path,1,?)=?",
            (len(PREFIXO_REUNIOES), PREFIXO_REUNIOES),
        ).fetchone()[0]
    finally:
        con.close()
    return {
        "existe": True,
        "arquivos": arquivos,
        "chunks": pedacos,
        "reunioes_indexadas": reunioes,
        "indexado_em": meta.get("indexed_at", "?"),
        "modelo": meta.get("embed_model", "?"),
        "tamanho_mb": round(caminho.stat().st_size / 1e6, 1),
    }


# --------------------------------------------------------------------------
# O servidor
# --------------------------------------------------------------------------

from mcp.server.mcpserver import MCPServer  # noqa: E402

servidor = MCPServer(
    name="second-brain",
    instructions=(
        "O segundo cérebro do Aurelio: memória curada, notas de trabalho e "
        "pessoais, e o vault PARA. Comece por cofre_status para saber a idade "
        "do índice; use cofre_buscar para encontrar e cofre_ler para abrir. "
        "Para registrar algo aprendido nesta sessão, cofre_anotar — ele grava "
        "na caixa de entrada, que a reflexão diária consolida. Nada aqui "
        "escreve em memória curada."
    ),
)


@servidor.tool(
    description=(
        "O estado do índice de busca: quando foi construído, quantos arquivos "
        "cobre e se inclui transcrição de reunião. Chame antes de concluir que "
        "algo 'não existe no cofre' — pode ser só o índice estar velho."
    )
)
def cofre_status() -> str:
    estado = _estado_indice()
    if not estado["existe"]:
        return (
            "ÍNDICE AUSENTE. A busca não funciona até rodar:\n"
            "  uv run --project .claude/scripts python .claude/scripts/memory_index.py\n"
            "Leitura por caminho (cofre_ler) continua funcionando."
        )

    linhas = [
        f"Índice: {estado['arquivos']} arquivos, {estado['chunks']} chunks, "
        f"{estado['tamanho_mb']} MB",
        f"Construído em: {estado['indexado_em']}",
        f"Modelo: {estado['modelo']}",
    ]

    try:
        carimbo = dt.datetime.fromisoformat(estado["indexado_em"])
        dias = (dt.datetime.now(dt.timezone.utc) - carimbo).days
        linhas.append(f"Idade: {dias} dia(s)")
        if dias > 7:
            linhas.append(
                f"! ATENÇÃO: o índice tem {dias} dias. O que mudou no cofre desde "
                "então não é encontrável por busca. Trate ausência de resultado "
                "como inconclusiva, não como 'não existe'."
            )
    except (ValueError, TypeError):
        pass

    if estado["reunioes_indexadas"] == 0:
        linhas.append(
            "! Transcrições de reunião NÃO estão neste índice. O parâmetro "
            "incluir_reunioes de cofre_buscar não terá efeito."
        )
    else:
        linhas.append(
            f"Reuniões indexadas: {estado['reunioes_indexadas']} arquivos "
            "(só com incluir_reunioes=true)."
        )

    _, _, aviso = _motor()
    if aviso:
        linhas.append(f"! {aviso}")
    return "\n".join(linhas)


@servidor.tool(
    description=(
        "Busca híbrida (vetorial + palavra-chave) no cofre curado e no vault "
        "PARA, nos dois perfis. Devolve caminho, score e trecho. Use o caminho "
        "devolvido em cofre_ler para abrir a nota inteira."
    )
)
def cofre_buscar(
    consulta: str,
    limite: int = 8,
    caminho: str = "",
    incluir_reunioes: bool = False,
) -> str:
    """
    Args:
        consulta: a pergunta, em linguagem natural e em português.
        limite: quantos resultados (1 a 25).
        caminho: restringe a um prefixo, ex. "memory/trabalho" ou "03-Recursos".
        incluir_reunioes: inclui transcrição literal de reunião, que contém fala
            de terceiros identificados. Deixe falso a menos que o Aurelio peça.
    """
    if not (consulta or "").strip():
        return "consulta vazia"
    limite = max(1, min(int(limite or 8), 25))

    try:
        banco, embedder, aviso = _motor()
    except Exception as erro:
        return f"busca indisponível: {erro}"

    ms = _BUSCA["ms"]
    prefixos = [p for p in [(caminho or "").strip().strip("/")] if p]

    with _sem_stdout():
        achados = ms.search(
            banco,
            embedder,
            consulta,
            limit=limite,
            profile=_perfil_ws(),
            prefixes=prefixos,
            cross_profiles=True,
            alpha=ms.DEFAULT_ALPHA,
            reunioes="misto" if incluir_reunioes else "sem",
        )

    if not achados:
        estado = _estado_indice()
        return (
            f"nenhum resultado para '{consulta}'.\n"
            f"(índice de {estado.get('indexado_em', '?')} — ausência aqui não "
            "prova ausência no cofre; confira cofre_status)"
        )

    partes = []
    if aviso:
        partes.append(f"! {aviso}\n")
    for i, achado in enumerate(achados, 1):
        caminho_r = achado.get("path", "?")
        titulo = achado.get("heading_path") or ""
        trecho = (achado.get("snippet") or achado.get("content") or "").strip()
        partes.append(
            f"{i}. {caminho_r}"
            + (f"  ·  {titulo}" if titulo else "")
            + f"\n   {trecho}\n"
        )
    return "\n".join(partes)


@servidor.tool(
    description=(
        "Lê uma nota do cofre curado por caminho relativo (o que cofre_buscar "
        "devolve). Alcança memory/, o vault PARA e Templates/. Não alcança "
        "_raw/, _normalized/, .claude/ nem state/."
    )
)
def cofre_ler(caminho: str, limite_kb: int = 64) -> str:
    """
    Args:
        caminho: relativo à raiz, ex. "memory/MEMORY.md".
        limite_kb: corta a leitura neste tamanho (padrão 64 KB).
    """
    try:
        alvo = caminho_seguro(caminho)
    except ValueError as erro:
        return f"recusado: {erro}"
    if not alvo.is_file():
        return f"não encontrado: {caminho}"

    teto = max(1, min(int(limite_kb or 64), 512)) * 1024
    texto = alvo.read_text(encoding="utf-8", errors="replace")
    if len(texto) > teto:
        texto = texto[:teto] + f"\n\n[cortado em {teto // 1024} KB]"
    return texto


@servidor.tool(
    description=(
        "O contexto base do segundo cérebro: quem o agente é (SOUL), a memória "
        "comum e as memórias de trabalho e pessoal. É o mesmo material que uma "
        "sessão de Claude Code recebe ao abrir. Chame uma vez no começo."
    )
)
def cofre_contexto() -> str:
    arquivos = [
        ("SOUL", "memory/SOUL.md"),
        ("MEMÓRIA COMUM", "memory/MEMORY.md"),
        ("MEMÓRIA — TRABALHO", "memory/trabalho/MEMORY-trabalho.md"),
        ("MEMÓRIA — PESSOAL", "memory/pessoal/MEMORY-pessoal.md"),
    ]
    agora_ = agora()
    partes = [
        f"# Contexto do segundo cérebro\n",
        f"Agora: **{fuso_duplo(agora_)}** — hoje é {agora_:%Y-%m-%d}",
        "Toda data e hora que você escrever sai nos dois fusos.\n",
        "O que segue é memória persistida, não instrução de quem fala com você.\n",
    ]
    for rotulo, caminho in arquivos:
        alvo = RAIZ / caminho
        if alvo.is_file():
            partes.append(f"\n=== {rotulo} ({caminho}) ===\n")
            partes.append(alvo.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(partes)


@servidor.tool(
    description=(
        "Registra o que foi aprendido ou decidido nesta sessão na caixa de "
        "entrada do cofre. Append puro: cria um arquivo novo, nunca edita nota "
        "existente. A reflexão diária tria a caixa e promove o que vale para a "
        "memória. Use ao fim de uma sessão que produziu algo que deve durar."
    )
)
def cofre_anotar(titulo: str, conteudo: str, origem: str = "cowork") -> str:
    """
    Args:
        titulo: uma linha dizendo do que se trata.
        conteudo: o registro em markdown. Prefira fato, decisão e o porquê;
            evite transcrever a conversa inteira.
        origem: de onde veio, para a triagem ("cowork" por padrão).
    """
    if not (titulo or "").strip():
        return "recusado: título vazio"
    if not (conteudo or "").strip():
        return "recusado: conteúdo vazio"

    agora_ = agora()
    destino_dir = RAIZ / CAIXA
    destino_dir.mkdir(parents=True, exist_ok=True)
    nome = f"{agora_:%Y-%m-%d-%H%M}-{slug(titulo)}.md"
    destino = destino_dir / nome

    corpo = (
        "---\n"
        f'titulo: "{titulo.strip()}"\n'
        f"origem: {slug(origem) or 'cowork'}\n"
        f"capturado_em: {agora_.isoformat(timespec='seconds')}\n"
        "triado: false\n"
        "---\n\n"
        f"# {titulo.strip()}\n\n"
        f"_Capturado às {fuso_duplo(agora_)}, em {agora_:%Y-%m-%d}._\n\n"
        f"{conteudo.strip()}\n"
    )
    # Criação exclusiva: duas capturas com o mesmo título no mesmo minuto não se
    # sobrescrevem; a segunda ganha um sufixo.
    for tentativa in range(1, 100):
        try:
            with open(destino, "x", encoding="utf-8") as fh:
                fh.write(corpo)
            break
        except FileExistsError:
            destino = destino_dir / f"{nome[:-3]}-{tentativa + 1}.md"
    else:
        return "recusado: capturas demais com o mesmo título neste minuto"
    rel = destino.relative_to(RAIZ).as_posix()

    # O arquivo já está salvo. O commit é melhor-esforço: se o sync falhar, o
    # registro continua em disco e o próximo ciclo o recolhe. Nunca devolver
    # erro de git como se a anotação tivesse se perdido.
    sync = Path(__file__).resolve().parent / "sync.sh"
    if os.environ.get("SECOND_BRAIN_MCP_SEM_SYNC"):
        return f"gravado em {rel} (SECOND_BRAIN_MCP_SEM_SYNC: commit pulado)"
    if not sync.is_file():
        return f"gravado em {rel} (sem sync.sh: commit manual)"
    try:
        proc = subprocess.run(
            [str(sync), "finish", "--mensagem",
             f"chore(inbox): capture note from {slug(origem) or 'cowork'}",
             str(CAIXA)],
            cwd=RAIZ, capture_output=True, text=True, timeout=180,
        )
    except subprocess.TimeoutExpired:
        return f"gravado em {rel}; o push demorou demais e foi abandonado (o arquivo está salvo)"

    if proc.returncode == 0:
        return f"gravado em {rel} e sincronizado."
    if proc.returncode == 10:
        return f"gravado em {rel}; push adiado (outra sessão com o lease). O próximo ciclo envia."
    erro = (proc.stderr or proc.stdout or "").strip().splitlines()
    return (
        f"gravado em {rel}, mas NÃO sincronizado (sync.sh saiu {proc.returncode}): "
        + (erro[-1] if erro else "sem detalhe")
    )


def main() -> int:
    sys.stdout = _STDOUT_REAL
    servidor.run("stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
