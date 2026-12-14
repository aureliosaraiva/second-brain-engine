"""Ferramentas de leitura de domínio.

Cada uma responde a uma pergunta do dono com os dados do workspace, sem expor
arquivo nem comando: o agente pede "as reuniões do dia 11" e não "rode este
script". Por baixo, reaproveitam os CLIs do legado, que são determinísticos e
têm suíte própria; os argumentos são validados aqui antes de chegar a eles.

Nenhuma destas ferramentas grava no vault nem fala com serviço externo.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from sb_paths import profile, vault_root

SCRIPTS = Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"
LIMITE = 200_000
DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NOTA = re.compile(r"^[\w .\-/À-ÿ]{1,120}$")

SECOES_QUADRO = {
    "atencao": "Atenção",
    "andamento": "Em andamento",
    "proximas": "Próximas",
    "aguardando": "Aguardando",
    "inbox": "Inbox",
}


def _cli(script: str, *args: str, timeout: int = 90) -> tuple[int, str]:
    """Roda um CLI do engine sobre o vault deste servidor. Só leitura."""
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / script), *args],
        cwd=vault_root(), capture_output=True, text=True, timeout=timeout,
    )
    saida = proc.stdout if proc.stdout.strip() else proc.stderr
    return proc.returncode, saida[:LIMITE]


def _so_trabalho() -> str | None:
    if profile() != "trabalho":
        return "esta ferramenta só existe no workspace de trabalho; este servidor atende o pessoal."
    return None


def _secoes(arquivo: Path) -> list[tuple[str, str]]:
    """[(título, corpo)] das seções de nível 2 de um Markdown."""
    if not arquivo.is_file():
        return []
    partes, titulo, corpo = [], None, []
    for linha in arquivo.read_text(encoding="utf-8", errors="replace").splitlines():
        if linha.startswith("## "):
            if titulo is not None:
                partes.append((titulo, "\n".join(corpo).strip()))
            titulo, corpo = linha[3:].strip(), []
        elif titulo is not None:
            corpo.append(linha)
    if titulo is not None:
        partes.append((titulo, "\n".join(corpo).strip()))
    return partes


def _arquivos_de_memoria() -> list[Path]:
    raiz, perfil = vault_root(), profile()
    return [raiz / "memory" / "MEMORY.md", raiz / "memory" / perfil / f"MEMORY-{perfil}.md"]


def registrar(servidor) -> None:
    @servidor.tool(
        description=(
            "As reuniões de um dia (data no fuso de Brasília), já casando as duas "
            "fontes de gravação numa entrada só: título, horário nos dois fusos, "
            "se o dono estava presente, e o resumo de cada fonte. Diz também se "
            "a captura daquele dia já está completa. Só no workspace de trabalho."
        )
    )
    def reunioes_do_dia(data: str, max_resumo: int = 1200) -> str:
        """
        Args:
            data: o dia, no formato AAAA-MM-DD.
            max_resumo: teto de caracteres do resumo de cada fonte (200 a 6000).
        """
        if (nao := _so_trabalho()):
            return nao
        if not DATA.match(data or ""):
            return "data inválida: use AAAA-MM-DD."
        teto = str(max(200, min(int(max_resumo), 6000)))
        codigo, saida = _cli("reunioes_dia.py", data, "--json", "--max-resumo", teto)
        return saida if codigo == 0 else f"não foi possível ler as reuniões de {data}: {saida[-400:]}"

    @servidor.tool(
        description=(
            "Execuções agendadas que deveriam ter acontecido e não deixaram "
            "registro neste workspace, nos últimos dias, com o horário nos dois "
            "fusos. Lista vazia significa que nada faltou no período."
        )
    )
    def execucoes_faltas(dias: int = 2) -> str:
        """
        Args:
            dias: quantos dias para trás olhar (1 a 14).
        """
        n = str(max(1, min(int(dias), 14)))
        codigo, saida = _cli("execucoes.py", "faltas", "--dias", n, "--perfil", profile(), "--json")
        # O CLI sai 1 quando há falta: é resposta, não erro.
        return saida if codigo in (0, 1) and saida.strip().startswith("{") else f"não foi possível consultar: {saida[-400:]}"

    @servidor.tool(
        description=(
            "Lista as seções da memória consolidada deste workspace (a comum e a "
            "do perfil), com o tamanho de cada uma. Use antes de memoria_secao."
        )
    )
    def memoria_secoes() -> str:
        raiz = vault_root()
        fora = []
        for arq in _arquivos_de_memoria():
            for titulo, corpo in _secoes(arq):
                fora.append({"arquivo": arq.relative_to(raiz).as_posix(), "secao": titulo, "linhas": corpo.count("\n") + 1})
        return json.dumps(fora, ensure_ascii=False, indent=1)

    @servidor.tool(
        description=(
            "Devolve o texto de uma seção da memória consolidada, pelo título "
            "(ou parte dele). É a memória curada: lições, preferências, decisões, "
            "projetos, fatos."
        )
    )
    def memoria_secao(titulo: str) -> str:
        alvo = (titulo or "").strip().lower()
        if not alvo:
            return "informe o título (ou parte) da seção; veja memoria_secoes."
        for arq in _arquivos_de_memoria():
            for nome, corpo in _secoes(arq):
                if alvo in nome.lower():
                    return f"## {nome}\n\n{corpo}"[:LIMITE]
        return f"nenhuma seção com '{titulo}'. Veja memoria_secoes."

    @servidor.tool(
        description=(
            "As decisões registradas na memória deste workspace, uma por item. "
            "'termo' filtra pelas que mencionam uma palavra (projeto, pessoa, "
            "sistema). São decisões já consolidadas, com data e contexto quando "
            "o registro original os traz; o que foi só dito em reunião e não "
            "promovido à memória não aparece aqui."
        )
    )
    def decisoes_listar(termo: str = "", limite: int = 40) -> str:
        """
        Args:
            termo: palavra que a decisão deve mencionar; vazio traz todas.
            limite: máximo de itens (1 a 200).
        """
        itens: list[str] = []
        for arq in _arquivos_de_memoria():
            for nome, corpo in _secoes(arq):
                if "decis" not in nome.lower():
                    continue
                atual: list[str] = []
                for linha in corpo.splitlines():
                    if linha.startswith("- "):
                        if atual:
                            itens.append("\n".join(atual))
                        atual = [linha]
                    elif atual and (linha.startswith(" ") or not linha.strip()):
                        atual.append(linha)
                    elif atual:
                        itens.append("\n".join(atual)); atual = []
                if atual:
                    itens.append("\n".join(atual))
        if not itens:
            return "a memória deste workspace não tem seção de decisões."
        alvo = (termo or "").strip().lower()
        achados = [i.strip() for i in itens if alvo in i.lower()]
        teto = max(1, min(int(limite), 200))
        cabecalho = f"{len(achados)} decisão(ões)" + (f" mencionando '{termo}'" if alvo else "") + (f"; mostrando {teto}" if len(achados) > teto else "")
        return (cabecalho + "\n\n" + "\n\n".join(achados[:teto]))[:LIMITE]

    @servidor.tool(
        description=(
            "O quadro de tarefas, por seção: atencao (vencidas, vencendo em 48h e "
            "prioridade máxima), andamento, proximas, aguardando, inbox. ATENÇÃO: "
            "é um espelho gerado a partir do sistema de tarefas; a primeira linha "
            "da resposta diz quando foi gerado, e pode estar defasado."
        )
    )
    def tarefas_quadro(secao: str = "atencao") -> str:
        chave = (secao or "").strip().lower()
        if chave not in SECOES_QUADRO:
            return "seção inválida. Use: " + ", ".join(SECOES_QUADRO)
        arq = vault_root() / "memory" / "tarefas.md"
        if not arq.is_file():
            return "este workspace não tem o espelho de tarefas."
        texto = arq.read_text(encoding="utf-8", errors="replace")
        gerado = re.search(r"^atualizado:\s*(\S+)", texto, re.M)
        resumo = re.search(r"^_\d+ aberta\(s\).*$", texto, re.M)
        for nome, corpo in _secoes(arq):
            if SECOES_QUADRO[chave].lower() in nome.lower():
                topo = f"espelho gerado em {gerado.group(1) if gerado else 'data desconhecida'}"
                if resumo:
                    topo += " · " + resumo.group(0).strip("_")
                return f"{topo}\n\n## {nome}\n\n{corpo}"[:LIMITE]
        return f"o espelho não tem a seção '{SECOES_QUADRO[chave]}'."

    @servidor.tool(
        description=(
            "Para uma nota do workspace, quem aponta para ela e para onde ela "
            "aponta. Serve para achar contexto relacionado a uma pessoa, projeto "
            "ou tema a partir do nome da nota."
        )
    )
    def nota_vizinhos(nota: str) -> str:
        """
        Args:
            nota: nome da nota, sem extensão (ex.: o nome de uma pessoa ou projeto).
        """
        if not NOTA.match(nota or "") or ".." in nota:
            return "nome de nota inválido."
        codigo, saida = _cli("graph.py", "backlinks", nota)
        return saida if saida.strip() else f"nada encontrado para '{nota}' (código {codigo})."

    @servidor.tool(
        description=(
            "Inventário dos documentos originais guardados neste workspace: "
            "quantos há por tipo e fonte e quantos ainda não foram destilados em "
            "nota. Não devolve o conteúdo de nenhum documento."
        )
    )
    def ingestao_status() -> str:
        codigo, saida = _cli("ingest.py", "status")
        return saida if codigo == 0 else f"não foi possível ler o inventário: {saida[-400:]}"
