"""Helpers compartilhados pelos módulos das cinco superfícies."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# Fuso duplo (D9 do PRD). O delta Madrid↔BRT oscila entre 4h e 5h ao longo do
# ano; nunca assuma offset fixo — converta com o banco de fusos.
TZ_HOME = ZoneInfo("Europe/Madrid")
TZ_WORK = ZoneInfo("America/Sao_Paulo")


def now_home() -> datetime:
    return datetime.now(TZ_HOME)


def dual_time(value: datetime | str | None) -> str:
    """`2026-09-14T15:30:00+02:00` → `15:30 Madrid / 10:30 BRT`."""
    moment = parse_dt(value)
    if moment is None:
        return "—"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=TZ_HOME)
    return (
        f"{moment.astimezone(TZ_HOME):%H:%M} Madrid / "
        f"{moment.astimezone(TZ_WORK):%H:%M} BRT"
    )


def dual_datetime(value: datetime | str | None) -> str:
    """Igual ao `dual_time`, com a data na frente."""
    moment = parse_dt(value)
    if moment is None:
        return "—"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=TZ_HOME)
    return f"{moment.astimezone(TZ_HOME):%Y-%m-%d} {dual_time(moment)}"


def parse_dt(value: datetime | str | None) -> datetime | None:
    """Aceita ISO 8601 e o RFC 2822 dos cabeçalhos de e-mail.

    O `Date:` do Gmail vem como `Sat, 13 Sep 2026 10:23:45 +0200`, que o
    `fromisoformat` não lê. Sem o segundo formato, toda mensagem aparece sem
    data — e triagem de caixa de entrada sem data não é triagem.
    """
    if value is None or isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    # Data pura (evento de dia inteiro no Calendar).
    if len(text) == 10:
        try:
            return datetime.fromisoformat(text).replace(tzinfo=TZ_HOME)
        except ValueError:
            return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        return parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None


def rfc3339(value: str | datetime, *, end_of_day: bool = False) -> str:
    """Aceita `2026-09-14`, `2026-09-14 15:30` ou ISO completo.

    Data sem hora é interpretada no fuso de residência — é o fuso em que ele
    está quando digita, e errar isso desloca o dia inteiro.
    """
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value).strip().replace("Z", "+00:00")
        if len(text) == 10:
            moment = datetime.fromisoformat(text)
            moment = moment.replace(hour=23, minute=59, second=59) if end_of_day else moment
        else:
            moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=TZ_HOME)
    return moment.isoformat()


def window(days: float) -> tuple[str, str]:
    """Janela do agora até `days` à frente (ou atrás, se negativo)."""
    start = datetime.now(timezone.utc)
    end = start + timedelta(days=days)
    if days < 0:
        start, end = end, start
    return start.isoformat(), end.isoformat()


def emit(data, text: str, as_json: bool) -> int:
    """Saída única de todos os subcomandos: JSON estruturado ou texto PT-BR."""
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    else:
        print(text)
    return 0


def truncate(text: str, width: int) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= width else flat[: width - 1].rstrip() + "…"


def fail(message: str, code: int = 1):
    print(message, file=sys.stderr)
    return code


def api_error(error) -> str:
    """Traduz o HttpError do googleapiclient para algo acionável."""
    from googleapiclient.errors import HttpError

    if not isinstance(error, HttpError):
        return str(error)
    status = getattr(error.resp, "status", "?")
    detail = ""
    try:
        detail = json.loads(error.content.decode()).get("error", {}).get("message", "")
    except Exception:
        detail = error.content.decode(errors="replace")[:200] if error.content else ""
    if status == 403 and "insufficient" in detail.lower():
        return (
            f"HTTP 403 — escopo insuficiente: {detail}\n"
            "O token foi emitido com menos permissões do que este comando pede. "
            "Rode: ... cli.py auth login --force"
        )
    if status == 404:
        return f"HTTP 404 — não encontrado: {detail}"
    return f"HTTP {status} — {detail or error}"
