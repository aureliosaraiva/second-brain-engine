"""OAuth da conta Google pessoal.

Esta é a **única credencial de terceiro do sistema inteiro**. O D14 do PRD
previa que não existiria nenhuma; a decisão de acessar a segunda conta Google
por script próprio, em vez de por um segundo `CLAUDE_CONFIG_DIR`, criou esta.
Consequências que valem estar escritas onde o segredo mora:

- Nada disso entra no repositório. `client_secret.json` e `token.json` vivem em
  `~/.config/second-brain/google/`, com permissão 600.
- O `.gitignore` do projeto cobre os dois nomes como rede de segurança, não
  como expectativa.
- O `block-secrets.py` da Fase 7 deixa de ser opcional.

## Sobre o escopo do Gmail

O projeto tem uma regra dura: **rascunho sim, envio não**. Ela **não** é
garantida pelo escopo OAuth, porque o Google não oferece um que permita criar
rascunho e proíba enviar — `gmail.compose` e `gmail.modify` autorizam os dois.
A garantia é o CLI (não existe subcomando de envio) e o hook da Fase 7. Quem
mexer aqui precisa saber disso.

## Sobre o escopo do Drive

`drive.file` só enxerga arquivos criados pelo próprio app, o que não serve para
ler uma planilha de finanças que já existe. Por isso o escopo é o `drive`
completo. É amplo de propósito e não dá para estreitar sem perder a Tarefa #1.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Leitura e escrita nas cinco superfícies, conforme decidido.
SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
]

DEFAULT_DIR = Path.home() / ".config" / "second-brain" / "google"


def config_dir() -> Path:
    """Onde as credenciais vivem. Fora do repositório, sempre."""
    raw = os.environ.get("SECOND_BRAIN_GOOGLE_DIR")
    return Path(raw).expanduser() if raw else DEFAULT_DIR


def client_secret_path() -> Path:
    return config_dir() / "client_secret.json"


def token_path() -> Path:
    return config_dir() / "token.json"


def _secure(path: Path) -> None:
    try:
        path.chmod(0o600)
    except OSError:
        pass


class AuthError(RuntimeError):
    """Erro de autenticação com mensagem já pronta para o usuário."""


def _missing_secret_message() -> str:
    return (
        f"credencial não encontrada em {client_secret_path()}\n\n"
        "Passo a passo, na conta Google PESSOAL (não na da Creditas):\n"
        "  1. console.cloud.google.com → criar um projeto (ex.: 'second-brain')\n"
        "  2. APIs e serviços → Biblioteca → habilitar as cinco:\n"
        "     Gmail API, Google Calendar API, Google Drive API,\n"
        "     Google Docs API, Google Sheets API\n"
        "  3. APIs e serviços → Tela de permissão OAuth → tipo Externo\n"
        "  4. Credenciais → Criar credenciais → ID do cliente OAuth →\n"
        "     tipo 'App para computador'\n"
        f"  5. baixe o JSON e salve como {client_secret_path()}\n"
        "  6. Tela de permissão OAuth → Publicar app (status 'Em produção').\n"
        "     Ver ACCESS_DENIED_HELP abaixo para por que este passo importa.\n\n"
        "Depois rode: ... cli.py auth login"
    )


# Os dois erros que aparecem no primeiro `auth login`, com a correção junto.
# Ambos são de configuração no console, não de código — e o segundo só se
# manifesta uma semana depois, o que o torna caro de diagnosticar sem isto.
ACCESS_DENIED_HELP = """\
Erro 403 access_denied — "o app está em teste e só testadores aprovados
podem acessar".

O app está em modo Testing e o Google barra até o dono do projeto. Duas saídas,
e a segunda é a que você quer:

  (a) Destravar agora: Tela de permissão OAuth → Público-alvo → Usuários de
      teste → + Adicionar usuários → seu e-mail Gmail pessoal.

  (b) Resolver de vez: Tela de permissão OAuth → Publicar app, levando o status
      de 'Testing' para 'Em produção'.

Por que (b) importa, mesmo com (a) funcionando: **em modo Testing o refresh
token expira em 7 dias.** Autoriza hoje, funciona a semana toda, e no oitavo dia
o heartbeat da Fase 6 passa a falhar de madrugada sem nada ter mudado. Em
produção o token para de expirar.

