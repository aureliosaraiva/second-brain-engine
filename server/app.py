#!/usr/bin/env python3
"""Servidor MCP do Personal OS, por HTTP.

Uma instância atende um workspace: o vault chega montado em SECOND_BRAIN_ROOT e
o perfil vem de <vault>/workspace/config.env. Os agentes são clientes; nenhum
deles roda dentro do vault. Toda regra de acesso é aplicada aqui, no servidor,
e por isso vale para qualquer agente.

    PERSONAL_OS_TOKEN=<segredo> python server/app.py

Variáveis: PERSONAL_OS_TOKEN (obrigatória, salvo PERSONAL_OS_AUTH=off em teste local), PERSONAL_OS_HOST (0.0.0.0),
PERSONAL_OS_PORT (8080), SECOND_BRAIN_ROOT, SECOND_BRAIN_DATA_DIR,
SECOND_BRAIN_MODELS_DIR.
"""
from __future__ import annotations

import hmac
import json
import os
import subprocess
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE / "compat" / ".claude" / "scripts"))

# O servidor não faz commit nem push: quem versiona o vault é uma etapa própria.
os.environ.setdefault("SECOND_BRAIN_MCP_SEM_SYNC", "1")

import mcp_cofre  # noqa: E402
from sb_paths import data_dir, profile, vault_root  # noqa: E402

import versionar  # noqa: E402

servidor = mcp_cofre.servidor
INSTRUCOES = ENGINE / "instructions"
SKILLS = INSTRUCOES / "skills"
LIMITE_KB = 256


def _indice() -> dict:
    return json.loads((INSTRUCOES / "index.json").read_text(encoding="utf-8"))["skills"]


def _visiveis() -> list[str]:
    perfil = profile()
    return sorted(
        nome for nome, meta in _indice().items()
        if perfil in meta.get("workspaces", []) and (SKILLS / nome / "SKILL.md").is_file()
    )


def _descricao(nome: str) -> str:
    try:
        texto = (SKILLS / nome / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if texto.startswith("---"):
        for linha in texto.split("---", 2)[1].splitlines():
            if linha.strip().startswith("description:"):
                return linha.split(":", 1)[1].strip().strip("\"'")[:300]
    return ""


@servidor.tool(
    description=(
        "Identifica o workspace que este servidor atende: perfil (pessoal ou "
        "trabalho), versão do engine e se o índice de busca existe. Chame "
        "primeiro, para saber com que dados está falando."
    )
)
def workspace_info() -> str:
    versao = (ENGINE / "VERSION").read_text().strip() if (ENGINE / "VERSION").is_file() else "desconhecida"
    return json.dumps(
        {
            "perfil": profile(),
            "engine": versao,
            "indice_existe": (data_dir() / "memory.db").is_file(),
            "instrucoes": len(_visiveis()),
        },
        ensure_ascii=False,
    )


@servidor.tool(
    description=(
        "Lista os procedimentos (instruções) disponíveis neste workspace, com "
        "uma linha sobre quando usar cada um. Leia o procedimento com "
        "instrucao_ler antes de executar a tarefa correspondente."
    )
)
def instrucoes_listar() -> str:
    return json.dumps(
        [{"nome": n, "quando_usar": _descricao(n)} for n in _visiveis()],
        ensure_ascii=False, indent=1,
    )


@servidor.tool(
    description=(
        "Devolve o texto de um procedimento. 'arquivo' é opcional e aponta para "
        "um arquivo de apoio dentro do procedimento (por exemplo "
        "references/voz.md); sem ele vem o SKILL.md."
    )
)
def instrucao_ler(nome: str, arquivo: str = "SKILL.md") -> str:
    if nome not in _visiveis():
        return f"procedimento '{nome}' não existe neste workspace. Use instrucoes_listar."
    base = (SKILLS / nome).resolve()
    alvo = (base / arquivo).resolve()
    # Confere depois do resolve(): 'references/../../outro/SKILL.md' sairia da pasta.
    if base != alvo and base not in alvo.parents:
        return "caminho fora do procedimento."
    if not alvo.is_file():
        outros = sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_file())
        return f"'{arquivo}' não existe em {nome}. Arquivos: {', '.join(outros[:40])}"
    dados = alvo.read_bytes()[: LIMITE_KB * 1024]
    return dados.decode("utf-8", errors="replace")


