#!/usr/bin/env python3
"""Suíte do servidor MCP do cofre — sem rede, sem modelo, sem tocar no vault.

    uv run --project .claude/scripts python .claude/scripts/test_mcp_cofre.py

O que ela protege, em ordem de gravidade:

1. **A allowlist de leitura.** É a única coisa entre o cliente MCP e os 184 MB
   de `_raw/`. Um prefixo a mais aqui é um vazamento, e a checagem tem de
   acontecer DEPOIS de normalizar: `memory/../_raw/x` passa por uma conferência
   ingênua de prefixo e sai do cofre.
2. **O destino da escrita.** `cofre_anotar` só pode criar arquivo em
   `00-Inbox/cowork/`. Se um dia alguém aceitar um caminho por parâmetro, estes
   casos quebram.
3. **stdout limpo.** Importar o módulo não pode imprimir nada: stdout é o canal
   JSON-RPC, e uma linha solta derruba a sessão com erro de parse que não
   aponta para a causa.
"""

from __future__ import annotations

import datetime as dt
import io
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mcp_cofre as mc  # noqa: E402

OK = FALHAS = 0


def checa(nome: str, condicao: bool, detalhe: str = "") -> None:
    global OK, FALHAS
    if condicao:
        OK += 1
        if "-v" in sys.argv:
            print(f"  ✔ {nome}")
    else:
        FALHAS += 1
        print(f"  ✘ {nome}" + (f" — {detalhe}" if detalhe else ""))


def fn(ferramenta):
    """As ferramentas são embrulhadas pelo decorador; devolve o callable cru."""
    return getattr(ferramenta, "fn", ferramenta)


print("caminho_seguro — o que entra")
for caminho in (
    "memory/MEMORY.md",
    "memory/trabalho/MEMORY-trabalho.md",
    "memory/pessoal/MEMORY-pessoal.md",
    "00-Inbox/README.md",
    "03-Recursos/README.md",
    "Templates/Projeto.md",
    "/memory/MEMORY.md",          # barra à frente é tolerada
    "  memory/MEMORY.md  ",       # espaço em volta é tolerado
):
    try:
        mc.caminho_seguro(caminho)
        checa(f"aceita {caminho!r}", True)
    except ValueError as erro:
        checa(f"aceita {caminho!r}", False, str(erro))

print("caminho_seguro — o que NÃO entra")
for caminho, porque in (
    ("_raw/manifest.ndjson", "prova bruta: transcrição e extrato"),
    ("_raw/reunioes/x.md", "fala literal de terceiros"),
    ("_normalized/reunioes/gemini/2026-01/x.md", "transcrição normalizada"),
    (".claude/settings.json", "config do agente"),
    (".claude/data/memory.db", "índice"),
    ("state/trabalho/ciclo.json", "state dos ciclos"),
    (".git/config", "git"),
    ("/etc/passwd", "fora do repo"),
    ("../../.ssh/id_rsa", "fora do repo, por subida"),
    ("memory/../_raw/manifest.ndjson", "traversal que normaliza para fora"),
    ("memory/../../secrets.txt", "traversal acima da raiz"),
    ("00-Inbox/../.claude/hooks/guard-bash.sh", "traversal lateral"),
    ("", "vazio"),
    ("memory/x\x00.md", "byte nulo"),
):
    try:
        mc.caminho_seguro(caminho)
        checa(f"recusa {caminho!r} ({porque})", False, "foi aceito")
    except ValueError:
        checa(f"recusa {caminho!r} ({porque})", True)

print("slug")
checa("acento vira ascii", mc.slug("Decisão sobre orçamento") == "decisao-sobre-orcamento")
checa("pontuação vira hífen", mc.slug("A/B: teste!") == "a-b-teste")
checa("vazio tem fallback", mc.slug("") == "nota")
checa("só símbolo tem fallback", mc.slug("!!!") == "nota")
checa("corta no limite", len(mc.slug("x" * 200)) <= 48)
checa("não termina em hífen", not mc.slug("teste---").endswith("-"))

