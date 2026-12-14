#!/usr/bin/env python3
"""Suíte do telegram.py — sem rede e sem token real."""
import contextlib
import importlib.util
import io
import os
import re
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("telegram", AQUI / "telegram.py")
tg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tg)

VAR = "TELEGRAM" + "_BOT"
ok = falhas = 0


def caso(nome, cond):
    global ok, falhas
    if cond:
        ok += 1
    else:
        falhas += 1
        print(f"FALHA {nome}")


def rodar(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = tg.main(argv)
    return rc, buf.getvalue()


tmp = Path(tempfile.mkdtemp())
tg.VINCULO = tmp / "telegram.json"
for k in (VAR, "TELEGRAM_CHAT_ID"):
    os.environ.pop(k, None)

# formatar (markdown leve → HTML do Telegram)
f = tg.formatar("## Seção\n- **#158** `jira-request` <x> & y\n  - sub\n[board](https://x.io/a)", "Fechamento")
caso("titulo em negrito", f.startswith("<b>Fechamento</b>"))
caso("secao vira negrito", "<b>Seção</b>" in f)
caso("item vira bullet com negrito e codigo", "• <b>#158</b> <code>jira-request</code>" in f)
caso("escapa < > &", "&lt;x&gt; &amp; y" in f)
caso("subitem recuado", "   • sub" in f)
caso("linha em branco entre itens", tg.formatar("- a\n- b") == "• a\n\n• b")
caso("subitem colado no pai", tg.formatar("- a\n  - b") == "• a\n   • b")
caso("link nativo", '<a href="https://x.io/a">board</a>' in f)
caso("codigo nao vira negrito", tg.formatar("`**a**`") == "<code>**a**</code>")
caso("bloco vira pre", tg.formatar("```\na<b\n```") == "<pre>a&lt;b</pre>")
caso("snake_case intacto", tg.formatar("tarefa_agendada") == "tarefa_agendada")

# partir / montar
caso("curto não parte", tg.partir("abc") == ["abc"])
longo = "\n".join(["x" * 100] * 100)
partes = tg.partir(longo, 4096)
caso("longo parte", len(partes) > 1 and all(len(p) <= 4096 for p in partes))
caso("partir não perde texto", "".join(partes).replace("\n", "") == longo.replace("\n", ""))
caso("sem quebra corta duro", all(len(p) <= 50 for p in tg.partir("y" * 120, 50)))
caso("titulo em cima", tg.montar(" corpo ", "T") == "T\n\ncorpo")
caso("sem titulo", tg.montar("corpo", None) == "corpo")

# não configurado: sai 3 e não quebra
rc, out = rodar(["enviar", "oi"])
caso("sem token sai 3", rc == 3)
os.environ[VAR] = "123456:SEGREDO-de-teste"
rc, out = rodar(["enviar", "oi"])
caso("sem chat sai 3", rc == 3)
rc, out = rodar(["enviar", "   "])
caso("mensagem vazia sai 2", rc == 2)

# o token nunca sai
caso("_limpo esconde token", "SEGREDO" not in tg._limpo(f"erro em https://x/bot{os.environ[VAR]}/sendMessage"))

# destino: só o vinculado, e sem parâmetro de destinatário
tg.VINCULO.write_text('{"chat_id": "42"}')
caso("chat do vínculo", tg._chat_id() == "42")
os.environ["TELEGRAM_CHAT_ID"] = "7"
caso("env vence vínculo", tg._chat_id() == "7")
os.environ.pop("TELEGRAM_CHAT_ID")
fonte = (AQUI / "telegram.py").read_text()
caso("enviar não aceita destinatário",
     not re.search(r'add_argument\("--(chat|para|destino|to)', fonte.split("def main")[1].split('"enviar"')[1]))

enviados = []
tg._chamar = lambda m, d=None: enviados.append((m, d)) or {}
rc, out = rodar(["enviar", "--titulo", "T", "corpo", "--silencioso"])
caso("enviar ok", rc == 0 and enviados and enviados[0][0] == "sendMessage")
caso("vai pro chat vinculado", enviados[0][1]["chat_id"] == "42")
caso("silencioso", enviados[0][1]["disable_notification"] == "true")

# vincular: ambíguo não escolhe
tg._chamar = lambda m, d=None: [
    {"message": {"chat": {"id": 1, "type": "private", "first_name": "a"}}},
    {"message": {"chat": {"id": 2, "type": "private", "first_name": "b"}}},
]
tg.VINCULO.unlink()
rc, out = rodar(["vincular"])
caso("dois chats é ambíguo", rc == 1 and not tg.VINCULO.exists())
tg._chamar = lambda m, d=None: [{"message": {"chat": {"id": 9, "type": "private", "username": "a"}}},
                                 {"message": {"chat": {"id": -5, "type": "group"}}}]
rc, out = rodar(["vincular"])
caso("grupo é ignorado, privado vincula", rc == 0 and '"9"' in tg.VINCULO.read_text())

print(f"ok: {ok}    falhas: {falhas}")
sys.exit(1 if falhas else 0)
