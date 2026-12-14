"""A sessão de Chrome do segundo cérebro — uma só, persistente, dedicada.

Por que isto existe: os conectores MCP e o CLI `gsuite` cobrem Google, Slack,
Notion, Jira e GitHub. Não cobrem o resto da web logada — LinkedIn, painel de
analytics, extrato que só existe atrás de login. Para esses, o que autentica é
um navegador com cookie, e cookie só persiste se o perfil persistir.

Três decisões que definem o desenho:

1. **Perfil dedicado, nunca o perfil pessoal do Chrome.** Apontar o Playwright
   para `~/Library/Application Support/Google/Chrome` falha enquanto o Chrome
   dele estiver aberto (o `SingletonLock` é exclusivo) e, pior, daria ao agente
   toda sessão que ele tem — banco, e-mail pessoal, painel da empresa. O perfil
   daqui é outro, e o que entra nele é o que ele logou de propósito.

2. **O binário é o Chrome instalado** (`channel="chrome"`), não o Chromium que
   o Playwright baixa. É o que o LinkedIn vê como navegador real, e é o que
   dispensa `playwright install`.

3. **Uma sessão por vez.** Um `user_data_dir` não aceita dois processos. O lock
   aqui existe para que a segunda chamada diga isso em português em vez de
   estourar com o erro de singleton do Chrome, que não aponta para a causa.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()

# Fora do repositório, pela mesma razão que a credencial do Google mora fora:
# o que há aqui dentro é sessão autenticada — cookie de LinkedIn vale tanto
# quanto uma senha. `.claude/data/` é gitignored, mas gitignore é rede de
# segurança, não fronteira.
BASE = Path.home() / ".config" / "second-brain" / "browser"
PERFIL = BASE / "chrome"
LOCK = BASE / ".lock"

# Chrome real instalado. O caminho é fixo no macOS; `channel="chrome"` resolve
# sozinho, e este caminho existe só para o diagnóstico dizer o que falta.
CHROME_APP = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

UA_VIEWPORT = {"width": 1440, "height": 900}

# Plataformas conhecidas. `sonda` é uma URL que só responde conteúdo para quem
# está logado; `parede` é o que a URL final contém quando a sessão morreu —
# comparar a URL de chegada é mais estável que caçar seletor, porque o que o
# site faz com visitante anônimo é redirecionar.
PLATAFORMAS: dict[str, dict[str, str]] = {
    "linkedin": {
        "nome": "LinkedIn",
        "host": "linkedin.com",
        "login": "https://www.linkedin.com/login",
        "sonda": "https://www.linkedin.com/feed/",
        "parede": "login|authwall|checkpoint|signup",
    },
    "medium": {
        "nome": "Medium",
        "host": "medium.com",
        "login": "https://medium.com/m/signin",
        "sonda": "https://medium.com/me/stats",
        "parede": "signin|/m/signin",
    },
    "substack": {
        "nome": "Substack",
        "host": "substack.com",
        "login": "https://substack.com/sign-in",
        "sonda": "https://substack.com/home",
        "parede": "sign-in",
    },
}


class BrowserError(RuntimeError):
    """Falha com mensagem acionável — o CLI a imprime e sai 1."""


# --- lock -------------------------------------------------------------------
# `mkdir` é atômico em qualquer POSIX, e é o mesmo mecanismo que os hooks usam
# (macOS não tem flock(1)). Lock órfão — processo morto, reboot no meio de uma
# coleta — é detectado pelo pid registrado dentro dele.


@contextmanager
def lock(timeout: int = 20):
    BASE.mkdir(parents=True, exist_ok=True)
    esperou = 0.0
    while True:
        try:
            LOCK.mkdir()
            break
        except FileExistsError:
            dono = (LOCK / "pid").read_text().strip() if (LOCK / "pid").exists() else ""
            if dono.isdigit() and not _vivo(int(dono)):
                shutil.rmtree(LOCK, ignore_errors=True)
                continue
            esperou += 0.2
            if esperou >= timeout:
                raise BrowserError(
                    "Já há um comando de browser rodando neste perfil "
                    f"(pid {dono or '?'}).\n"
                    "Um user_data_dir não aceita dois processos. Espere o outro "
                    "terminar, ou feche a janela do Chrome aberta pelo `login`."
                )
            time.sleep(0.2)
    try:
        (LOCK / "pid").write_text(str(os.getpid()))
        yield
    finally:
        shutil.rmtree(LOCK, ignore_errors=True)


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# --- abertura ---------------------------------------------------------------


@contextmanager
def contexto(*, headed: bool = False, timeout_ms: int = 30_000):
    """Abre o perfil persistente e devolve `(context, page)`.

    Sempre fecha o contexto no fim: o Chrome só grava cookie no disco no
    encerramento limpo, e uma coleta que mata o processo perde o login que ela
    mesma renovou.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:  # pragma: no cover - ambiente sem a dependência
        raise BrowserError(
            "playwright não está instalado no ambiente do projeto.\n"
            "Rode: uv add --project .claude/scripts 'playwright>=1.56'"
        ) from error

    if not CHROME_APP.exists():
        raise BrowserError(
            f"Google Chrome não encontrado em {CHROME_APP}.\n"
            "Instale com: brew install --cask google-chrome"
        )

    PERFIL.mkdir(parents=True, exist_ok=True)
    _limpar_singleton_orfao()

    with lock():
        playwright = sync_playwright().start()
        try:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(PERFIL),
                channel="chrome",
                headless=not headed,
                viewport=UA_VIEWPORT,
                locale="pt-BR",
                timezone_id="Europe/Madrid",
                args=[
                    # Sem isto o `navigator.webdriver` fica true e parte dos
                    # sites logados trata a sessão como automação — o sintoma é
                    # challenge de segurança, não erro.
                    "--disable-blink-features=AutomationControlled",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-features=Translate,MediaRouter",
                ],
            )
        except Exception as error:
            playwright.stop()
            raise BrowserError(_traduzir_lancamento(error)) from error

        context.set_default_timeout(timeout_ms)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            yield context, page
        finally:
            try:
                context.close()
            finally:
                playwright.stop()