import dominio  # noqa: E402

dominio.registrar(servidor)

# A captura do legado gravava e chamava o sync.sh. Aqui quem versiona é o engine:
# a ferramenta original é substituída por uma que grava e faz o commit.
servidor.remove_tool("cofre_anotar")


@servidor.tool(
    description=(
        "Registra o que foi aprendido ou decidido nesta sessão na caixa de "
        "entrada do workspace. Cria sempre um arquivo novo, nunca edita nota "
        "existente, e o engine faz o commit. Use ao fim de uma sessão que "
        "produziu algo que deve durar."
    )
)
def cofre_anotar(titulo: str, conteudo: str, origem: str = "agente") -> str:
    raiz = vault_root()
    if not os.access(raiz, os.W_OK):
        return "recusado: este servidor atende o workspace somente para leitura."
    resposta = mcp_cofre.cofre_anotar(titulo, conteudo, origem)
    if not resposta.startswith("gravado em "):
        return resposta
    rel = resposta[len("gravado em "):].split(" ", 1)[0]
    if not versionar.versionavel(raiz):
        return f"gravado em {rel} (vault sem Git: sem commit)"
    try:
        commit = versionar.registrar(raiz, [rel], f"chore(inbox): capture note from {mcp_cofre.slug(origem) or 'agente'}")
    except (RuntimeError, OSError, subprocess.SubprocessError) as erro:
        return f"gravado em {rel}, mas o commit falhou ({erro}). O arquivo está salvo."
    return f"gravado em {rel}, commit {commit}; {versionar.enviar(raiz)}."


class Portaria:
    """Exige 'Authorization: Bearer <token>' em tudo, menos em /healthz."""

    def __init__(self, app, token: str | None):
        self.app = app
        self.token = token.encode() if token else None  # None: sem autenticação (teste local)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope["path"] == "/healthz":
            return await self._responder(send, 200, b'{"ok":true}')
        if self.token is None:
            return await self.app(scope, receive, send)
        cabecalhos = dict(scope.get("headers") or [])
        recebido = cabecalhos.get(b"authorization", b"")
        esperado = b"Bearer " + self.token
        if not hmac.compare_digest(recebido, esperado):
            return await self._responder(send, 401, b'{"erro":"nao autorizado"}')
        return await self.app(scope, receive, send)

    @staticmethod
    async def _responder(send, status: int, corpo: bytes):
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": corpo})


def criar_app(token: str | None, host: str = "0.0.0.0"):
    return Portaria(servidor.streamable_http_app(host=host), token)


def main() -> int:
    # A autenticação só se desliga de propósito, com PERSONAL_OS_AUTH=off: serve
    # para teste local com a porta publicada apenas em loopback. Nunca em rede.
    sem_auth = os.environ.get("PERSONAL_OS_AUTH", "").strip().lower() == "off"
    token: str | None = os.environ.get("PERSONAL_OS_TOKEN", "").strip()
    if sem_auth:
        token = None
        print("AVISO: PERSONAL_OS_AUTH=off — servidor SEM autenticação. Use só com a porta em 127.0.0.1.", file=sys.stderr)
    elif len(token) < 24:
        print("PERSONAL_OS_TOKEN ausente ou curto (mínimo 24 caracteres): o servidor não sobe sem ele "
              "(ou PERSONAL_OS_AUTH=off para teste local).", file=sys.stderr)
        return 2
    raiz = vault_root()
    if not (raiz / "workspace" / "config.env").is_file():
        print(f"{raiz} não é um vault (falta workspace/config.env).", file=sys.stderr)
        return 2
    import uvicorn

    host = os.environ.get("PERSONAL_OS_HOST", "0.0.0.0")
    porta = int(os.environ.get("PERSONAL_OS_PORT", "8080"))
    print(f"personal-os mcp: perfil={profile()} vault={raiz} em {host}:{porta}/mcp", file=sys.stderr)
    uvicorn.run(criar_app(token, host), host=host, port=porta, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
