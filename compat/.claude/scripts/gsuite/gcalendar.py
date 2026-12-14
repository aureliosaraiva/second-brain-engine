"""Google Calendar da conta pessoal.

Nome com prefixo `g` de propósito: um `calendar.py` solto no diretório do
script sombrearia o módulo `calendar` da stdlib, que as libs do Google usam
por baixo. O bug que isso causa aparece longe daqui e não parece com o que é.
"""

from __future__ import annotations

from common import dual_datetime, parse_dt, rfc3339, truncate, window


def _service():
    import auth

    return auth.service("calendar", "v3")


def calendars() -> list[dict]:
    api = _service()
    items = api.calendarList().list().execute().get("items", [])
    return [
        {
            "id": item["id"],
            "nome": item.get("summary"),
            "principal": bool(item.get("primary")),
            "fuso": item.get("timeZone"),
            "acesso": item.get("accessRole"),
        }
        for item in items
    ]


def _when(event: dict, key: str) -> str | None:
    node = event.get(key, {})
    return node.get("dateTime") or node.get("date")


def _summarize(event: dict, calendar_id: str) -> dict:
    inicio, fim = _when(event, "start"), _when(event, "end")
    # Evento de dia inteiro não tem hora, e convertê-lo de fuso produz mentira:
    # "2026-09-14 00:00 Madrid / 19:00 BRT" mistura a data de um fuso com a
    # hora do outro (19:00 BRT é do dia 13). Data pura, sem conversão.
    dia_inteiro = "date" in (event.get("start") or {})
    return {
        "id": event.get("id"),
        "calendario": calendar_id,
        "titulo": event.get("summary") or "(sem título)",
        "inicio": f"{inicio} (dia inteiro)" if dia_inteiro else dual_datetime(inicio),
        "fim": fim if dia_inteiro else dual_datetime(fim),
        "inicio_iso": inicio,
        "dia_inteiro": dia_inteiro,
        "local": event.get("location"),
        "organizador": (event.get("organizer") or {}).get("email"),
        "participantes": [
            {"email": a.get("email"), "resposta": a.get("responseStatus")}
            for a in event.get("attendees", []) or []
        ],
        "conferencia": (event.get("conferenceData") or {}).get("entryPoints", [{}])[0].get("uri"),
        "descricao": truncate(event.get("description") or "", 400) or None,
        "link": event.get("htmlLink"),
    }


def events(days: float = 1, calendar_id: str = "primary", limit: int = 50) -> list[dict]:
    api = _service()
    start, end = window(days)
    found = (
        api.events()
        .list(
            calendarId=calendar_id,
            timeMin=start,
            timeMax=end,
            singleEvents=True,      # expande recorrência em ocorrências reais
            orderBy="startTime",
            maxResults=limit,
        )
        .execute()
        .get("items", [])
    )
    return [_summarize(item, calendar_id) for item in found]


def agenda(days: float = 1, limit: int = 50) -> list[dict]:
    """Todos os calendários de uma vez, em ordem cronológica.

    É isto que o briefing diário consome — perguntar calendário por calendário
    e juntar na mão é o tipo de coisa que o agente erra.
    """
    out: list[dict] = []
    for item in calendars():
        try:
            out.extend(events(days, item["id"], limit))
        except Exception:
            continue  # calendário compartilhado sem permissão de leitura
    out.sort(key=lambda e: (parse_dt(e["inicio_iso"]) is None, parse_dt(e["inicio_iso"])))
    return out[:limit]


def create(
    summary: str,
    start: str,
    end: str,
    *,
    calendar_id: str = "primary",
    description: str = "",
    location: str = "",
    attendees: list[str] | None = None,
) -> dict:
    api = _service()
    body = {
        "summary": summary,
        "start": {"dateTime": rfc3339(start)},
        "end": {"dateTime": rfc3339(end)},
    }
    if description:
        body["description"] = description
    if location:
        body["location"] = location
    if attendees:
        body["attendees"] = [{"email": email} for email in attendees]
    created = api.events().insert(calendarId=calendar_id, body=body).execute()
    return _summarize(created, calendar_id)


def delete(event_id: str, calendar_id: str = "primary") -> dict:
    api = _service()
    api.events().delete(calendarId=calendar_id, eventId=event_id).execute()
    return {"id": event_id, "calendario": calendar_id, "removido": True}


def render_calendars(items: list[dict]) -> str:
    if not items:
        return "nenhum calendário"
    return "\n".join(
        f"{'*' if item['principal'] else ' '} {item['nome']}  ({item['id']}) · {item['acesso']}"
        for item in items
    )


def render_events(items: list[dict]) -> str:
    if not items:
        return "nenhum evento na janela"
    lines = []
    for item in items:
        lines.append(f"{item['inicio']}  {item['titulo']}")
        detalhes = []
        if item.get("local"):
            detalhes.append(truncate(item["local"], 50))
        if item.get("conferencia"):
            detalhes.append(item["conferencia"])
        if item.get("participantes"):
            detalhes.append(f"{len(item['participantes'])} participante(s)")
        if detalhes:
            lines.append("    " + " · ".join(detalhes))
        lines.append(f"    id {item['id']} · {item['calendario']}")
        lines.append("")
    return "\n".join(lines).rstrip()
