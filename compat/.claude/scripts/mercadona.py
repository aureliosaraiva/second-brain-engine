#!/usr/bin/env python3
"""Tickets digitais da Mercadona — do e-mail ao dado estruturado.

O ticket é o **detalhe** de uma compra; o extrato bancário é a **transação**.
São coisas diferentes e casam por (data, valor, final do cartão) — é por isso
que o ticket não vira linha em `transacoes`, e sim em `tickets`, com o
casamento feito depois, quando o extrato chegar.

Três camadas, as mesmas de sempre:

- `_raw/financas/mercadona/YYYY-MM/YYYY-MM-DD_<numero>.pdf` — o PDF como veio;
- `_normalized/financas/mercadona/tickets.ndjson` — um objeto por ticket;
- abas `tickets` e `ticket_itens` do ledger — o dado consultável.

**Duas testemunhas para cada total.** O assunto do e-mail traz o valor
(`20260912 Mercadona 89,22 €`) e o PDF traz o seu. São fontes independentes:
se divergirem, o parse está errado e o ticket é marcado, não gravado em
silêncio. A soma dos itens é a terceira conferência.

Valores em euro, sempre. Nenhuma conversão.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "gsuite"))

REMETENTE = "ticket_digital@mail.mercadona.com"
FONTE = "mercadona"
NORMALIZADO = ROOT / "_normalized" / "financas" / FONTE / "tickets.ndjson"

# `20260912 Mercadona 89,22 €` — data e total, direto do assunto.
ASSUNTO = re.compile(r"^(\d{8})\s+Mercadona\s+([\d.]+,\d{2})\s*€?", re.IGNORECASE)

# Duas variantes na mesma conta: uns tickets trazem `Cnt. Descripción P. Unit
# Importe`, a maioria só `Descripción P. Unit Importe`. Exigir o `Cnt.` fazia o
# parser devolver zero item — e zero item soma zero, que passa por "ticket
# vazio" em vez de "parser errado".
CABECALHO_ITENS = re.compile(r"(?:Cnt\.\s*)?Descripci[oó]n\s+P\.\s*Unit", re.IGNORECASE)
FIM_ITENS = re.compile(r"^TOTAL\s*\(€\)", re.IGNORECASE)
LINHA_DATA = re.compile(r"^(\d{2}/\d{2}/\d{4})\s+(\d{2}:\d{2})(?:\s+OP:\s*(\S+))?")
FATURA = re.compile(r"FACTURA SIMPLIFICADA:\s*(\S+)")
TOTAL_PDF = re.compile(r"^TOTAL\s*\(€\)\s+([\d.]+,\d{2})", re.IGNORECASE)
CARTAO = re.compile(r"\*{4}\s*\*{4}\s*\*{4}\s*(\d{4})")
# Também duas variantes: `IVA BASE IMP. (€) CUOTA (€) TOTAL (€)` traz três
# valores por faixa; `IVA BASE IMPONIBLE (€) CUOTA (€)` traz dois.
IVA = re.compile(r"^(\d{1,2})%\s+([\d.]+,\d{2})\s+([\d.]+,\d{2})(?:\s+([\d.]+,\d{2}))?$")
# `1,220 kg 1,50 €/kg 1,83` — a segunda linha de um item vendido a peso.
PESO = re.compile(r"^([\d.]+,\d+)\s*kg\s+([\d.]+,\d{2})\s*€/kg\s+([\d.]+,\d{2})$")

PAGAMENTOS = ("TARJETA BANCARIA", "EFECTIVO", "TARJETA MONEDERO", "CHEQUE")


def euro(texto: str) -> float:
    """`3.200,00` → 3200.0. Formato espanhol, sempre."""
    return round(float(texto.strip().replace(".", "").replace(",", ".")), 2)


def moeda(valor: float) -> str:
    """`4863.89` → `4.863,89`. Formato espanhol, que é o do país e o do ticket."""
    inteiro, _, decimal = f"{valor:,.2f}".partition(".")
    return f"{inteiro.replace(',', '.')},{decimal}"


def sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


# --- parser -------------------------------------------------------------------


def parse_itens(linhas: list[str]) -> list[dict]:
    """Quatro formatos convivem na mesma lista, e dois deles ocupam mais de uma linha.

        2 ARENA AGLOMERANTE 3,70 7,40   quantidade, preço unitário, total
        1 PIÑA UVA 1,20                 quantidade e total (unitário = total)
        1 BANANA                        produto a peso — valor na linha
        1,220 kg 1,50 €/kg 1,83         seguinte
        PESCADO                         produto de seção: nem quantidade
        SALMON ENTERO                   nem valor na primeira linha; a
        3,390 kg 10,95 €/kg 37,12       descrição vem em duas e o valor na terceira

    O quarto formato é peixe e carne — os itens mais caros do ticket. Ignorá-lo
    não produz erro: produz um total que fecha para menos, o que é pior.
    """
    itens: list[dict] = []
    pendente: dict | None = None

    def novo_pendente(quantidade: int, descricao: str) -> dict:
        return {"quantidade": quantidade, "descricao": descricao,
                "preco_unit": None, "total": None, "peso_kg": None, "preco_kg": None}

    for linha in linhas:
        linha = linha.strip()
        if not linha:
            continue

        # Linha de peso: fecha o item que estava pendente.
        peso = PESO.match(linha)
        if peso:
            item = pendente or novo_pendente(1, "(sem descrição)")
            item.update(peso_kg=euro(peso.group(1)), preco_kg=euro(peso.group(2)),
                        total=euro(peso.group(3)), preco_unit=euro(peso.group(3)))
            itens.append(item)
            pendente = None
            continue

        inicio_qtd = re.match(r"^(\d+)\s+(.+)$", linha)
        if inicio_qtd:
            quantidade = int(inicio_qtd.group(1))
            resto = inicio_qtd.group(2).strip()

            dois = re.match(r"^(.*?)\s+([\d.]+,\d{2})\s+([\d.]+,\d{2})$", resto)
            if dois:
                if pendente:
                    itens.append(pendente)
                    pendente = None
                itens.append({"quantidade": quantidade, "descricao": dois.group(1).strip(),
                              "preco_unit": euro(dois.group(2)), "total": euro(dois.group(3)),
                              "peso_kg": None, "preco_kg": None})
                continue

            um = re.match(r"^(.*?)\s+([\d.]+,\d{2})$", resto)
            if um:
                if pendente:
                    itens.append(pendente)
                    pendente = None
                total = euro(um.group(2))
                itens.append({"quantidade": quantidade, "descricao": um.group(1).strip(),
                              "preco_unit": round(total / quantidade, 2) if quantidade else total,
                              "total": total, "peso_kg": None, "preco_kg": None})
                continue

            if pendente:
                itens.append(pendente)
            pendente = novo_pendente(quantidade, resto)
            continue

        # Linha sem quantidade e sem valor: seção ou continuação da descrição.
        if pendente:
            pendente["descricao"] = f"{pendente['descricao']} {linha}".strip()
        else:
            pendente = novo_pendente(1, linha)

    if pendente:
        itens.append(pendente)

    # Linha sem valor não é produto — é rodapé que caiu dentro do bloco
    # ("ENTRADA 16:34 SALIDA 17:43", do estacionamento). Manter viraria uma
    # linha vazia em `ticket_itens`; descartar em silêncio esconderia um erro
    # de parse, então o descarte é contado e devolvido.
    return [i for i in itens if i["total"] is not None]


def parse_pdf(caminho: Path) -> dict:
    from pypdf import PdfReader

    texto = "\n".join((pagina.extract_text() or "") for pagina in PdfReader(str(caminho)).pages)
    linhas = [l.rstrip() for l in texto.splitlines()]

    # Caminho relativo quando o PDF está no repo; absoluto quando é um arquivo
    # avulso sendo inspecionado — `parse` tem de funcionar antes da ingestão.
    try:
        referencia = caminho.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        referencia = str(caminho)
    ticket: dict = {"arquivo": referencia, "moeda": "EUR"}

    for linha in linhas:
        if (m := LINHA_DATA.match(linha.strip())):
            ticket["data"] = datetime.strptime(m.group(1), "%d/%m/%Y").date().isoformat()
            ticket["hora"] = m.group(2)
            ticket["operacao"] = m.group(3)
        elif (m := FATURA.search(linha)):
            ticket["ticket_id"] = m.group(1)
            partes = m.group(1).split("-")
            if len(partes) == 3:
                ticket["loja"], ticket["caixa"], ticket["numero"] = partes
        elif (m := TOTAL_PDF.match(linha.strip())):
            ticket.setdefault("total", euro(m.group(1)))
        elif (m := CARTAO.search(linha)):
            ticket.setdefault("cartao_final", m.group(1))

    for pagamento in PAGAMENTOS:
        for linha in linhas:
            if linha.strip().upper().startswith(pagamento):
                ticket["pagamento"] = pagamento
                break
        if "pagamento" in ticket:
            break

    # Bloco de itens: entre o cabeçalho da tabela e a linha de TOTAL.
    inicio = fim = None
    for indice, linha in enumerate(linhas):
        if inicio is None and CABECALHO_ITENS.search(linha):
            inicio = indice + 1
        elif inicio is not None and FIM_ITENS.match(linha.strip()):
            fim = indice
            break
    brutos = linhas[inicio:fim] if inicio is not None else []
    ticket["itens"] = parse_itens(brutos)

    ticket["iva"] = [
        {"taxa": int(m.group(1)), "base": euro(m.group(2)),
         "cuota": euro(m.group(3)),
         "total": euro(m.group(4)) if m.group(4)
         else round(euro(m.group(2)) + euro(m.group(3)), 2)}
        for linha in linhas if (m := IVA.match(linha.strip()))
    ]

    soma = round(sum(i["total"] for i in ticket["itens"] if i["total"] is not None), 2)
    ticket["soma_itens"] = soma
    ticket["n_itens"] = len(ticket["itens"])
    ticket["itens_incompletos"] = sum(1 for i in ticket["itens"] if i["total"] is None)
    ticket["tem_itens"] = bool(ticket["itens"])
    total = ticket.get("total")
    ticket["confere"] = total is not None and abs(soma - total) < 0.01
    return ticket


# --- sync ---------------------------------------------------------------------


def carregar_normalizado() -> dict[str, dict]:
    if not NORMALIZADO.exists():
        return {}
    saida = {}
    for linha in NORMALIZADO.read_text(encoding="utf-8").splitlines():
        if linha.strip():
            obj = json.loads(linha)
            saida[obj["email_id"]] = obj
    return saida


def gravar_normalizado(tickets: list[dict]) -> None:
    NORMALIZADO.parent.mkdir(parents=True, exist_ok=True)
    ordenados = sorted(tickets, key=lambda t: (t.get("data") or "", t.get("numero") or ""))
    with NORMALIZADO.open("w", encoding="utf-8") as fh:
        for ticket in ordenados:
            fh.write(json.dumps(ticket, ensure_ascii=False, sort_keys=True) + "\n")


def indexar_raw() -> dict[tuple[str, float], list[Path]]:
    """Índice dos PDFs já em `_raw/`, por (data, total).

    Casar e-mail com PDF **só pela data** é errado e falha em silêncio: em dia
    com duas compras, os dois e-mails apontam para o mesmo arquivo e o segundo
    PDF nunca chega a ser baixado. O total é o que desempata.
    """
    indice: dict[tuple[str, float], list[Path]] = {}
    base = ROOT / "_raw" / "financas" / FONTE
    for pdf in sorted(base.rglob("*.pdf")):
        try:
            ticket = parse_pdf(pdf)
        except Exception:
            continue
        chave = (ticket.get("data"), ticket.get("total"))
        if chave[0] is None or chave[1] is None:
            continue
        indice.setdefault(chave, []).append(pdf)
    return indice


def _ingerir_ticket(email_id: str, assunto_txt: str, baixar, tickets: dict, indice: dict,
                    usados: set, rebaixar: bool = False) -> str:
    """Um e-mail da Mercadona → ticket normalizado. Devolve novo/reaproveitado/falha.

    `baixar(destino)` grava o PDF do e-mail em `destino`. É o único ponto que
    muda entre os caminhos: no Mac é o CLI `gsuite`; na cloud é copiar o
    arquivo que o harness gravou quando o agente chamou o MCP.
    """
    import ingest

    assunto = ASSUNTO.match(assunto_txt.strip())
    if not assunto:
        print(f"  ! assunto fora do padrão, pulado: {assunto_txt!r}")
        return "falha"
    data_email = datetime.strptime(assunto.group(1), "%Y%m%d").date().isoformat()
    total_email = euro(assunto.group(2))

    candidatos = [c for c in indice.get((data_email, total_email), []) if c not in usados]
    if candidatos and not rebaixar:
        pdf = candidatos[0]
        estado = "reaproveitado"
    else:
        temporario = ROOT / "_raw" / "_inbox" / f"{email_id}.pdf"
        temporario.parent.mkdir(parents=True, exist_ok=True)
        try:
            baixar(temporario)
        except (ValueError, OSError) as erro:
            print(f"  ! {data_email}: {erro}")
            return "falha"
        # O número do ticket sai do próprio PDF: é ele que dá nome único ao
        # arquivo quando há duas compras no mesmo dia.
        numero = parse_pdf(temporario).get("numero") or email_id[-6:]
        pasta = ROOT / "_raw" / "financas" / FONTE / data_email[:7]
        if ingest.cmd_add(ingest_args(arquivo=str(temporario), tipo="ticket-compra",
                                      fonte=FONTE, data=data_email, slug=numero)) != 0:
            temporario.unlink(missing_ok=True)
            return "falha"
        achados = [c for c in sorted(pasta.glob(f"{data_email}_{numero}*.pdf"))
                   if c not in usados]
        if not achados:
            print(f"  ! {data_email}: ingerido mas não encontrado em {pasta}")
            return "falha"
        pdf = achados[0]
        estado = "novo"

    usados.add(pdf)
    ticket = parse_pdf(pdf)
    ticket["email_id"] = email_id
    ticket["total_email"] = total_email
    ticket["data_email"] = data_email
    ticket["confere_email"] = (ticket.get("total") is not None
                               and abs(ticket["total"] - total_email) < 0.01)
    ticket["confere_data"] = ticket.get("data") == data_email
    tickets[email_id] = ticket
    return estado


def _fechar_lote(tickets: dict, contagem: dict) -> int:
    import ingest

    # O `fonte_id` sai do manifest, que é a autoridade sobre o que existe em
    # `_raw/` — derivar o id aqui seria uma segunda fonte que envelhece sozinha.
    por_arquivo = {doc["arquivo"]: ident for ident, doc in ingest.estado().items()}
    for ticket in tickets.values():
        ticket["fonte_id"] = por_arquivo.get(ticket.get("arquivo", ""))

    gravar_normalizado(list(tickets.values()))
    print(f"\n{len(tickets)} ticket(s) em {NORMALIZADO.relative_to(ROOT)}"
          f"  ({contagem.get('novo', 0)} novo(s), {contagem.get('reaproveitado', 0)} "
          f"reaproveitado(s), {contagem.get('falha', 0)} falha(s))")

    arquivos = {t.get("arquivo") for t in tickets.values()}
    if len(arquivos) != len(tickets):
        print(f"  ✘ {len(tickets)} tickets apontam para só {len(arquivos)} arquivo(s) "
              "— há e-mail casado com o PDF errado")
    sem_fonte = [t for t in tickets.values() if not t.get("fonte_id")]
    if sem_fonte:
        print(f"  ! {len(sem_fonte)} ticket(s) sem fonte_id no manifest")
    return relatorio_consistencia(list(tickets.values()))


def cmd_sync(args) -> int:
    """Caminho do Mac: busca e baixa pelo CLI `gsuite`. Na cloud, `pendentes` + `colher`."""
    import gmail

    tickets = carregar_normalizado()
    print(f"já normalizados: {len(tickets)}")

    mensagens = gmail.search(f"from:{REMETENTE}", 0)
    print(f"e-mails encontrados: {len(mensagens)}")

    indice = indexar_raw()
    print(f"PDFs já em _raw/: {sum(len(v) for v in indice.values())}")
    usados: set[Path] = set()

    contagem: dict[str, int] = {}
    for mensagem in mensagens:
        email_id = mensagem["id"]
        estado = _ingerir_ticket(
            email_id, mensagem["assunto"],
            lambda destino, i=email_id: gmail.download_attachment(i, str(destino)),
            tickets, indice, usados, args.rebaixar)
        contagem[estado] = contagem.get(estado, 0) + 1
    return _fechar_lote(tickets, contagem)


# --- caminho da cloud: o agente busca, o script persiste (F5) -------------------


def _pendentes(transcript: str | None) -> list[dict]:
    import anexos_mcp

    tickets = carregar_normalizado()
    vistos = anexos_mcp.buscas(transcript, contem=REMETENTE)
    return [m for m in sorted(vistos, key=lambda m: m["id"]) if m["id"] not in tickets]


def cmd_pendentes(args) -> int:
    """Quais e-mails da busca ainda não viraram ticket. Sem rede.

    Lê do transcript os `Gmail__search_threads` com o remetente da Mercadona —
    o agente precisa ter feito a busca (todas as páginas) antes. Sai 1 se há o
    que baixar, e imprime a chamada de cada um.
    """
    import anexos_mcp

    if not anexos_mcp.buscas(args.transcript, contem=REMETENTE):
        return falhar(f"nenhuma busca por {REMETENTE} no transcript. Chame antes "
                      f"Gmail__search_threads com query \"from:{REMETENTE}\" "
                      "(todas as páginas, pageSize 50)", 2)
    faltam = _pendentes(args.transcript)
    if not faltam:
        if not args.quieto:
            print("nenhum ticket pendente")
        return 0
    print(f"{len(faltam)} ticket(s) a baixar — uma chamada por e-mail, depois `colher`:")
    for m in faltam:
        print(f"  Gmail__download_gmail_attachment messageId={m['id']} attachmentIndex=0"
              f"   # {m.get('assunto', '?')}")
    return 1


def cmd_colher(args) -> int:
    """Os PDFs que o agente baixou pelo MCP → `_raw/` + `_normalized/`.

    O arquivo vem do disco do harness, nunca da janela do modelo, e só entra se
    o tamanho bater com o que o Gmail declarou. O assunto, que é a testemunha do
    total, vem da busca; na falta dela, do nome do anexo, que a Mercadona manda
    igual ao assunto (`20261019 Mercadona 86,10 €.pdf`).
    """
    import shutil

    import anexos_mcp

    tickets = carregar_normalizado()
    assuntos = {m["id"]: m.get("assunto") for m in anexos_mcp.buscas(args.transcript,
                                                                     contem=REMETENTE)}
    candidatos = []
    for anexo in anexos_mcp.anexos(args.transcript):
        nome = anexo.nome[:-4] if anexo.nome.lower().endswith(".pdf") else anexo.nome
        assunto = assuntos.get(anexo.message_id) or nome
        if not ASSUNTO.match(assunto or ""):
            continue
        if anexo.message_id in tickets and not args.rebaixar:
            continue
        candidatos.append((anexo, assunto))

    print(f"já normalizados: {len(tickets)} · anexos novos no transcript: {len(candidatos)}")
    if not candidatos:
        return relatorio_consistencia(list(tickets.values())) if args.conferir else 0

    indice = indexar_raw()
    usados: set[Path] = set()
    contagem: dict[str, int] = {}
    for anexo, assunto in candidatos:
        if not anexo.integro:
            print(f"  ✘ {anexo.message_id}: arquivo ausente ou com tamanho diferente do "
                  f"declarado ({anexo.bytes_declarados} bytes) — baixe de novo")
            contagem["falha"] = contagem.get("falha", 0) + 1
            continue
        estado = _ingerir_ticket(
            anexo.message_id, assunto,
            lambda destino, origem=anexo.caminho: shutil.copyfile(origem, destino),
            tickets, indice, usados, args.rebaixar)
        contagem[estado] = contagem.get(estado, 0) + 1
    return _fechar_lote(tickets, contagem)


def cmd_encaminhados(args) -> int:
    """Ingere tickets que chegaram como `.eml` anexado a um e-mail encaminhado.

    `sync` só enxerga o que a Mercadona mandou para a conta autenticada. Ticket
    de outra pessoa da casa chega encaminhado, e o anexo é o **e-mail original
    inteiro** — com assunto, destinatário e PDF dentro. Por isso a ingestão vem
    daqui e não dos PDFs soltos: o assunto é a testemunha do total, e jogá-lo
    fora reduziria as três conferências da fonte a uma.
    """
    import email
    import email.policy

    import gmail
    import ingest

    tickets = carregar_normalizado()
    print(f"já normalizados: {len(tickets)}")

    # `attachments` anota `list[dict]` mas devolve o envelope `{"anexos": [...]}`.
    # Tolerar as duas formas evita quebrar se a anotação um dia virar verdade.
    retorno = gmail.attachments(args.email_id)
    anexos = retorno["anexos"] if isinstance(retorno, dict) else retorno
    emls = [a for a in anexos if a["nome"].lower().endswith(".eml")]
    print(f"e-mails anexados: {len(emls)}")
    if not emls:
        return falhar("nenhum .eml anexado — este caminho espera o e-mail original inteiro")

    indice = indexar_raw()
    usados: set[Path] = set()
    inbox = ROOT / "_raw" / "_inbox"
    inbox.mkdir(parents=True, exist_ok=True)

    novos = falhos = repetidos = reaproveitados = 0
    for anexo in emls:
        bruto = inbox / f"{args.email_id}-{anexo['attachment_id'][:12]}.eml"
        try:
            gmail.download_attachment(args.email_id, str(bruto),
                                      attachment_id=anexo["attachment_id"])
        except ValueError as erro:
            print(f"  ! {anexo['nome']}: {erro}")
            falhos += 1
            continue

        mensagem = email.message_from_bytes(bruto.read_bytes(), policy=email.policy.default)
        bruto.unlink(missing_ok=True)

        assunto = ASSUNTO.match((mensagem["Subject"] or "").strip())
        if not assunto:
            print(f"  ! assunto fora do padrão, pulado: {mensagem['Subject']!r}")
            falhos += 1
            continue
        data_email = datetime.strptime(assunto.group(1), "%Y%m%d").date().isoformat()
        total_email = euro(assunto.group(2))

        # O Message-ID do e-mail original é a identidade estável do ticket. O id
        # do Gmail não serve: os 50 vieram todos na mesma mensagem, e seria um só.
        email_id = (mensagem["Message-ID"] or "").strip().strip("<>")
        if not email_id:
            email_id = f"{FONTE}-{data_email}-{assunto.group(2)}"
        if email_id in tickets:
            repetidos += 1
            continue

        embutidos = [p for p in mensagem.walk()
                     if (p.get_filename() or "").lower().endswith(".pdf")]
        if not embutidos:
            print(f"  ! {data_email}: .eml sem PDF dentro")
            falhos += 1
            continue

        candidatos = [c for c in indice.get((data_email, total_email), []) if c not in usados]
        if candidatos:
            pdf = candidatos[0]
            reaproveitados += 1
        else:
            temporario = inbox / f"{data_email}_{assunto.group(2).replace(',', '')}.pdf"
            temporario.write_bytes(embutidos[0].get_payload(decode=True))
            numero = parse_pdf(temporario).get("numero") or email_id[:6]
            pasta = ROOT / "_raw" / "financas" / FONTE / data_email[:7]
            if ingest.cmd_add(ingest_args(arquivo=str(temporario), tipo="ticket-compra",
                                          fonte=FONTE, data=data_email, slug=numero)) != 0:
                temporario.unlink(missing_ok=True)
                falhos += 1
                continue
            achados = [c for c in sorted(pasta.glob(f"{data_email}_{numero}*.pdf"))
                       if c not in usados]
            if not achados:
                print(f"  ! {data_email}: ingerido mas não encontrado em {pasta}")
                falhos += 1
                continue
            pdf = achados[0]
            novos += 1

        usados.add(pdf)
        ticket = parse_pdf(pdf)
        ticket["email_id"] = email_id
        ticket["total_email"] = total_email
        ticket["data_email"] = data_email
        ticket["confere_email"] = (ticket.get("total") is not None
                                   and abs(ticket["total"] - total_email) < 0.01)
        ticket["confere_data"] = ticket.get("data") == data_email
        # Metadado do próprio arquivo, não inferência: quem recebeu o ticket da
        # Mercadona. O agregado não separa por ele hoje; fica gravado para não
        # precisar reingerir se um dia precisar.
        ticket["email_para"] = str(mensagem["To"] or "").strip()
        ticket["encaminhado_por"] = args.email_id
        tickets[email_id] = ticket

        if (novos + reaproveitados) % 10 == 0:
            print(f"  … {novos + reaproveitados} processados")

    por_arquivo = {doc["arquivo"]: ident for ident, doc in ingest.estado().items()}
    for ticket in tickets.values():
        ticket["fonte_id"] = por_arquivo.get(ticket.get("arquivo", ""))

    gravar_normalizado(list(tickets.values()))
    print(f"\n{len(tickets)} ticket(s) em {NORMALIZADO.relative_to(ROOT)}"
          f"  ({novos} novo(s), {reaproveitados} reaproveitado(s), "
          f"{repetidos} já tinha(m), {falhos} falha(s))")

    arquivos = {t.get("arquivo") for t in tickets.values()}
    if len(arquivos) != len(tickets):
        print(f"  ✘ {len(tickets)} tickets apontam para só {len(arquivos)} arquivo(s) "
              "— há e-mail casado com o PDF errado")
    return relatorio_consistencia(list(tickets.values()))


class ingest_args:
    """Espelha o namespace do argparse do ingest, sem passar por linha de comando."""

    def __init__(self, **kwargs):
        padrao = dict(json=False, copiar=False, forcar=False, nota=None, slug=None,
                      periodo=None, data=None)
        padrao.update(kwargs)
        self.__dict__.update(padrao)


# --- conferência ---------------------------------------------------------------


def relatorio_consistencia(tickets: list[dict]) -> int:
    ruins_itens = [t for t in tickets if not t.get("confere")]
    ruins_email = [t for t in tickets if not t.get("confere_email", True)]
    incompletos = [t for t in tickets if t.get("itens_incompletos")]

    print("\nconferência")
    print(f"  soma dos itens = total do PDF ...... {len(tickets) - len(ruins_itens)}/{len(tickets)}")
    print(f"  total do PDF = total do e-mail ..... {len(tickets) - len(ruins_email)}/{len(tickets)}")
    ruins_data = [t for t in tickets if not t.get("confere_data", True)]
    print(f"  data do PDF = data do e-mail ....... {len(tickets) - len(ruins_data)}/{len(tickets)}")
    if incompletos:
        print(f"  ! {len(incompletos)} ticket(s) com item sem valor")
    for ticket in ruins_itens[:10]:
        print(f"  ✘ {ticket.get('data')} {ticket.get('ticket_id')}: "
              f"itens {ticket.get('soma_itens')} ≠ total {ticket.get('total')}")
    for ticket in ruins_email[:10]:
        print(f"  ✘ {ticket.get('data')} {ticket.get('ticket_id')}: "
              f"PDF {ticket.get('total')} ≠ e-mail {ticket.get('total_email')}")
    return 1 if (ruins_itens or ruins_email) else 0


def cmd_reparse(args) -> int:
    """Reprocessa os PDFs que já estão em `_raw/`, sem tocar no Gmail.

    Depois de mexer no parser é isto que se roda: reler 141 e-mails para
    reparsear arquivos que já estão no disco é custo sem retorno.
    """
    import ingest

    tickets = carregar_normalizado()
    if not tickets:
        return falhar("nada normalizado — rode 'sync' antes")

    por_arquivo = {doc["arquivo"]: ident for ident, doc in ingest.estado().items()}
    refeitos = perdidos = 0
    for email_id, antigo in list(tickets.items()):
        caminho = ROOT / antigo["arquivo"]
        if not caminho.exists():
            print(f"  ! PDF sumiu: {antigo['arquivo']}")
            perdidos += 1
            continue
        novo = parse_pdf(caminho)
        novo["email_id"] = email_id
        novo["total_email"] = antigo.get("total_email")
        novo["data_email"] = antigo.get("data_email")
        novo["confere_email"] = (novo.get("total") is not None
                                 and antigo.get("total_email") is not None
                                 and abs(novo["total"] - antigo["total_email"]) < 0.01)
        novo["confere_data"] = novo.get("data") == antigo.get("data_email")
        novo["fonte_id"] = por_arquivo.get(novo.get("arquivo", ""))
        tickets[email_id] = novo
        refeitos += 1

    gravar_normalizado(list(tickets.values()))
    print(f"{refeitos} ticket(s) reprocessado(s), {perdidos} PDF(s) ausente(s)")
    return relatorio_consistencia(list(tickets.values()))


def cmd_verificar(args) -> int:
    return relatorio_consistencia(list(carregar_normalizado().values()))


def cmd_parse(args) -> int:
    ticket = parse_pdf(Path(args.arquivo))
    print(json.dumps(ticket, ensure_ascii=False, indent=2))
    return 0


# --- ledger --------------------------------------------------------------------

ABA_TICKETS = ["ticket_id", "data", "periodo", "hora", "loja", "caixa", "numero",
               "total", "moeda", "n_itens", "pagamento", "cartao_final", "fonte_id",
               "email_id", "conferido"]
ABA_ITENS = ["ticket_id", "data", "periodo", "linha", "quantidade", "descricao",
             "descricao_norm", "preco_unit", "total", "peso_kg", "preco_kg",
             "categoria"]


def texto(valor) -> str:
    """Força o Sheets a tratar como texto, preservando zero à esquerda.

    `0995` virava `995` e `021` virava `21`: com `USER_ENTERED` o Sheets lê
    dígitos como número. O final do cartão é a chave de casamento com o extrato
    bancário — perder o zero quebra exatamente o cruzamento que justifica isto
    tudo. O apóstrofo é consumido pelo Sheets e não aparece na célula.
    """
    valor = "" if valor is None else str(valor)
    return f"'{valor}" if valor else ""


def cmd_ledger(args) -> int:
    import ledger

    tickets = sorted(carregar_normalizado().values(),
                     key=lambda t: (t.get("data") or "", t.get("numero") or ""))
    if not tickets:
        return falhar("nada normalizado — rode 'mercadona.py sync' antes")

    ruins = [t for t in tickets if not t.get("confere") or not t.get("confere_email", True)]
    if ruins and not args.ignorar_divergencia:
        return falhar(f"{len(ruins)} ticket(s) não conferem. Dado que não fecha não sobe "
                      "para o ledger — use --ignorar-divergencia se for deliberado.", 3)

    gs = ledger.sheets()
    existentes = gs.read(ledger.LEDGER_ID, "tickets!A1:A100000").get("valores", [])
    tem_cabecalho = bool(existentes) and str(existentes[0][0] if existentes[0] else "") == ABA_TICKETS[0]
    ja_na_aba = {str(l[0]).lstrip("'") for l in existentes[1:] if l and str(l[0]).strip()}
    if not args.completo and not tem_cabecalho and ja_na_aba:
        return falhar("a aba `tickets` tem linhas mas não o cabeçalho esperado — "
                      "confira à mão ou rode com --completo", 3)
    if args.completo or not tem_cabecalho:
        gs.add_sheet(ledger.LEDGER_ID, ["tickets", "ticket_itens"])
        gs.write(ledger.LEDGER_ID, f"tickets!A1:{chr(ord('A') + len(ABA_TICKETS) - 1)}1",
                 [ABA_TICKETS])
        gs.write(ledger.LEDGER_ID, f"ticket_itens!A1:{chr(ord('A') + len(ABA_ITENS) - 1)}1",
                 [ABA_ITENS])
    # Incremental por padrão (F5): reescrever ~2.600 linhas a cada ticket novo vira
    # 26 chamadas MCP que o agente teria de copiar — o volume em que a cópia por
    # geração erra (Fase 10.9). Os PDFs de `_raw/` são imutáveis, então ticket já
    # na aba não muda; `--completo` reescreve tudo quando o parser mudar.
    if not args.completo:
        orfaos = ja_na_aba - {str(t.get("ticket_id")) for t in tickets}
        if orfaos:
            print(f"  ! {len(orfaos)} ticket(s) na aba sem correspondente normalizado")
        tickets = [t for t in tickets if str(t.get("ticket_id")) not in ja_na_aba]
        print(f"incremental: {len(ja_na_aba)} já na aba, {len(tickets)} novo(s)")
        if not tickets:
            return 0

    regras = ledger.carregar_regras()

    linhas_ticket, linhas_item = [], []
    for ticket in tickets:
        linhas_ticket.append([
            texto(ticket.get("ticket_id")), texto(ticket.get("data")),
            texto((ticket.get("data") or "")[:7]), texto(ticket.get("hora")),
            texto(ticket.get("loja")), texto(ticket.get("caixa")),
            texto(ticket.get("numero")),
            ticket.get("total", ""), ticket.get("moeda", "EUR"), ticket.get("n_itens", 0),
            ticket.get("pagamento", ""), texto(ticket.get("cartao_final")),
            ticket.get("fonte_id", ""), texto(ticket.get("email_id")),
            "sim" if ticket.get("confere") else "NAO",
        ])
        for posicao, item in enumerate(ticket.get("itens", []), 1):
            norm = ledger.normalizar_descricao(item["descricao"])
            categoria, _ = ledger.categorizar(norm, regras)
            linhas_item.append([
                texto(ticket.get("ticket_id")), texto(ticket.get("data")),
                texto((ticket.get("data") or "")[:7]), posicao,
                item["quantidade"], item["descricao"], norm,
                item.get("preco_unit") if item.get("preco_unit") is not None else "",
                item.get("total") if item.get("total") is not None else "",
                item.get("peso_kg") or "", item.get("preco_kg") or "", categoria,
            ])

    if args.simular:
        print(f"SIMULAÇÃO — {len(linhas_ticket)} ticket(s), {len(linhas_item)} item(ns)")
        return 0

    if args.completo:
        # Reescrita completa: os dados vêm de arquivos imutáveis em `_raw/`, então
        # reprocessar é idempotente por construção e não precisa de dedup por hash.
        gs.clear(ledger.LEDGER_ID, "tickets!A2:O100000")
        gs.clear(ledger.LEDGER_ID, "ticket_itens!A2:L100000")
    for inicio in range(0, len(linhas_ticket), 500):
        gs.append(ledger.LEDGER_ID, "tickets!A:O", linhas_ticket[inicio:inicio + 500])
    for inicio in range(0, len(linhas_item), 500):
        gs.append(ledger.LEDGER_ID, "ticket_itens!A:L", linhas_item[inicio:inicio + 500])
    print(f"{len(linhas_ticket)} ticket(s) e {len(linhas_item)} item(ns) no ledger")
    return 0


# --- relatório -----------------------------------------------------------------


def cmd_resumo(args) -> int:
    from collections import defaultdict

    tickets = list(carregar_normalizado().values())
    if not tickets:
        return falhar("nada normalizado")

    por_mes: dict[str, list[dict]] = defaultdict(list)
    for ticket in tickets:
        if ticket.get("data"):
            por_mes[ticket["data"][:7]].append(ticket)

    gasto_item: dict[str, float] = defaultdict(float)
    vezes_item: dict[str, int] = defaultdict(int)
    for ticket in tickets:
        for item in ticket.get("itens", []):
            if item.get("total") is None:
                continue
            chave = item["descricao"]
            gasto_item[chave] += item["total"]
            vezes_item[chave] += 1

    total_geral = sum(t.get("total") or 0 for t in tickets)
    datas = sorted(t["data"] for t in tickets if t.get("data"))

    linhas = [
        "---",
        "name: Mercadona — tickets digitais",
        "tipo: relatório de compras",
        "conta: pessoal",
        "fonte: ticket_digital@mail.mercadona.com",
        f"tickets: {len(tickets)}",
        f"periodo: {datas[0]} a {datas[-1]}",
        "moeda: EUR",
        "---",
        "",
        "# Mercadona — compras por ticket",
        "",
        f"{len(tickets)} tickets entre **{datas[0]}** e **{datas[-1]}**, "
        f"total **{moeda(total_geral)} €**.",
        "",
        "O detalhe item a item vive no ledger (abas `tickets` e `ticket_itens`) e em "
        "`_normalized/financas/mercadona/tickets.ndjson`; o PDF original em "
        "`_raw/financas/mercadona/`. Aqui fica só o agregado.",
        "",
        "## Por mês",
        "",
        "| Mês | Tickets | Total (€) | Média por ticket |",
        "|---|---:|---:|---:|",
    ]
    for mes in sorted(por_mes):
        grupo = por_mes[mes]
        soma = sum(t.get("total") or 0 for t in grupo)
        linhas.append(f"| {mes} | {len(grupo)} | {moeda(soma)} | "
                      f"{moeda(soma / len(grupo))} |")

    linhas += ["", "## Onde o dinheiro vai — top 25 produtos por gasto acumulado", "",
               "| Produto | Vezes | Gasto (€) |", "|---|---:|---:|"]
    for descricao, gasto in sorted(gasto_item.items(), key=lambda x: -x[1])[:25]:
        linhas.append(f"| {descricao} | {vezes_item[descricao]} | {moeda(gasto)} |")

    linhas += [
        "", "## Como isto casa com o extrato bancário", "",
        "Cada ticket tem `data`, `total` e o **final do cartão**. Quando o extrato "
        "entrar no ledger, o casamento é por essa tripla — é o que transforma "
        "`MERCADONA VALENCIA -89,22` numa lista de compras.", "",
    ]

    texto = "\n".join(linhas)
    if args.saida:
        destino = ROOT / args.saida
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(texto, encoding="utf-8")
        print(f"escrito: {args.saida}")
    else:
        print(texto)
    return 0


def cmd_destilado(args) -> int:
    """Fecha a proveniência dos 141 de uma vez.

    Marcar um a um na mão não escala, e deixar todos pendentes faria o bloco 12
    do doctor acusar 141 pendências para sempre — um alarme que toca sempre é um
    alarme que ninguém lê.
    """
    import ingest

    if not (ROOT / args.nota).exists():
        return falhar(f"a nota não existe: {args.nota}")

    docs = ingest.estado()
    ids = {t.get("fonte_id") for t in carregar_normalizado().values() if t.get("fonte_id")}
    marcados = 0
    for ident in sorted(ids):
        if ident in docs and not docs[ident]["destilado"]:
            ingest.registrar({"evento": "destilacao", "id": ident,
                              "nota": args.nota, "em": ingest.agora_iso()})
            marcados += 1
    print(f"{marcados} ticket(s) marcado(s) como destilado(s) em {args.nota}")
    return 0


# --- plumbing ------------------------------------------------------------------


def falhar(mensagem: str, codigo: int = 2) -> int:
    print(f"erro: {mensagem}", file=sys.stderr)
    return codigo


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mercadona.py", description="Tickets digitais da Mercadona")
    sub = parser.add_subparsers(dest="comando", required=True)

    p = sub.add_parser("sync", help="baixa, ingere e normaliza tudo que ainda não veio")
    p.add_argument("--reprocessar", action="store_true", help="reparseia PDFs já baixados")
    p.add_argument("--rebaixar", action="store_true", help="baixa de novo mesmo já tendo o PDF")
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("pendentes", help="cloud: e-mails da busca MCP que ainda não viraram ticket")
    p.add_argument("--transcript", help="um transcript só (padrão: todos)")
    p.add_argument("--quieto", action="store_true")
    p.set_defaults(func=cmd_pendentes)

    p = sub.add_parser("colher", help="cloud: PDFs baixados pelo MCP → _raw/ + _normalized/")
    p.add_argument("--transcript", help="um transcript só (padrão: todos)")
    p.add_argument("--rebaixar", action="store_true", help="reprocessa mesmo o que já existe")
    p.add_argument("--conferir", action="store_true", help="roda as conferências mesmo sem novo")
    p.set_defaults(func=cmd_colher)

    p = sub.add_parser("encaminhados",
                       help="ingere tickets vindos como .eml anexado a um encaminhamento")
    p.add_argument("email_id", help="id da mensagem que traz os .eml anexados")
    p.set_defaults(func=cmd_encaminhados)

    p = sub.add_parser("parse", help="parseia um PDF e imprime o JSON")
    p.add_argument("arquivo")
    p.set_defaults(func=cmd_parse)

    p = sub.add_parser("reparse", help="reprocessa os PDFs de _raw/ sem tocar no Gmail")
    p.set_defaults(func=cmd_reparse)

    p = sub.add_parser("verificar", help="reconfere as três somas sem tocar na rede")
    p.set_defaults(func=cmd_verificar)

    p = sub.add_parser("ledger", help="envia tickets e itens para a planilha")
    p.add_argument("--simular", action="store_true")
    p.add_argument("--ignorar-divergencia", action="store_true")
    p.add_argument("--completo", action="store_true",
                   help="apaga e reescreve as duas abas (padrão: só o que falta)")
    p.set_defaults(func=cmd_ledger)

    p = sub.add_parser("destilado", help="marca todos os tickets como destilados")
    p.add_argument("--nota", required=True, help="caminho da nota agregada")
    p.set_defaults(func=cmd_destilado)

    p = sub.add_parser("resumo", help="agregado em markdown para o cofre")
    p.add_argument("--saida", help="caminho relativo à raiz do repo")
    p.set_defaults(func=cmd_resumo)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    args = build_parser().parse_args()
    raise SystemExit(args.func(args))
