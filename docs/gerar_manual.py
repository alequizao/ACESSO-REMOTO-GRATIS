# Alequizão Remoto — desenvolvido por Alequizão (instagram.com/alequizao)
"""Gera site/manual/index.html a partir de docs/MANUAL.md (fonte única do manual).

Uso: python3 docs/gerar_manual.py <versao>
Conversor mínimo de Markdown (títulos, parágrafos, listas, tabelas, citações, imagens em <img>,
negrito, código e links): suficiente para o MANUAL.md, sem dependências.
"""
import html
import json
import os
import re
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://alequizao.com/remoto/manual/"


def ancora(txt):
    t = re.sub(r"[^\w\- ]", "", txt.lower(), flags=re.UNICODE).strip()
    return re.sub(r"\s", "-", t)


def inline(t):
    partes = re.split(r"(<img [^>]*>)", t)
    out = []
    for p in partes:
        if p.startswith("<img "):
            src = re.search(r'src="([^"]*)"', p).group(1)
            alt = re.search(r'alt="([^"]*)"', p)
            alt = alt.group(1) if alt else ""
            out.append(f'<img src="{src}?v=1" alt="{html.escape(alt)}" loading="lazy">')
            continue
        p = html.escape(p, quote=False)
        p = re.sub(r"`([^`]+)`", r"<code>\1</code>", p)
        p = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", p)
        p = re.sub(r"\*([^*]+)\*", r"<i>\1</i>", p)
        p = re.sub(r"\[([^\]]+)\]\(([^)]+)\)",
                   lambda m: f'<a href="{m.group(2)}"' + (' target="_blank" rel="noopener"' if m.group(2).startswith("http") else "") + f">{m.group(1)}</a>", p)
        p = re.sub(r"(?<![\"'>])(https://[^\s<)]+)", r'<a href="\1">\1</a>', p)
        out.append(p)
    return "".join(out)


def converter(md):
    linhas = md.split("\n")
    out, i, titulo, faq = [], 0, "", []
    while i < len(linhas):
        l = linhas[i]
        if not l.strip():
            i += 1
            continue
        m = re.match(r"^(#{1,3}) (.*)", l)
        if m:
            n, txt = len(m.group(1)), m.group(2)
            if n == 1:
                titulo = txt
                out.append(f"<h1>{inline(txt)}</h1>")
            else:
                out.append(f'<h{n} id="{ancora(txt)}">{inline(txt)}</h{n}>')
            i += 1
            continue
        if l.strip() == "---":
            out.append("<hr>")
            i += 1
            continue
        if l.startswith("|"):
            bloco = []
            while i < len(linhas) and linhas[i].startswith("|"):
                bloco.append([c.strip() for c in linhas[i].strip().strip("|").split("|")])
                i += 1
            cab, corpo = bloco[0], bloco[2:]
            t = "<div class=\"tabela\"><table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in cab) + "</tr></thead><tbody>"
            for r in corpo:
                t += "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>"
                if titulo and cab[0] == "Problema":
                    faq.append((r[0], re.sub(r"[*`]", "", r[1])))
            out.append(t + "</tbody></table></div>")
            continue
        if l.startswith(">"):
            bloco = []
            while i < len(linhas) and linhas[i].startswith(">"):
                bloco.append(inline(linhas[i].lstrip("> ").rstrip()))
                i += 1
            out.append("<blockquote>" + "<br>".join(bloco) + "</blockquote>")
            continue
        m = re.match(r"^(\s*)(-|\d+\.) ", l)
        if m:
            tag = "ol" if m.group(2)[0].isdigit() else "ul"
            itens = []
            while i < len(linhas) and re.match(r"^(-|\d+\.) ", linhas[i]):
                itens.append(inline(re.sub(r"^(-|\d+\.) ", "", linhas[i])))
                i += 1
            out.append(f"<{tag}>" + "".join(f"<li>{x}</li>" for x in itens) + f"</{tag}>")
            continue
        bloco = []
        while i < len(linhas) and linhas[i].strip() and not re.match(r"^(#|\||>|-|\d+\.|---)", linhas[i]):
            bloco.append(linhas[i].strip())
            i += 1
        if len(bloco) == 1 and bloco[0].startswith("<img "):
            out.append(f"<figure>{inline(bloco[0])}</figure>")
        else:
            out.append("<p>" + inline(" ".join(bloco)) + "</p>")
    return titulo, "\n".join(out), faq


