#!/usr/bin/env python3
"""Ledger financeiro — a planilha da conta Google pessoal como fonte estruturada.

Por que não markdown: dado transacional em markdown não soma, não filtra e não
pivota. Relatório gerado relendo prosa erra sem avisar, e erro de dinheiro que
não avisa é o pior tipo.

Divisão de trabalho, que é o ponto do desenho todo:

- `_raw/financas/` guarda o PDF/CSV original — a **prova**;
- a planilha guarda a transação — o **dado consultável**;
- `memory/pessoal/financas/` guarda o agregado — a **memória**.

Nenhuma transação individual chega em `memory/`. A regra "nenhum segredo dentro
de memory/" continua valendo palavra por palavra.

Três invariantes:

1. **Dedup por hash, sempre.** `sha256(conta|data|valor|descricao_norm|ordinal)`
   truncado em 16, na coluna A. Sem isto, o banco reenviando o extrato duplica o
   mês em silêncio. O `ordinal` está aí para que duas compras reais idênticas no
   mesmo dia não sejam confundidas com um reenvio.
2. **Descrição normalizada antes do hash.** Export do mesmo mês em dias
   diferentes troca número de autorização e espaçamento; sem normalizar, o mesmo
   lançamento gera dois hashes e o dedup vira decoração.
3. **Soma de controle antes do relatório.** Enquanto `delta ≠ 0` na aba
   `saldos`, `report` se recusa a gerar. Parse errado que passa vira número
   errado no cofre para sempre.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
sys.path.insert(0, str(Path(__file__).resolve().parent / "gsuite"))

# O ID não é segredo — é identificador de documento, e versioná-lo é o que faz
# o sistema se reencontrar depois de um `git clone`. Mesmo critério de
# `memory/pessoal/financas/planilha-cuentas.md`.
LEDGER_ID = os.environ.get(
    "SECOND_BRAIN_LEDGER_ID", "1d7mYLIGlS96ufbN3ADCDanI2IomrhRf7BEh8M_ltNoE")

ABAS = {
    "transacoes": ["hash", "data", "periodo", "conta", "descricao", "descricao_norm",
                   "valor", "moeda", "categoria", "subcategoria", "metodo",
                   "fonte_id", "ingerido_em"],
    "contas": ["slug", "tipo", "banco", "moeda", "ultimos4", "ativa", "observacao"],
    "categorias": ["padrao_regex", "categoria", "subcategoria", "prioridade", "observacao"],
    "saldos": ["conta", "periodo", "saldo_declarado", "saldo_calculado", "delta", "fonte_id"],
    "recorrentes": ["nome", "conta", "valor", "moeda", "periodicidade",
                    "proxima_renovacao", "categoria", "ativa", "fonte_id", "observacao"],
    # Meta de gasto por categoria, em euro consolidado — é dele, como `categorias`
    # e `contas`. A linha `__poupanca_alvo__` não é categoria: é quanto ele quer
    # guardar por mês. Consumida pela aba Orçamento de `relatorio_financeiro.py`.
    "orcamento": ["categoria", "meta_eur", "observacao"],
    "_meta": ["chave", "valor"],
}

FORMULA_SALDO = "=SUMIFS(transacoes!$G:$G, transacoes!$D:$D, $A{l}, transacoes!$C:$C, $B{l})"
# Sem filtro de período: confere o saldo final da conta contra TUDO que foi
# importado. É a conferência que vale quando o export cobre desde a abertura —
# e é mais forte que a mensal, porque um lançamento perdido em qualquer mês
# aparece aqui. O período fica como `ACUM`, que é rótulo, não filtro.
FORMULA_SALDO_ACUM = "=SUMIFS(transacoes!$G:$G, transacoes!$D:$D, $A{l})"
PERIODO_ACUM = "ACUM"

# As categorias que o `report` desconta do total — o dinheiro que muda de lugar sem
# entrar nem sair da vida dele. Não são rótulos quaisquer: é o contrato entre a aba
# `categorias`, que é do Aurelio, e o relatório. Renomear uma delas na planilha sem
# mexer aqui faz o valor voltar a inflar o total, **em silêncio**.
#
# `salario` fica de fora de propósito: é receita de verdade e pertence ao total.
CATEGORIAS_NAO_GASTO = ("transferencia", "investimento")

FORMULA_DELTA = "=ROUND(C{l}-D{l}, 2)"


# --- normalização e hash ------------------------------------------------------


def sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


def normalizar_descricao(texto: str) -> str:
    """O que sobrevive a dois exports do mesmo mês.

    Número de autorização, sequencial de terminal e espaçamento variam entre
    exports; a descrição do estabelecimento não. Tudo com 4+ dígitos seguidos
    vira `#` — inclusive PAN parcial, o que de quebra mantém o dado de cartão
    fora da coluna que vai para a planilha.
    """
    texto = sem_acento(texto).upper()
    texto = re.sub(r"\d{4,}", "#", texto)
    texto = re.sub(r"[^A-Z0-9#]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def hash_como_texto(chave: str) -> str:
    """Força o Sheets a guardar o hash como texto.

    Um hexdigest é hexadecimal, mas cerca de 1 em 3.500 sai composto **só de
    dígitos decimais** — e aí o Sheets, com `USER_ENTERED`, o lê como número e
    come os zeros à esquerda: `0085103674676451` volta `85103674676451`. Na
    importação seguinte o hash recalculado não casa com o lido, o dedup não
    reconhece a linha e **o lançamento entra de novo**.

    Aconteceu de verdade, com 4.208 linhas no ledger e exatamente uma colisão —
    que é o número que a probabilidade prevê. Em escala pequena isso passa anos
    sem aparecer, e quando aparece parece defeito do parser, não do Sheets.

    O apóstrofo é consumido pelo Sheets e não aparece na célula nem na leitura.
    """
    return f"'{chave}"


def hash_transacao(conta: str, data: str, valor: float, descricao_norm: str,
                   ordinal: int = 1) -> str:
    """Chave de deduplicação.

    O `ordinal` conta ocorrências idênticas **dentro do mesmo documento**, e
    existe porque duas compras reais de mesmo valor, na mesma loja, no mesmo
    dia são indistinguíveis depois da normalização — sem ele, o dedup apagaria
    uma transação legítima. Reimportar o mesmo extrato reconstrói os mesmos
    ordinais na mesma ordem, então a proteção contra reenvio continua de pé.
    """
    crua = f"{conta}|{data}|{valor:.2f}|{descricao_norm}|{ordinal}"
    return hashlib.sha256(crua.encode()).hexdigest()[:16]


def parse_valor(texto: str, decimal: str) -> float:
    """Converte valor monetário. `--decimal ,` cobre o formato europeu."""
    limpo = re.sub(r"[^\d,.\-+]", "", str(texto).strip())
    if decimal == ",":
        limpo = limpo.replace(".", "").replace(",", ".")
    else:
        limpo = limpo.replace(",", "")
    if not limpo or limpo in {"-", "+"}:
        raise ValueError(f"valor não numérico: {texto!r}")
    return round(float(limpo), 2)


# --- planilha -----------------------------------------------------------------


def backend() -> str:
    """`mcp` (padrão desde a F4 do plano cloud) ou `gsuite` (o OAuth próprio, legado).

    No `mcp` nada aqui toca a rede: a leitura vem do snapshot do export xlsx e a
    gravação vai para a fila que o agente executa — ver `planilha_mcp.py`.
    """
    return os.environ.get("SECOND_BRAIN_LEDGER_BACKEND", "mcp")


def sheets():
    if backend() == "gsuite":
        import gsheets

        return gsheets
    import planilha_mcp

    return planilha_mcp


def ler(intervalo: str) -> list[list]:
    return sheets().read(LEDGER_ID, intervalo).get("valores", [])


def linhas_de(aba: str) -> list[dict]:
    """Lê uma aba como lista de dicionários, pelo cabeçalho declarado."""
    valores = ler(f"{aba}!A:{chr(ord('A') + len(ABAS[aba]) - 1)}")
    if len(valores) < 2:
        return []
    campos = ABAS[aba]
    saida = []
    for linha in valores[1:]:
        if not any(str(c).strip() for c in linha):
            continue
        saida.append({campo: (linha[i] if i < len(linha) else "")
                      for i, campo in enumerate(campos)})
    return saida


# --- setup --------------------------------------------------------------------


def cmd_setup(args) -> int:
    gs = sheets()
    resultado = gs.add_sheet(LEDGER_ID, list(ABAS))
    for aba, campos in ABAS.items():
        atual = ler(f"{aba}!A1:{chr(ord('A') + len(campos) - 1)}1")
        if atual and atual[0] == campos:
            continue
        ultima = chr(ord("A") + len(campos) - 1)
        gs.write(LEDGER_ID, f"{aba}!A1:{ultima}1", [campos])
        print(f"  cabeçalho reescrito: {aba}")
    print(f"ledger {LEDGER_ID}")
    print(f"  abas criadas: {resultado['criadas'] or '—'}")
    print(f"  abas já existentes: {len(resultado['ja_existiam'])}")
    return 0


# --- categorização ------------------------------------------------------------


def carregar_regras() -> list[tuple[int, re.Pattern, str, str]]:
    regras = []
    for linha in linhas_de("categorias"):
        padrao = str(linha["padrao_regex"]).strip()
        if not padrao:
            continue
        try:
            compilado = re.compile(padrao, re.IGNORECASE)
        except re.error as erro:
            print(f"aviso: regex inválida em categorias ({padrao!r}): {erro}", file=sys.stderr)
            continue
        try:
            prioridade = int(linha["prioridade"] or 100)
        except (TypeError, ValueError):
            prioridade = 100
        regras.append((prioridade, compilado, linha["categoria"], linha["subcategoria"]))
    return sorted(regras, key=lambda r: r[0])


def categorizar(descricao_norm: str, regras) -> tuple[str, str]:
    for _, padrao, categoria, subcategoria in regras:
        if padrao.search(descricao_norm):
            return categoria, subcategoria
    return "", ""


# --- import -------------------------------------------------------------------


def parse_mapa(texto: str) -> dict[str, str]:
    mapa = {}
    for par in texto.split(","):
        if "=" not in par:
            raise SystemExit(f"--mapa espera campo=coluna, recebeu {par!r}")
        campo, coluna = par.split("=", 1)
        # `a|b` = primeira coluna não-vazia. A N26 deixa `Partner Name` em
        # branco em transferência sem contraparte nomeada e põe o conteúdo em
        # `Payment Reference`; sem fallback, 51 lançamentos entram sem descrição
        # — e descrição vazia normaliza para vazio, que colide no hash.
        mapa[campo.strip()] = [c.strip() for c in coluna.split("|")]
    faltando = {"data", "descricao", "valor"} - set(mapa)
    if faltando:
        raise SystemExit(f"--mapa sem os campos obrigatórios: {', '.join(sorted(faltando))}")
    return mapa


def parse_filtro(itens: list[str] | None) -> list[tuple[str, str]]:
    """`--filtro COLUNA=VALOR`, repetível, AND entre si.

    Existe porque o export da conta principal da N26 traz os Spaces dentro
    dele: `Account Name` vale `Cuenta principal` em 1050 linhas e `Brasil` em
    51. Sem corte por coluna, ou se perde o Space ou se importa o mesmo euro
    duas vezes — e o dedup por hash não protege, porque o slug da conta entra
    na chave e dois slugs diferentes geram dois hashes diferentes.
    """
    pares = []
    for item in itens or []:
        if "=" not in item:
            raise SystemExit(f"--filtro espera COLUNA=VALOR, recebeu {item!r}")
        coluna, valor = item.split("=", 1)
        pares.append((coluna.strip(), valor.strip()))
    return pares


def valor_de(bruta: dict, colunas: list[str]) -> str:
    for coluna in colunas:
        conteudo = str(bruta.get(coluna) or "").strip()
        if conteudo:
            return conteudo
    return ""


def cmd_import(args) -> int:
    caminho = Path(args.arquivo)
    if not caminho.is_file():
        return falhar(f"não é um arquivo: {caminho}")
    mapa = parse_mapa(args.mapa)
    filtros = parse_filtro(getattr(args, "filtro", None))

    with caminho.open(newline="", encoding=args.encoding) as fh:
        leitor = csv.DictReader(fh, delimiter=args.delimitador)
        if not leitor.fieldnames:
            return falhar("CSV sem cabeçalho")
        pedidas = [c for cols in mapa.values() for c in cols]
        pedidas += [c for c, _ in filtros]
        ausentes = [c for c in pedidas if c not in leitor.fieldnames]
        if ausentes:
            return falhar(f"coluna(s) ausente(s) no CSV: {', '.join(ausentes)}\n"
                          f"       colunas disponíveis: {', '.join(leitor.fieldnames)}")
        brutas = [linha for linha in leitor
                  if all(str(linha.get(col) or "").strip() == val
                         for col, val in filtros)]

    regras = carregar_regras()
    existentes = {str(linha["hash"]) for linha in linhas_de("transacoes")}
    agora = datetime.now().astimezone().isoformat(timespec="seconds")

    novas, repetidas, problemas = [], 0, []
    ocorrencias: dict[tuple, int] = defaultdict(int)
    for numero, bruta in enumerate(brutas, 2):
        try:
            data = datetime.strptime(valor_de(bruta, mapa["data"]), args.formato_data).date()
            valor = parse_valor(valor_de(bruta, mapa["valor"]), args.decimal)
        except (ValueError, KeyError, AttributeError) as erro:
            problemas.append(f"linha {numero}: {erro}")
            continue
        descricao = " ".join(valor_de(bruta, mapa["descricao"]).split())
        norm = normalizar_descricao(descricao)
        if args.inverter_sinal:
            valor = -valor
        base = (data.isoformat(), valor, norm)
        ocorrencias[base] += 1
        chave = hash_transacao(args.conta, data.isoformat(), valor, norm,
                               ocorrencias[base])
        if chave in existentes:
            repetidas += 1
            continue
        existentes.add(chave)
        categoria, subcategoria = categorizar(norm, regras)
        novas.append([
            hash_como_texto(chave), data.isoformat(), data.strftime("%Y-%m"), args.conta,
            descricao, norm, valor, args.moeda, categoria, subcategoria,
            args.metodo or "", args.fonte_id or "", agora,
        ])

    if problemas:
        for item in problemas[:10]:
            print(f"  ! {item}", file=sys.stderr)
        if not args.ignorar_erros:
            return falhar(f"{len(problemas)} linha(s) não parsearam. "
                          "Confira --mapa/--formato-data/--decimal, ou use --ignorar-erros", 3)

    if args.simular:
        print(f"SIMULAÇÃO — {len(novas)} nova(s), {repetidas} repetida(s), "
              f"{len(problemas)} com erro")
        for linha in novas[:15]:
            print(f"  {linha[1]}  {linha[6]:>10}  {linha[8] or '(sem categoria)':<18} {linha[4][:40]}")
        if len(novas) > 15:
            print(f"  … e mais {len(novas) - 15}")
        return 0

    if not novas:
        print(f"nada novo — {repetidas} linha(s) já estavam no ledger")
        return 0

    # Lote único por documento: o Sheets não tem transação, e append parcial
    # seguido de retry é absorvido pelo hash na próxima rodada.
    sheets().append(LEDGER_ID, "transacoes!A:M", novas)
    print(f"{len(novas)} transação(ões) inseridas · {repetidas} repetida(s) ignorada(s)")
    sem_categoria = sum(1 for linha in novas if not linha[8])
    if sem_categoria:
        print(f"  ! {sem_categoria} sem categoria — acrescente regra na aba 'categorias' "
              "e rode 'ledger.py recategorizar'")
    return 0


# --- recategorizar ------------------------------------------------------------


def cmd_recategorizar(args) -> int:
    regras = carregar_regras()
    if not regras:
        return falhar("nenhuma regra na aba 'categorias'")
    linhas = linhas_de("transacoes")
    if not linhas:
        print("ledger vazio")
        return 0

    categorias, mudou = [], 0
    for linha in linhas:
        atual = (linha["categoria"], linha["subcategoria"])
        if atual[0] and not args.tudo:
            categorias.append(list(atual))
            continue
        novo = categorizar(str(linha["descricao_norm"]), regras)
        if novo != atual:
            mudou += 1
        categorias.append(list(novo))

    if args.simular:
        print(f"SIMULAÇÃO — {mudou} de {len(linhas)} linha(s) mudariam de categoria")
        return 0
    if not mudou:
        print("nenhuma categoria mudaria")
        return 0
    sheets().write(LEDGER_ID, f"transacoes!I2:J{len(categorias) + 1}", categorias)
    print(f"{mudou} linha(s) recategorizada(s)")
    return 0


# --- saldo --------------------------------------------------------------------


def cmd_saldo(args) -> int:
    if getattr(args, "acumulado", False):
        args.periodo = PERIODO_ACUM
    if not args.periodo:
        return falhar("informe --periodo YYYY-MM ou --acumulado")
    formula = FORMULA_SALDO_ACUM if args.periodo == PERIODO_ACUM else FORMULA_SALDO
    existentes = linhas_de("saldos")
    for indice, linha in enumerate(existentes):
        if linha["conta"] == args.conta and linha["periodo"] == args.periodo:
            numero = indice + 2
            sheets().write(LEDGER_ID, f"saldos!A{numero}:F{numero}", [[
                args.conta, args.periodo, args.declarado,
                formula.format(l=numero), FORMULA_DELTA.format(l=numero),
                args.fonte_id or linha["fonte_id"],
            ]])
            print(f"saldo atualizado: {args.conta} {args.periodo}")
            return conferir_delta(args.conta, args.periodo)

    numero = len(existentes) + 2
    sheets().write(LEDGER_ID, f"saldos!A{numero}:F{numero}", [[
        args.conta, args.periodo, args.declarado,
        formula.format(l=numero), FORMULA_DELTA.format(l=numero),
        args.fonte_id or "",
    ]])
    print(f"saldo registrado: {args.conta} {args.periodo}")
    return conferir_delta(args.conta, args.periodo)


def saldos_pendentes(conta: str) -> bool:
    """Backend mcp: a fórmula de `saldos` só calcula depois de a fila rodar.

    Avisa e devolve True — quem chamou adia a conferência para o
    `snapshot --apos-escrita`, que confere o delta de toda linha de `saldos`.
    """
    if not any(str(l["delta"]) == "PENDENTE" for l in linhas_de("saldos") if l["conta"] == conta):
        return False
    print("  … soma de controle pendente: execute `ledger.py outbox` e carregue o export")
    print("    de depois com `ledger.py snapshot <arquivo> --apos-escrita`, que confere o delta.")
    return True


def conferir_delta(conta: str, periodo: str) -> int:
    for linha in linhas_de("saldos"):
        if linha["conta"] == conta and linha["periodo"] == periodo:
            if str(linha["delta"]) == "PENDENTE":
                print("  … soma de controle pendente: a fórmula só calcula depois de a fila")
                print("    ser executada. Rode `ledger.py outbox`, execute, e carregue o export")
                print("    de depois com `ledger.py snapshot <arquivo> --apos-escrita`.")
                return 0
            try:
                delta = float(linha["delta"] or 0)
            except (TypeError, ValueError):
                print(f"  ! delta ilegível: {linha['delta']!r}")
                return 1
            if abs(delta) < 0.01:
                print(f"  ✔ soma de controle bate (delta {delta:.2f})")
                return 0
            print(f"  ✘ DELTA {delta:.2f} — o extrato declara "
                  f"{linha['saldo_declarado']} e a soma dá {linha['saldo_calculado']}.")
            print("    Falta lançamento, sobra lançamento, ou o sinal está invertido.")
            return 1
    return 0


# --- report -------------------------------------------------------------------


def cmd_report(args) -> int:
    linhas = [l for l in linhas_de("transacoes") if str(l["periodo"]) == args.periodo]
    if not linhas:
        return falhar(f"nenhuma transação em {args.periodo}")

    # Conta que tem lançamento no período mas nenhuma linha em `saldos` nunca
    # foi conferida — e relatório sobre ledger não conferido é exatamente o
    # número errado que a soma de controle existe para impedir. O bloqueio por
    # `delta != 0` sozinho falha em ABERTO aqui: sem linha de saldo não há
    # delta, e a ausência de conferência passava por conferência OK.
    contas_no_periodo = {str(l["conta"]) for l in linhas}
    contas_conferidas = {str(s["conta"]) for s in linhas_de("saldos")
                         if str(s["periodo"]) in (args.periodo, PERIODO_ACUM)}
    sem_conferencia = sorted(contas_no_periodo - contas_conferidas)

    bloqueios = []
    for saldo in linhas_de("saldos"):
        if str(saldo["periodo"]) not in (args.periodo, PERIODO_ACUM):
            continue
        try:
            if abs(float(saldo["delta"] or 0)) >= 0.01:
                bloqueios.append(f"{saldo['conta']} (delta {saldo['delta']})")
        except (TypeError, ValueError):
            bloqueios.append(f"{saldo['conta']} (delta ilegível)")
    if sem_conferencia and not args.ignorar_delta:
        return falhar(
            "sem saldo declarado em " + args.periodo + " para: "
            + ", ".join(sem_conferencia) + ".\n"
            "       Ledger não conferido é ledger que pode estar errado sem avisar.\n"
            "       Rode 'ledger.py saldo --conta <slug> --periodo " + args.periodo
            + " --declarado <saldo do extrato>',\n"
            "       ou use --ignorar-delta e diga isso no texto.", 3)
    if bloqueios and not args.ignorar_delta:
        return falhar(
            "soma de controle não bate em: " + ", ".join(bloqueios) + ".\n"
            "       Relatório sobre ledger que não fecha vira número errado no cofre.\n"
            "       Corrija, ou use --ignorar-delta e diga isso no texto.", 3)

    por_categoria: dict[tuple[str, str], float] = defaultdict(float)
    por_moeda: dict[str, float] = defaultdict(float)
    entradas: dict[str, float] = defaultdict(float)
    entradas_transferencia: dict[str, float] = defaultdict(float)
    for linha in linhas:
        try:
            valor = float(linha["valor"])
        except (TypeError, ValueError):
            continue
        moeda = str(linha["moeda"]) or "?"
        categoria = str(linha["categoria"]) or "(sem categoria)"
        por_moeda[moeda] += valor
        if valor < 0:
            por_categoria[(moeda, categoria)] += valor
        else:
            entradas[moeda] += valor
            if categoria in CATEGORIAS_NAO_GASTO:
                entradas_transferencia[moeda] += valor

    saida = [
        "---",
        f"periodo: {args.periodo}",
        "tipo: relatório financeiro",
        "conta: pessoal",
        "fonte: ledger (Google Sheets, conta pessoal)",
        f"transacoes: {len(linhas)}",
        "---",
        "",
        f"# Finanças — {args.periodo}",
        "",
        f"Gerado do ledger em {datetime.now().astimezone().strftime('%Y-%m-%d')}. "
        f"{len(linhas)} lançamento(s).",
        "**Nenhuma transação individual é copiada para cá** — o detalhe fica na "
        "planilha, a prova em `_raw/financas/`.",
        "",
        "Entradas, saídas e resultado são **líquidos de transferência e investimento**: "
        "pagamento de fatura, aplicação, resgate e Pix entre contas dele são o mesmo "
        "dinheiro mudando de lugar, e somá-los faria o mês parecer o dobro do que foi. "
        "Por isso o resultado **não** é a variação de saldo do período — quem confere "
        "saldo é a aba `saldos`.",
        "",
    ]
    if sem_conferencia:
        saida += ["> ⚠️ **Sem saldo declarado** para: " + ", ".join(sem_conferencia) +
                  ". Os números abaixo não foram conferidos contra o extrato.", ""]
    if bloqueios:
        saida += ["> ⚠️ Soma de controle **não** fecha em: " + ", ".join(bloqueios) +
                  ". Os números abaixo são provisórios.", ""]

    for moeda in sorted(por_moeda):
        saidas = sum(v for (m, _), v in por_categoria.items() if m == moeda)
        # Transferência é o mesmo dinheiro visto duas vezes — pagamento de fatura
        # contra o débito que já está na fatura, aplicação contra a compra do
        # ativo, Pix entre contas dele. Somá-la ao total infla entrada e saída
        # na mesma medida e faz um mês parecer o dobro do que foi. O bloco fica
        # visível logo abaixo, porque escondê-lo trocaria um erro por outro.
        transf_saida = sum(por_categoria.get((moeda, c), 0.0)
                           for c in CATEGORIAS_NAO_GASTO)
        transf_entrada = entradas_transferencia.get(moeda, 0.0)
        saida += [f"## {moeda}", "",
                  f"- Entradas: **{entradas.get(moeda, 0) - transf_entrada:,.2f}**",
                  f"- Saídas: **{saidas - transf_saida:,.2f}**",
                  f"- Resultado: **{por_moeda[moeda] - transf_entrada - transf_saida:,.2f}**",
                  f"- _Transferência e investimento, fora do total: "
                  f"{transf_entrada:,.2f} de entrada, {transf_saida:,.2f} de saída_",
                  "",
                  "| Categoria | Total |", "|---|---:|"]
        itens = sorted(((c, v) for (m, c), v in por_categoria.items() if m == moeda),
                       key=lambda item: item[1])
        for categoria, valor in itens:
            saida.append(f"| {categoria} | {valor:,.2f} |")
        saida.append("")

    texto = "\n".join(saida)
    if args.saida:
        destino = ROOT / args.saida
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(texto, encoding="utf-8")
        print(f"escrito: {args.saida}")
    else:
        print(texto)
    return 0


# --- plumbing -----------------------------------------------------------------


def falhar(mensagem: str, codigo: int = 2) -> int:
    print(f"erro: {mensagem}", file=sys.stderr)
    return codigo


def cmd_info(args) -> int:
    dados = sheets().info(LEDGER_ID)
    if args.json:
        print(json.dumps(dados, ensure_ascii=False, indent=2))
        return 0
    print(f"{dados['titulo']}  ({LEDGER_ID})")
    for aba in dados["abas"]:
        registros = max(0, len(ler(f"{aba['nome']}!A:A")) - 1)
        print(f"  {aba['nome']:<14} {registros:>6} registro(s)")
    return 0


# --- backend MCP: snapshot e fila --------------------------------------------


def cmd_snapshot(args) -> int:
    import planilha_mcp as pm

    try:
        r = pm.carregar(args.planilha, Path(args.arquivo), apos_escrita=args.apos_escrita)
    except pm.ErroPlanilha as exc:
        return falhar(str(exc))
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(f"snapshot de {args.planilha}: "
              + ", ".join(f"{aba} {n}" for aba, n in r["abas"].items()))
    if not r["conferidas"]:
        return 0
    if r["problemas"]:
        print(f"✘ {len(r['problemas'])} divergência(s) em {r['conferidas']} operação(ões) — "
              f"fila arquivada em {r['arquivo_fila']}:")
        for linha in r["problemas"][:40]:
            print(f"  - {linha}")
        return 1
    print(f"✔ {r['conferidas']} operação(ões) conferida(s) célula a célula contra a planilha")
    if args.planilha == LEDGER_ID:
        ruins = []
        for s in linhas_de("saldos"):
            try:
                if abs(float(s["delta"] or 0)) >= 0.01:
                    ruins.append(s)
            except (TypeError, ValueError):
                ruins.append(s)
        for s in ruins:
            print(f"  ✘ saldos: {s['conta']} {s['periodo']} delta {s['delta']!r}")
        return 1 if ruins else 0
    return 0


def cmd_outbox(args) -> int:
    import planilha_mcp as pm

    if args.descartar:
        n = pm.descartar(args.planilha)
        print(f"{n} operação(ões) descartada(s)")
        return 0
    fila = pm.operacoes(args.planilha)
    chamadas = [pm.chamada_mcp(args.planilha, op) for op in fila]
    if args.json:
        print(json.dumps(chamadas, ensure_ascii=False))
        return 0
    if not fila:
        print("fila vazia")
        return 0
    print(f"{len(fila)} operação(ões) para executar NA ORDEM; depois, exporte de novo e")
    print("carregue com `ledger.py snapshot <arquivo> --apos-escrita`:")
    for op, ch in zip(fila, chamadas):
        print(f"\n# {op['n']}. {op['op']} — de: {op['origem']}")
        print(ch["tool"])
        print(json.dumps(ch["args"], ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ledger.py", description="Ledger financeiro na planilha da conta pessoal")
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="comando", required=True)

    p = sub.add_parser("setup", help="cria/repara abas e cabeçalhos (idempotente)")
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser("info", help="abas e contagem de registros")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("import", help="importa CSV de extrato para o ledger")
    p.add_argument("arquivo")
    p.add_argument("--conta", required=True, help="slug da conta (ver aba 'contas')")
    p.add_argument("--moeda", default="EUR")
    p.add_argument("--mapa", required=True,
                   help="data=Fecha,descricao=Concepto,valor=Importe; "
                        "'a|b' usa a primeira coluna não-vazia")
    p.add_argument("--formato-data", default="%Y-%m-%d", help="strptime, ex.: %%d/%%m/%%Y")
    p.add_argument("--decimal", default=".", choices=[".", ","])
    p.add_argument("--delimitador", default=",")
    p.add_argument("--encoding", default="utf-8")
    p.add_argument("--metodo", help="cartao, transferencia, débito…")
    p.add_argument("--fonte-id", help="id do documento em _raw/manifest.ndjson")
    p.add_argument("--filtro", action="append", metavar="COLUNA=VALOR",
                   help="só importa linhas em que COLUNA==VALOR; repetível (AND)")
    p.add_argument("--inverter-sinal", action="store_true",
                   help="banco que exporta despesa positiva")
    p.add_argument("--ignorar-erros", action="store_true")
    p.add_argument("--simular", action="store_true", help="não escreve nada")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("recategorizar", help="reaplica as regras da aba 'categorias'")
    p.add_argument("--tudo", action="store_true", help="inclusive o que já tem categoria")
    p.add_argument("--simular", action="store_true")
    p.set_defaults(func=cmd_recategorizar)

    p = sub.add_parser("saldo", help="registra o saldo declarado e confere a soma")
    p.add_argument("--conta", required=True)
    p.add_argument("--periodo", help="YYYY-MM (movimento do mês) — ou use --acumulado")
    p.add_argument("--acumulado", action="store_true",
                   help="confere o SALDO FINAL da conta contra todo o ledger, "
                        "em vez do movimento de um mês")
    p.add_argument("--declarado", required=True, type=float)
    p.add_argument("--fonte-id")
    p.set_defaults(func=cmd_saldo)

    p = sub.add_parser("snapshot", help="carrega o export xlsx da planilha (backend mcp)")
    p.add_argument("arquivo", help="o retorno do download_file_content gravado pelo harness, ou um .xlsx")
    p.add_argument("--planilha", default=LEDGER_ID)
    p.add_argument("--apos-escrita", action="store_true",
                   help="confere a fila executada contra este export e a arquiva")
    p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser("outbox", help="a fila de gravação, no formato da chamada MCP")
    p.add_argument("--planilha", default=LEDGER_ID)
    p.add_argument("--descartar", action="store_true")
    p.set_defaults(func=cmd_outbox)

    p = sub.add_parser("report", help="agrega um período em markdown")
    p.add_argument("--periodo", required=True, help="YYYY-MM")
    p.add_argument("--saida", help="caminho relativo à raiz do repo")
    p.add_argument("--ignorar-delta", action="store_true")
    p.set_defaults(func=cmd_report)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
