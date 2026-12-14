"""Publica um artigo do cofre como Google Doc na conta pessoal.

**Por que as tabelas viram imagem:** o Medium não tem tabela. Colar uma tabela do
Docs lá produz texto corrido sem alinhamento, que é pior que não ter tabela
nenhuma. Como imagem, o mesmo conteúdo sobrevive ao copiar-e-colar.

Pipeline: markdown → cada tabela vira PNG (Chrome headless, 2x) → HTML com as
imagens em base64 → upload no Drive **com conversão** para Google Doc nativo.

    uv run --project .claude/scripts --with pillow \\
        python .claude/scripts/publicar_artigo.py <artigo.md> [--upload | --update <doc_id>]

Sem flag, só gera os PNGs e o HTML — útil para conferir antes de subir.

**Legenda de tabela:** ponha um comentário HTML na linha anterior à tabela:

    <!-- tabela: Título da tabela | nota de rodapé opcional -->

Sem ele, a tabela sai como "Tabela N" sem nota.

**A largura é 620px de propósito.** A página do Docs tem ~468pt (6,5in) úteis;
620px a 96dpi cai em 465pt. Maior que isso transborda a margem, e o Docs não
avisa — a imagem simplesmente sai cortada na exportação para PDF.
"""
from __future__ import annotations

import base64
import html as html_mod
import re
import subprocess
import sys
from pathlib import Path

import hashlib
import json
import os
import shutil


def _chrome() -> str:
    """O Chrome instalado no Mac; na cloud, o Chromium pré-instalado do container."""
    for candidato in (os.environ.get("SECOND_BRAIN_CHROME"),
                      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                      "/opt/pw-browsers/chromium", shutil.which("google-chrome"),
                      shutil.which("chromium")):
        if candidato and Path(candidato).exists():
            return candidato
    sys.exit("nenhum Chrome encontrado — defina SECOND_BRAIN_CHROME")


CHROME = _chrome()

# Tipografia igual à do relatório financeiro do cofre, para o material ter
# uma cara só. Fallback completo para o caso de a fonte não existir no sistema
# que renderiza.
CSS_TABELA = """
@import url('https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap');
* { margin:0; padding:0; box-sizing:border-box; }
body {
  font-family:'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;
  background:#fff; padding:40px; display:inline-block; -webkit-font-smoothing:antialiased;
}
table { border-collapse:collapse; min-width:660px; }
caption {
  text-align:left; font-size:12px; font-weight:600; letter-spacing:.08em;
  text-transform:uppercase; color:#5c7a6e; padding-bottom:18px; white-space:nowrap;
}
th {
  font-size:12px; font-weight:600; letter-spacing:.07em; text-transform:uppercase;
  color:#5c7a6e; text-align:left; padding:0 26px 10px 0; white-space:nowrap;
  border-bottom:1.5px solid #2f6f5e;
}
td { font-size:17px; color:#1d2b25; padding:14px 26px 14px 0; border-bottom:1px solid #eaefec;
     vertical-align:top; line-height:1.45; }
tr:last-child td { border-bottom:none; }
th:last-child, td:last-child { padding-right:0; }
.num { font-family:'IBM Plex Mono',ui-monospace,monospace; font-size:16px;
       font-variant-numeric:tabular-nums; white-space:nowrap; }
/* Destaque só por peso e cor, sem preenchimento: repetido em quatro tabelas,
   bloco de cor cansa e contraste de texto não. Linha inteira quando o negrito
   marca UMA linha entre outras; só a célula quando todas as linhas têm negrito
   — senão a tabela inteira fica destacada, que é o mesmo que nenhuma. */
tr.destaque td { color:#0f3d31; font-weight:600; }
td.forte { color:#0f3d31; font-weight:600; }
footer { margin-top:16px; font-size:12.5px; color:#8a9a93; }
"""

NUM = re.compile(r"^[\d.,\-–—<>≥≤/ %()p=]+$")