print("fuso duplo")
marca = mc.fuso_duplo(dt.datetime(2026, 11, 24, 15, 30, tzinfo=mc.MADRID))
checa("mostra os dois fusos", "Madrid" in marca and "BRT" in marca, marca)
checa("inverno: delta de 4h", marca == "15:30 Madrid / 11:30 BRT", marca)
verao = mc.fuso_duplo(dt.datetime(2026, 7, 24, 15, 30, tzinfo=mc.MADRID))
checa("verão: delta de 5h", verao == "15:30 Madrid / 10:30 BRT", verao)

print("cofre_ler")
anotar, ler = fn(mc.cofre_anotar), fn(mc.cofre_ler)
checa("recusa fora do escopo", ler("_raw/manifest.ndjson").startswith("recusado:"))
checa("recusa traversal", ler("memory/../.claude/settings.json").startswith("recusado:"))
checa("avisa inexistente", ler("memory/nao-existe-xyz.md").startswith("não encontrado:"))
if (mc.RAIZ / "memory/MEMORY.md").is_file():
    texto = ler("memory/MEMORY.md", limite_kb=1)
    checa("lê e corta no limite", "[cortado em 1 KB]" in texto, f"{len(texto)} chars")

print("cofre_anotar — recusas")
checa("sem título", anotar(titulo="", conteudo="x").startswith("recusado:"))
checa("título só espaço", anotar(titulo="   ", conteudo="x").startswith("recusado:"))
checa("sem conteúdo", anotar(titulo="x", conteudo="").startswith("recusado:"))
checa("conteúdo só espaço", anotar(titulo="x", conteudo="  \n ").startswith("recusado:"))

print("cofre_anotar — escreve só na caixa")
with tempfile.TemporaryDirectory() as tmp:
    real_raiz, real_sync = mc.RAIZ, None
    mc.RAIZ = Path(tmp)
    try:
        saida = anotar(titulo="Nota de teste", conteudo="corpo", origem="suite")
        criados = list((Path(tmp) / mc.CAIXA).glob("*.md"))
        checa("criou exatamente um arquivo", len(criados) == 1, str(criados))
        checa("caiu em 00-Inbox/cowork", "00-Inbox/cowork/" in saida, saida)
        fora = [p for p in Path(tmp).rglob("*") if p.is_file()
                and "00-Inbox/cowork" not in p.as_posix()]
        checa("não escreveu em mais nada", not fora, str(fora))
        if criados:
            corpo = criados[0].read_text(encoding="utf-8")
            checa("tem frontmatter", corpo.startswith("---\n"))
            checa("marca triado: false", "triado: false" in corpo)
            checa("registra a origem", "origem: suite" in corpo)
            checa("hora nos dois fusos", "Madrid /" in corpo and "BRT" in corpo)
            checa("título com aspas no YAML", 'titulo: "Nota de teste"' in corpo)
        # dois no mesmo minuto não se sobrescrevem em silêncio
        anotar(titulo="Outra nota", conteudo="corpo", origem="suite")
        checa("segunda nota é outro arquivo",
              len(list((Path(tmp) / mc.CAIXA).glob("*.md"))) == 2)
    finally:
        mc.RAIZ = real_raiz

print("stdout limpo (o canal JSON-RPC)")
buffer = io.StringIO()
with redirect_stdout(buffer):
    import importlib
    importlib.reload(mc)
checa("recarregar o módulo não imprime nada", buffer.getvalue() == "",
      repr(buffer.getvalue()[:120]))

proc = subprocess.run(
    [sys.executable, "-c",
     f"import sys; sys.path.insert(0, {str(Path(__file__).resolve().parent)!r}); import mcp_cofre"],
    capture_output=True, text=True, timeout=120,
)
checa("importar em processo limpo não imprime em stdout",
      proc.stdout == "", repr(proc.stdout[:200]))

print("wrapper")
wrapper = Path(__file__).resolve().parent / "mcp-cofre"
checa("existe", wrapper.is_file())
checa("é executável", wrapper.stat().st_mode & 0o111)
if wrapper.is_file():
    texto = wrapper.read_text(encoding="utf-8")
    checa("deriva o caminho de si mesmo", "BASH_SOURCE" in texto)
    checa("diagnóstico vai para stderr", ">&2" in texto)

print(f"\n{OK} passaram, {FALHAS} falharam")
raise SystemExit(1 if FALHAS else 0)