def _limpar_singleton_orfao() -> None:
    """Chrome morto deixa `SingletonLock` para trás, e o próximo lançamento
    falha com uma mensagem sobre diretório de perfil em uso que não diz isso.
    O link aponta para `<host>-<pid>`; pid morto é lixo, e só então se remove.
    """
    alvo = PERFIL / "SingletonLock"
    if not alvo.is_symlink():
        return
    destino = os.readlink(alvo)
    pid = destino.rsplit("-", 1)[-1]
    if pid.isdigit() and not _vivo(int(pid)):
        for nome in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
            caminho = PERFIL / nome
            if caminho.is_symlink() or caminho.exists():
                caminho.unlink(missing_ok=True)


def _traduzir_lancamento(error: Exception) -> str:
    texto = str(error)
    if "ProcessSingleton" in texto or "profile" in texto.lower() and "use" in texto.lower():
        return (
            "O perfil dedicado já está aberto em outro processo do Chrome.\n"
            "Feche a janela aberta pelo `login` e tente de novo."
        )
    if "Executable doesn't exist" in texto or "channel" in texto:
        return (
            "Playwright não encontrou o canal `chrome`.\n"
            "Confirme que o Google Chrome está instalado em /Applications."
        )
    return f"falha ao abrir o Chrome: {texto.splitlines()[0] if texto else error}"


# --- navegação --------------------------------------------------------------