def celula_html(texto: str) -> tuple[str, str]:
    """Devolve (html, classe). Negrito do markdown vira classe .forte."""
    classes = []
    forte = "**" in texto
    limpo = texto.replace("**", "").strip()
    if forte:
        classes.append("forte")
    if NUM.match(limpo) and any(c.isdigit() for c in limpo):
        classes.append("num")
    out = html_mod.escape(limpo)
    out = out.replace("`", "")
    return out, " ".join(classes)


def tabela_para_html(cabecalho: list[str], linhas: list[list[str]], legenda: str, nota: str = "") -> str:
    ths = "".join(f"<th>{html_mod.escape(c.replace('**','').strip())}</th>" for c in cabecalho)
    com_forte = [any("**" in c for c in linha) for linha in linhas]
    # Destaque de linha só faz sentido se ele distinguir alguma coisa.
    destacar_linha = 0 < sum(com_forte) < len(linhas)
    trs = []
    for linha, tem in zip(linhas, com_forte):
        tds = []
        for c in linha:
            txt, cls = celula_html(c)
            if destacar_linha:
                cls = cls.replace("forte", "").strip()  # o realce vai na linha
            tds.append(f'<td class="{cls}">{txt}</td>' if cls else f"<td>{txt}</td>")
        marca = ' class="destaque"' if (destacar_linha and tem) else ""
        trs.append(f"<tr{marca}>" + "".join(tds) + "</tr>")
    rodape = f"<footer>{html_mod.escape(nota)}</footer>" if nota else ""
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<style>{CSS_TABELA}</style></head><body>
<table><caption>{html_mod.escape(legenda)}</caption>
<thead><tr>{ths}</tr></thead><tbody>{''.join(trs)}</tbody></table>{rodape}
</body></html>"""


def renderiza_png(html: str, destino: Path) -> Path:
    tmp = destino.with_suffix(".html")
    tmp.write_text(html, encoding="utf-8")
    subprocess.run(
        [CHROME, "--headless", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
         "--force-device-scale-factor=2", "--default-background-color=ffffff",
         "--window-size=1400,900",
         f"--screenshot={destino}", tmp.as_uri()],
        check=True, capture_output=True, timeout=120,
    )
    # `sips` só existe no macOS. O screenshot do Chrome já é PNG; ele só reafirmava
    # o formato. O recorte de margem de verdade é o `recorta`, com Pillow.
    if shutil.which("sips"):
        subprocess.run(["sips", "-s", "format", "png", str(destino), "--out", str(destino)],
                       check=True, capture_output=True)
    return destino


def recorta(destino: Path) -> None:
    """Corta o excesso de branco à direita e abaixo do conteúdo."""
    from PIL import Image  # type: ignore
    im = Image.open(destino).convert("RGB")
    fundo = Image.new("RGB", im.size, (255, 255, 255))
    from PIL import ImageChops
    dif = ImageChops.difference(im, fundo)
    caixa = dif.getbbox()
    if caixa:
        pad = 36
        x0, y0, x1, y1 = caixa
        x0 = max(0, x0 - pad); y0 = max(0, y0 - pad)
        x1 = min(im.width, x1 + pad); y1 = min(im.height, y1 + pad)
        im.crop((x0, y0, x1, y1)).save(destino)


def extrai(md: str):
    """Separa o corpo em blocos: ('texto', str) e ('tabela', cabecalho, linhas)."""
    linhas = md.split("\n")
    blocos, buffer, i = [], [], 0
    while i < len(linhas):
        eh_tabela = (
            linhas[i].startswith("|")
            and i + 1 < len(linhas)
            and set(linhas[i + 1].replace("|", "").replace(" ", "")) <= set("-:")
            and linhas[i + 1].strip() != ""
        )
        if eh_tabela:
            legenda, nota = "", ""
            if buffer:
                # a legenda é um comentário HTML na linha anterior
                for k in range(len(buffer) - 1, -1, -1):
                    if buffer[k].strip():
                        m = re.match(r"<!--\s*tabela:\s*(.+?)\s*-->", buffer[k].strip())
                        if m:
                            partes_leg = m.group(1).split("|")
                            legenda = partes_leg[0].strip()
                            nota = partes_leg[1].strip() if len(partes_leg) > 1 else ""
                            buffer.pop(k)
                        break
                if buffer:
                    blocos.append(("texto", "\n".join(buffer)))
                buffer = []
            cab = [c.strip() for c in linhas[i].strip("|").split("|")]
            j = i + 2
            corpo = []
            while j < len(linhas) and linhas[j].startswith("|"):
                corpo.append([c.strip() for c in linhas[j].strip("|").split("|")])
                j += 1
            blocos.append(("tabela", cab, corpo, legenda, nota))
            i = j
        else:
            buffer.append(linhas[i]); i += 1
    if buffer:
        blocos.append(("texto", "\n".join(buffer)))
    return blocos


def md_inline(texto: str) -> str:
    t = html_mod.escape(texto)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<!\w)\*([^*]+)\*(?!\w)", r"<em>\1</em>", t)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    return t


IMG_MD = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)$")


def imagem_local(alt: str, caminho: str, base: Path) -> str:
    """Embute uma imagem do disco em base64, na mesma largura das tabelas."""
    origem = (base / caminho).resolve()
    if not origem.is_file():
        raise FileNotFoundError(f"imagem do artigo não encontrada: {origem}")
    from PIL import Image
    lw, lh = Image.open(origem).size
    w = 620
    h = round(lh * w / lw)
    b64 = base64.b64encode(origem.read_bytes()).decode()
    return (f'<p><img src="data:image/png;base64,{b64}" width="{w}" height="{h}" '
            f'alt="{html_mod.escape(alt)}"></p>')


def texto_para_html(bloco: str, base: Path | None = None) -> str:
    out, lista = [], []
    def fecha():
        nonlocal lista
        if lista:
            out.append("<ul>" + "".join(f"<li>{md_inline(x)}</li>" for x in lista) + "</ul>")
            lista = []
    for par in bloco.split("\n\n"):
        par = par.strip()
        if not par:
            continue
        m = IMG_MD.match(par)
        if m and base is not None:
            fecha(); out.append(imagem_local(m.group(1), m.group(2), base))
        elif par.startswith("## "):
            fecha(); out.append(f"<h2>{md_inline(par[3:].strip())}</h2>")
        elif par.startswith("# "):
            fecha(); out.append(f"<h1>{md_inline(par[2:].strip())}</h1>")
        elif par.startswith("*") and par.endswith("*") and "\n" not in par:
            fecha(); out.append(f"<p><em>{md_inline(par.strip('*'))}</em></p>")
        elif par.startswith("- "):
            for item in par.split("\n- "):
                lista.append(item.lstrip("- ").replace("\n", " "))
            fecha()
        elif par.strip() == "---":
            fecha(); out.append("<hr>")
        else:
            fecha(); out.append(f"<p>{md_inline(par.replace(chr(10), ' '))}</p>")
    fecha()
    return "\n".join(out)


def main() -> None:
    alvos = [a for a in sys.argv[1:] if not a.startswith("--")]
    anterior = sys.argv[sys.argv.index("--update") + 1] if "--update" in sys.argv else None
    alvos = [a for a in alvos if a != anterior]
    if not alvos:
        sys.exit("uso: publicar_artigo.py <artigo.md> [--upload | --update <doc_id>]")
    artigo = Path(alvos[0]).resolve()
    if not artigo.is_file():
        sys.exit(f"artigo não encontrado: {artigo}")
    saida = artigo.parent / "img"
    saida.mkdir(exist_ok=True)
    globals()["SAIDA"] = saida
    bruto = artigo.read_text(encoding="utf-8")
    corpo = bruto.split("---", 2)[2].split("\n## Notas de produção")[0]
    titulo = re.search(r"^# (.+)$", corpo, re.M).group(1)
    corpo = corpo.replace(f"# {titulo}", "", 1)

    partes, n = [], 0
    prefixo = artigo.stem
    for bloco in extrai(corpo):
        if bloco[0] == "texto":
            partes.append(texto_para_html(bloco[1], artigo.parent))
        else:
            _, cab, linhas, legenda, nota = bloco
            legenda = legenda or f"Tabela {n + 1}"
            png = saida / f"{prefixo}-tabela-{n + 1}.png"
            renderiza_png(tabela_para_html(cab, linhas, legenda, nota), png)
            try:
                recorta(png)
            except Exception as e:  # Pillow pode não estar instalado
                print(f"  (sem recorte: {e})")
            b64 = base64.b64encode(png.read_bytes()).decode()
            from PIL import Image  # largura útil do Docs: 6,5in = 624px a 96dpi
            larg_px, alt_px = Image.open(png).size
            w = 620
            h = round(alt_px * w / larg_px)
            partes.append(
                f'<p><img src="data:image/png;base64,{b64}" width="{w}" height="{h}" '
                f'alt="{html_mod.escape(legenda)}"></p>'
            )
            print(f"  tabela {n+1} → {png.name} ({png.stat().st_size//1024} KB)")
            n += 1

    doc_html = f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<title>{html_mod.escape(titulo)}</title></head><body>
<h1>{html_mod.escape(titulo)}</h1>
{''.join(partes)}
</body></html>"""
    destino = saida / f"{prefixo}.build.html"
    destino.write_text(doc_html, encoding="utf-8")
    print(f"\nHTML montado: {destino} ({destino.stat().st_size//1024} KB, {n} tabelas como imagem)")

    doc_id = None
    for i, a in enumerate(sys.argv):
        if a == "--update" and i + 1 < len(sys.argv):
            doc_id = sys.argv[i + 1]

    nuvem = os.environ.get("CLAUDE_CODE_REMOTE") == "true" or "--mcp" in sys.argv
    if nuvem and ("--upload" in sys.argv or doc_id):
        # F5: sem OAuth próprio na cloud. O agente sobe pelo conector, com o arquivo
        # por referência — o HTML, com as imagens em base64, não passa pela janela.
        # `--update` não tem equivalente: `Google_Drive__update_file` não troca
        # conteúdo (gotcha de 2026-10-16), então republicar cria um Doc novo.
        digest = hashlib.sha256(destino.read_bytes()).hexdigest()
        chamada = {"title": titulo, "contentMimeType": "text/html",
                   "base64Content": f"sha256:{digest}:{destino.as_posix()}"}
        print("\nsuba pelo MCP (conta pessoal):")
        print(f"  mcp__Google_Drive__create_file {json.dumps(chamada, ensure_ascii=False)}")
        if doc_id:
            print(f"  ! --update {doc_id} não existe pelo MCP: isto cria um Doc NOVO. O antigo "
                  "fica no Drive; troque o link na tarefa com `tarefas.py doc <n> --vincular`")
        return

    if "--upload" in sys.argv or doc_id:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "gsuite"))
        import auth  # noqa: PLC0415 — só o caminho do Mac usa o OAuth próprio
        from googleapiclient.http import MediaFileUpload
        api = auth.service("drive", "v3")
        media = MediaFileUpload(str(destino), mimetype="text/html", resumable=True)
        if doc_id:
            r = api.files().update(fileId=doc_id, media_body=media,
                                   fields="id,name,webViewLink").execute()
            print(f"\nGoogle Doc atualizado: {r['name']}")
        else:
            r = api.files().create(
                body={"name": titulo, "mimeType": "application/vnd.google-apps.document"},
                media_body=media, fields="id,name,webViewLink").execute()
            print(f"\nGoogle Doc criado: {r['name']}")
        print(f"  {r['webViewLink']}")


if __name__ == "__main__":
    main()