Publicar NÃO exige passar pela verificação do Google. Como o app fica não
verificado, o primeiro consentimento mostra uma tela de aviso: clique em
'Avançado' → 'Acessar <nome do app> (não seguro)'. É o seu app acessando a sua
conta; o aviso protege terceiros, que aqui não existem.\
"""


def load_credentials(*, interactive: bool = False):
    """Devolve credenciais válidas, renovando ou autorizando quando preciso.

    `interactive=False` (o default) nunca abre navegador: se não há token ou
    ele não dá para renovar, falha com instrução. Isso é o que mantém o
    heartbeat da Fase 6 previsível — processo automático não trava esperando
    alguém clicar em consentimento.
    """
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = None
    if token_path().exists():
        try:
            creds = Credentials.from_authorized_user_file(str(token_path()), SCOPES)
        except (ValueError, json.JSONDecodeError):
            creds = None

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            save_credentials(creds)
            return creds
        except Exception as error:
            if not interactive:
                dica = ""
                # `invalid_grant` num token que já funcionou é quase sempre a
                # expiração de 7 dias do modo Testing — não um bug daqui.
                if "invalid_grant" in str(error).lower():
                    dica = (
                        "\n\nO refresh token foi revogado ou expirou. Se o app "
                        "ainda está em modo Testing, é isto:\n\n"
                        f"{ACCESS_DENIED_HELP}"
                    )
                raise AuthError(
                    f"não consegui renovar o token ({error}).\n"
                    f"Rode: ... cli.py auth login{dica}"
                ) from error

    if not interactive:
        raise AuthError(
            "não autenticado. Rode: ... cli.py auth login"
            if client_secret_path().exists()
            else _missing_secret_message()
        )

    return authorize()


def authorize():
    """Fluxo interativo de consentimento. Abre o navegador uma única vez."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not client_secret_path().exists():
        raise AuthError(_missing_secret_message())

    flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_path()), SCOPES)
    try:
        # port=0 pede uma porta livre ao sistema; o redirect_uri do tipo
        # "App para computador" aceita qualquer porta em localhost.
        creds = flow.run_local_server(
            port=0,
            prompt="consent",           # força vir o refresh_token
            access_type="offline",      # sem isso o token morre em 1h e não renova
            open_browser=True,
        )
    except KeyboardInterrupt:
        # Quando o app está em Testing e o e-mail não é testador, o Google mostra
        # o 403 no navegador e nunca chama o callback: o servidor local fica
        # esperando para sempre e o usuário mata com Ctrl+C. É o sintoma mais
        # comum do problema, então trata-se como se fosse ele.
        raise AuthError(
            "autorização interrompida — o navegador não chegou a devolver o "
            f"código.\n\nSe a tela do Google mostrou 403:\n\n{ACCESS_DENIED_HELP}"
        ) from None
    except Exception as error:
        if "access_denied" in str(error).lower():
            raise AuthError(ACCESS_DENIED_HELP) from None
        raise
    save_credentials(creds)
    return creds


def save_credentials(creds) -> None:
    config_dir().mkdir(parents=True, exist_ok=True)
    try:
        config_dir().chmod(0o700)
    except OSError:
        pass
    token_path().write_text(creds.to_json(), encoding="utf-8")
    _secure(token_path())


def service(api: str, version: str, *, interactive: bool = False):
    """Cliente de uma API do Google, já autenticado."""
    from googleapiclient.discovery import build

    creds = load_credentials(interactive=interactive)
    # cache_discovery=False evita o warning de oauth2client ausente e um
    # cache em disco que não queremos gerenciar.
    return build(api, version, credentials=creds, cache_discovery=False)


def whoami(creds=None) -> dict:
    """E-mail da conta autenticada e validade do token."""
    creds = creds or load_credentials()
    email = None
    try:
        from googleapiclient.discovery import build

        info = build("oauth2", "v2", credentials=creds, cache_discovery=False)
        email = info.userinfo().get().execute().get("email")
    except Exception:
        pass
    return {
        "conta": email,
        "valido": bool(creds and creds.valid),
        "expira_em": creds.expiry.isoformat() if creds and creds.expiry else None,
        "escopos": list(creds.scopes or []),
        "token": str(token_path()),
    }


def require_ready() -> None:
    """Falha cedo e com mensagem útil quando o setup não foi feito."""
    if not client_secret_path().exists():
        print(_missing_secret_message(), file=sys.stderr)
        raise SystemExit(2)