def main():
    versao = sys.argv[1] if len(sys.argv) > 1 else "1.0.0"
    md = open(os.path.join(RAIZ, "docs", "MANUAL.md"), encoding="utf-8").read()
    md = md.replace("Versão online deste manual: https://alequizao.com/remoto/manual/",
                    "Página do programa e download: https://alequizao.com/remoto/")
    titulo, corpo, faq = converter(md)
    desc = ("Manual de uso do Alequizão Remoto, acesso remoto grátis para Windows: um mouse e teclado "
            "para vários PCs, controlar outro PC, copiar e colar e enviar arquivos entre PCs.")
    ld = [
        {"@context": "https://schema.org", "@type": "TechArticle", "@id": URL + "#manual",
         "headline": "Manual de uso do Alequizão Remoto", "description": desc, "inLanguage": "pt-BR",
         "url": URL, "image": URL + "img/tela-completa.png", "datePublished": "2026-11-27",
         "dateModified": "2026-11-27", "softwareVersion": versao,
         "about": {"@type": "SoftwareApplication", "name": "Alequizão Remoto", "url": "https://alequizao.com/remoto/",
                   "operatingSystem": "Windows 10, Windows 11", "applicationCategory": "UtilitiesApplication",
                   "offers": {"@type": "Offer", "price": "0", "priceCurrency": "BRL"}},
         "author": {"@id": "https://alequizao.com/#alequizao"},
         "publisher": {"@id": "https://alequizao.com/#alequizao"}},
        {"@context": "https://schema.org", "@type": "Person", "@id": "https://alequizao.com/#alequizao",
         "name": "Alequizão", "alternateName": "Alex Lima", "url": "https://alequizao.com/",
         "sameAs": ["https://instagram.com/alequizao", "https://github.com/alequizao"], "telephone": "+55-82-98871-7072",
         "address": {"@type": "PostalAddress", "addressLocality": "Maceió", "addressRegion": "AL", "addressCountry": "BR"}},
        {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Alequizão", "item": "https://alequizao.com/"},
            {"@type": "ListItem", "position": 2, "name": "Alequizão Remoto", "item": "https://alequizao.com/remoto/"},
            {"@type": "ListItem", "position": 3, "name": "Manual de uso", "item": URL}]},
        {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": p, "acceptedAnswer": {"@type": "Answer", "text": r}} for p, r in faq]},
    ]
    pagina = f"""<!doctype html>
<!-- Alequizão Remoto · manual gerado por docs/gerar_manual.py a partir de docs/MANUAL.md — não editar à mão -->
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Manual do Alequizão Remoto: acesso remoto grátis</title>
<meta name="description" content="{html.escape(desc)}">
<link rel="canonical" href="{URL}">
<link rel="alternate" hreflang="pt-BR" href="{URL}"><link rel="alternate" hreflang="x-default" href="{URL}">
<link rel="icon" href="/remoto/icone-192.png?v=1">
<meta name="theme-color" content="#2563EB">
<meta property="og:type" content="article"><meta property="og:locale" content="pt_BR">
<meta property="og:title" content="Manual do Alequizão Remoto"><meta property="og:description" content="{html.escape(desc)}">
<meta property="og:url" content="{URL}"><meta property="og:image" content="{URL}img/tela-completa.png">
<meta name="twitter:card" content="summary_large_image">
<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>
<style>
:root{{--azul:#2563EB;--fundo:#F3F4F6;--card:#fff;--txt:#111827;--sub:#6B7280;--linha:#E5E7EB}}
*{{box-sizing:border-box}}html{{scroll-behavior:smooth}}
body{{margin:0;font-family:Inter,Poppins,system-ui,sans-serif;background:var(--fundo);color:var(--txt);padding:max(16px,env(safe-area-inset-top)) max(16px,env(safe-area-inset-right)) 32px max(16px,env(safe-area-inset-left))}}
main{{max-width:820px;margin:0 auto;background:var(--card);border-radius:16px;box-shadow:0 4px 20px rgba(0,0,0,.06);padding:24px clamp(16px,4vw,40px)}}
nav.topo{{max-width:820px;margin:0 auto 12px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}}
nav.topo a{{color:var(--azul);font-weight:600;text-decoration:none}}nav.topo img{{width:36px;height:36px;border-radius:9px}}
h1{{font-size:clamp(22px,5vw,30px);margin:0 0 12px}}h2{{font-size:21px;margin:32px 0 10px;padding-top:8px;border-top:1px solid var(--linha)}}
p,li{{line-height:1.6}}a{{color:var(--azul)}}code{{background:#EEF2FF;border-radius:6px;padding:1px 6px;font-family:ui-monospace,monospace;font-size:.92em;overflow-wrap:anywhere}}
figure{{margin:16px 0}}figure img{{max-width:100%;height:auto;border-radius:12px;border:1px solid var(--linha);box-shadow:0 2px 10px rgba(0,0,0,.05)}}
blockquote{{margin:16px 0;padding:12px 16px;background:#EFF6FF;border-left:4px solid var(--azul);border-radius:8px}}
.tabela{{overflow-x:auto;margin:12px 0}}table{{border-collapse:collapse;width:100%;font-size:15px}}th,td{{text-align:left;padding:9px 10px;border-bottom:1px solid var(--linha);vertical-align:top}}th{{background:#F9FAFB}}
hr{{border:0;border-top:1px solid var(--linha);margin:24px 0}}hr+h2{{border-top:0;margin-top:0}}
.baixar{{display:inline-block;background:var(--azul);color:#fff!important;border-radius:12px;padding:12px 18px;font-weight:600;text-decoration:none;margin:4px 0 8px}}
footer{{text-align:center;color:var(--sub);margin-top:24px;font-size:14px}}footer a{{color:var(--azul);font-weight:600}}
</style>
</head>
<body>
<nav class="topo"><img src="/remoto/icone-192.png?v=1" alt="Ícone do Alequizão Remoto"><a href="/remoto/">← Alequizão Remoto</a><span style="color:var(--sub)">· versão {versao}</span></nav>
<main>
{corpo}
<p><a class="baixar" href="/remoto/Alequizao-Mouse-Instalador.exe?v={versao}" download>Baixar para Windows (grátis)</a></p>
</main>
<footer><a href="https://instagram.com/alequizao" target="_blank" rel="noopener">Desenvolvido por Alequizão</a> · <a href="https://wa.me/5582988717072" target="_blank" rel="noopener">WhatsApp (82) 98871-7072</a> · <a href="https://github.com/alequizao/ACESSO-REMOTO-GRATIS" target="_blank" rel="noopener">Código no GitHub</a></footer>
<script>
/* Alequizão Remoto — desenvolvido por Alequizão (instagram.com/alequizao) */
var VERSAO='{versao}';
setInterval(function(){{fetch('/remoto/versao.json?t='+Date.now(),{{cache:'no-store'}}).then(function(r){{return r.json()}}).then(function(j){{if(j.versao&&j.versao!==VERSAO)location.reload()}}).catch(function(){{}})}},30000);
</script>
</body>
</html>
"""
    destino = os.path.join(RAIZ, "site", "manual", "index.html")
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    open(destino, "w", encoding="utf-8").write(pagina)
    print(destino)


if __name__ == "__main__":
    main()