def ir_para(page, url: str, *, esperar: str | None = None, rolar: int = 0,
            pausa_ms: int = 1200) -> str:
    """Navega, espera a rede assentar e rola o que for pedido.

    A rolagem existe porque toda linha do tempo moderna carrega sob demanda: a
    primeira tela de um feed de LinkedIn tem 3 posts, e sem rolar a coleta
    devolve 3 com cara de "é tudo que existe".
    """
    page.goto(url, wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass  # site com polling nunca fica ocioso; seguir com o que já carregou
    if esperar:
        page.wait_for_selector(esperar)
    for _ in range(max(0, rolar)):
        page.mouse.wheel(0, 2400)
        page.wait_for_timeout(pausa_ms)
    return page.url


def texto_da_pagina(page) -> str:
    """O texto que um humano vê, sem script, estilo nem navegação repetida.

    `innerText` respeita o que está oculto por CSS, que é justamente o que
    distingue conteúdo de menu colapsado — `textContent` traria os dois.
    """
    return page.evaluate(
        """() => {
            const morto = ['script','style','noscript','svg','template','iframe'];
            const clone = document.body.cloneNode(true);
            clone.querySelectorAll(morto.join(',')).forEach(n => n.remove());
            const alvo = document.querySelector('main') ? 'main' : 'body';
            const raiz = alvo === 'main' ? document.querySelector('main') : document.body;
            return (raiz.innerText || '').replace(/\\n{3,}/g, '\\n\\n').trim();
        }"""
    )


def links_da_pagina(page) -> list[dict[str, str]]:
    return page.evaluate(
        """() => Array.from(document.querySelectorAll('a[href]'))
            .map(a => ({texto: (a.innerText || '').trim().slice(0, 120), url: a.href}))
            .filter(l => l.url.startsWith('http'))"""
    )


# --- estado do perfil, sem rede ---------------------------------------------


def perfil_existe() -> bool:
    return (PERFIL / "Default").is_dir()


def tamanho_perfil() -> int:
    if not PERFIL.exists():
        return 0
    return sum(f.stat().st_size for f in PERFIL.rglob("*") if f.is_file())


def cookies_por_host(minimo: int = 1) -> list[dict]:
    """Quais domínios têm cookie, e até quando — sem ler um único valor.

    O banco guarda o valor encriptado pelo Keychain; nada aqui o toca. O que
    interessa é a existência e a validade, que é o que responde "ainda estou
    logado nisso?" sem gastar uma navegação.
    """
    banco = PERFIL / "Default" / "Cookies"
    if not banco.exists():
        return []
    # Cópia porque o Chrome pode estar com o arquivo travado, e porque leitura
    # sobre o banco vivo pode ver página pela metade.
    with tempfile.TemporaryDirectory() as tmp:
        copia = Path(tmp) / "Cookies"
        shutil.copy2(banco, copia)
        for extra in ("-wal", "-shm"):
            origem = banco.with_name(banco.name + extra)
            if origem.exists():
                shutil.copy2(origem, copia.with_name(copia.name + extra))
        try:
            con = sqlite3.connect(f"file:{copia}?mode=ro", uri=True)
            linhas = con.execute(
                "SELECT host_key, COUNT(*), MAX(expires_utc) "
                "FROM cookies GROUP BY host_key"
            ).fetchall()
            con.close()
        except sqlite3.Error:
            return []

    saida = []
    for host, quantos, expira in linhas:
        if quantos < minimo:
            continue
        saida.append(
            {
                "host": host.lstrip("."),
                "cookies": quantos,
                "expira": _chrome_epoch(expira),
            }
        )
    return sorted(saida, key=lambda item: (-item["cookies"], item["host"]))


def _chrome_epoch(valor: int | None) -> str | None:
    """O Chrome conta microssegundos desde 1601-01-01, não desde 1970."""
    if not valor:
        return None
    try:
        base = datetime(1601, 1, 1, tzinfo=timezone.utc)
        return (base + timedelta(microseconds=int(valor))).isoformat(timespec="seconds")
    except (OverflowError, ValueError):
        return None


def sessoes_no_disco() -> dict[str, bool]:
    """Palpite barato, sem rede: há cookie para o host da plataforma?

    Cookie presente não prova sessão válida — ele pode ter expirado do lado do
    servidor. É triagem, e quem confirma é `verificar`, que navega.
    """
    hosts = {item["host"] for item in cookies_por_host()}
    return {
        slug: any(h == dados["host"] or h.endswith("." + dados["host"]) for h in hosts)
        for slug, dados in PLATAFORMAS.items()
    }


def verificar_sessao(page, slug: str) -> dict:
    """Navega à sonda da plataforma e olha onde parou."""
    dados = PLATAFORMAS[slug]
    import re

    final = ir_para(page, dados["sonda"])
    caiu = bool(re.search(dados["parede"], final, re.I))
    return {
        "plataforma": slug,
        "nome": dados["nome"],
        "logado": not caiu,
        "url_final": final,
    }


def aviso_stdin() -> None:
    """O `login` é o único comando que espera gente do outro lado."""
    if not sys.stdin.isatty():
        print(
            "aviso: sem terminal interativo — a janela do Chrome vai abrir "
            "mesmo assim, e o comando termina quando você fechá-la.",
            file=sys.stderr,
        )
