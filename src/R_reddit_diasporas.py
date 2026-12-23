#!/usr/bin/env python3
"""R. Image pour Reddit : les diasporas italienne, espagnole et polonaise, côte à côte.

Reprend les données de la carte des diasporas du site (sorties/site/28_millions_de_vies.html,
écrit par S_site.py) et dessine trois cartes de France métropolitaine par bassin de vie,
avec le drapeau de chaque pays, une échelle commune (part des décès, logarithmique) et le classement
des bassins où chaque diaspora pèse le plus. Rien à installer : Python seul, puis Chrome ou Edge
(déjà sur le PC) pour faire le PNG.

  py -3.12 src/R_reddit_diasporas.py              # français et anglais
  py -3.12 src/R_reddit_diasporas.py --langue en  # anglais seulement
  py -3.12 src/R_reddit_diasporas.py --pays "Italie,Espagne,Portugal"   # autres pays du menu des diasporas

Sortie : sorties/reddit/diasporas_fr.png et diasporas_en.png (3200 x 2000 px), plus le .html de chacune.
Sans Chrome ni Edge trouvé : ouvrir le .html et faire une capture d'écran.
"""
import argparse
import base64
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys

ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(ICI)
SITE = os.path.join(ICI, "site")

W_PAGE, H_PAGE, ECHELLE_PX = 1600, 1000, 2          # CSS px ; PNG = x2
ECHELLE = ["#f2ebdf", "#f1d2b4", "#e9a679", "#d2552a", "#8c2a0c", "#4d1503"]   # celle du site
VIDE = "#e9e2d6"

# drapeaux simplifiés (proportions 3:2), en SVG : les émojis drapeaux ne s'affichent pas sous Windows
DRAPEAUX = {
    "Italie": '<rect width="1" height="2" fill="#009246"/><rect x="1" width="1" height="2" fill="#fff"/><rect x="2" width="1" height="2" fill="#ce2b37"/>',
    "Espagne": '<rect width="3" height="2" fill="#aa151b"/><rect y=".5" width="3" height="1" fill="#f1bf00"/>',
    "Pologne": '<rect width="3" height="1" fill="#fff"/><rect y="1" width="3" height="1" fill="#dc143c"/>',
    "Portugal": '<rect width="3" height="2" fill="#da291c"/><rect width="1.2" height="2" fill="#046a38"/><circle cx="1.2" cy="1" r=".42" fill="#ffe900"/>',
    "Belgique": '<rect width="1" height="2" fill="#000"/><rect x="1" width="1" height="2" fill="#fdda24"/><rect x="2" width="1" height="2" fill="#ef3340"/>',
    "Allemagne": '<rect width="3" height=".67" fill="#000"/><rect y=".67" width="3" height=".67" fill="#dd0000"/><rect y="1.33" width="3" height=".67" fill="#ffce00"/>',
    "Maroc": '<rect width="3" height="2" fill="#c1272d"/><text x="1.5" y="1.32" font-size="1" text-anchor="middle" fill="none" stroke="#006233" stroke-width=".08">★</text>',
    "Tunisie": '<rect width="3" height="2" fill="#e70013"/><circle cx="1.5" cy="1" r=".5" fill="#fff"/>',
    "Turquie": '<rect width="3" height="2" fill="#e30a17"/><circle cx="1.25" cy="1" r=".5" fill="#fff"/><circle cx="1.37" cy="1" r=".4" fill="#e30a17"/>',
    "Suisse": '<rect width="3" height="2" fill="#da291c"/><rect x="1.35" y=".55" width=".3" height=".9" fill="#fff"/><rect x="1.05" y=".85" width=".9" height=".3" fill="#fff"/>',
}

TXT = {
    "fr": dict(
        surtitre="28 millions de vies · le fichier des décès de l'INSEE, 1972-2025",
        titre="Italiens, Espagnols, Polonais : trois immigrations, trois France",
        sous="Part des décès de chaque bassin de vie qui concernent une personne née dans le pays, 1972-2025",
        total=lambda n: f"{fmt_n(n, 'fr')} décès en France",
        top="Là où ils pèsent le plus",
        legende="Part des décès du bassin de vie (échelle logarithmique, commune aux trois cartes)",
        masque=lambda s: f"Moins de {s} décès",
        credit="Vizconti · 28 millions de vies",
        source=lambda s: ("Source : fichier des personnes décédées (INSEE), 28,7 millions de décès en France de 1972 à 2025, "
                          "pays de naissance déclaré à l'état civil ; bassins de vie 2022. Lieu de décès = commune de l'acte, "
                          f"souvent celle de l'hôpital. France métropolitaine. Bassins de moins de {s} décès de natifs masqués."),
    ),
    "en": dict(
        surtitre="28 million lives · France's public register of deaths (INSEE), 1972-2025",
        titre="Where Italian, Spanish and Polish immigrants died in France",
        sous="Share of all deaths in each local area (bassin de vie) that were people born in that country, 1972-2025",
        total=lambda n: f"{fmt_n(n, 'en')} deaths in France",
        top="Strongest presence",
        legende="Share of deaths in the area (log scale, shared by the three maps)",
        masque=lambda s: f"Fewer than {s} deaths",
        credit="Vizconti · 28 million lives",
        source=lambda s: ("Source: INSEE register of deceased persons, 28.7 million deaths in France 1972-2025, country of birth "
                          "as recorded by the civil registry; 2022 bassins de vie (INSEE catchment areas). Place of death = "
                          f"municipality of registration, often the hospital. Metropolitan France. Areas with fewer than {s} "
                          "deaths of natives hidden."),
    ),
}
NOMS_EN = {"Italie": "Italy", "Espagne": "Spain", "Pologne": "Poland"}


def fmt_n(n, lg):
    s = f"{int(round(n)):,}"
    return s.replace(",", "\u202f") if lg == "fr" else s


def fmt_pct(v, lg, dec=None):
    x = 100 * v
    if dec is None:
        dec = 1 if x < 10 else 0
    s = f"{x:.{dec}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".") if dec > 1 else s
    return (s.replace(".", ",") + "\u202f%") if lg == "fr" else s + "%"


# ---------------------------------------------------------------- données
def lire_donnees(chemin):
    if chemin.endswith(".json"):
        c = json.load(open(chemin, encoding="utf-8"))
        return dict(v1=c.get("v1", c), deps=None, seuil=10)
    h = open(chemin, encoding="utf-8").read()
    m = re.search(r'<script id="donnees" type="application/json">(.*?)</script>', h, re.S)
    if not m:
        sys.exit(f"Données introuvables dans {chemin}")
    return json.loads(m.group(1))


def decoder(g):
    out = []
    for fid, polys in g["f"]:
        pp = []
        for rings in polys:
            rr = []
            for flat in rings:
                x = y = 0
                pts = []
                for k in range(0, len(flat), 2):
                    x += flat[k]
                    y += flat[k + 1]
                    pts.append((g["x0"] + x / g["q"], g["y0"] + y / g["q"]))
                rr.append(pts)
            pp.append(rr)
        out.append((fid, pp))
    return out


def deplier(v, n):
    out, i = [0] * n, -1
    for k in range(0, len(v), 2):
        i += v[k]
        out[i] = v[k + 1]
    return out


LON_MIN_METRO = -6.0   # les encarts outre-mer sont placés vers -8,4° : on les écarte


CORSE = (-1.3, 0.9)    # la Corse rapprochée du continent (décalage en degrés) : cartes plus grandes


def rapprocher_corse(feats):
    out = []
    for fid, pp in feats:
        pts = [p for po in pp for r in po for p in r]
        if pts and sum(p[0] for p in pts) / len(pts) > 8.4 and sum(p[1] for p in pts) / len(pts) < 43.2:
            pp = [[[(x + CORSE[0], y + CORSE[1]) for x, y in r] for r in po] for po in pp]
        out.append((fid, pp))
    return out


def metro(feats):
    return [all(p[0] > LON_MIN_METRO for po in pp for r in po for p in r) for _, pp in feats]


mercY = lambda lat: math.log(math.tan(math.pi / 4 + lat * math.pi / 360))


class Proj:
    def __init__(self, feats, garder, W):
        xs = [p[0] for (f, pp), g in zip(feats, garder) if g for po in pp for r in po for p in r]
        ys = [p[1] for (f, pp), g in zip(feats, garder) if g for po in pp for r in po for p in r]
        self.l0, self.l1, self.a0, self.a1 = min(xs), max(xs), min(ys), max(ys)
        self.k = W / ((self.l1 - self.l0) * math.pi / 180)
        self.W, self.H = W, (mercY(self.a1) - mercY(self.a0)) * self.k

    def p(self, lon, lat):
        return (lon - self.l0) * math.pi / 180 * self.k, (mercY(self.a1) - mercY(lat)) * self.k

    def d(self, pp):
        return "".join("M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in (self.p(*q) for q in r)) + "Z" for po in pp for r in po)


def couleur(v, lo, hi):
    t = min(1, max(0, (math.log(v) - math.log(lo)) / (math.log(hi) - math.log(lo))))
    t *= len(ECHELLE) - 1
    i = min(int(t), len(ECHELLE) - 2)
    f = t - i
    a, b = ECHELLE[i], ECHELLE[i + 1]
    c = [round(int(a[j:j + 2], 16) * (1 - f) + int(b[j:j + 2], 16) * f) for j in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(c)


def quantile(vals, q):
    a = sorted(v for v in vals if v > 0)
    return a[min(len(a) - 1, int(q * (len(a) - 1)))] if a else 1


def ticks_log(lo, hi):
    out = []
    for e in range(-6, 1):
        for m in (1, 2, 5):
            v = m * 10 ** e
            if lo * 0.999 <= v <= hi * 1.001:
                out.append(v)
    return out


# ---------------------------------------------------------------- page
def police(nom):
    p = os.path.join(SITE, nom)
    return base64.b64encode(open(p, "rb").read()).decode() if os.path.exists(p) else None


def page(D, pays, lg, titre=None, credit=None):
    T, V, seuil = dict(TXT[lg]), D["v1"], D.get("seuil", 10)
    if titre:
        T["titre"] = titre
    feats = rapprocher_corse(decoder(V["geo"]))
    garder = metro(feats)
    nbv = len(V["libs"])
    menu = {m["fr"]: m for m in V["menu"] if m["c"] in ("pays", "autre", "alg")}
    manquants = [p for p in pays if p not in menu]
    if manquants:
        sys.exit(f"Pas dans le menu des diasporas : {', '.join(manquants)} (choix : {', '.join(menu)})")
    series = []
    for p in pays:
        n = deplier(menu[p]["v"], nbv)
        val = [(n[i] / V["deces"][i]) if n[i] and V["deces"][i] and garder[i] else 0 for i in range(nbv)]
        series.append((p, menu[p], n, val))
    tout = [v for _, _, _, val in series for v in val if v > 0]
    lo = quantile(tout, 0.02)
    hi = max(quantile(tout, 0.995), lo * 1.01)

    GAP, MARGE = 36, 64
    Wc = (W_PAGE - 2 * MARGE - 2 * GAP) / 3
    pr = Proj(feats, garder, Wc)
    chem = [pr.d(pp) if g else None for (f, pp), g in zip(feats, garder)]
    deps = ""
    if D.get("deps"):
        fd = rapprocher_corse(decoder(D["deps"]))
        deps = "".join(f'<path d="{pr.d(pp)}"/>' for (f, pp), g in zip(fd, metro(fd)) if g)

    panneaux = []
    for p, m, n, val in series:
        tot = sum(n)    # France entière, outre-mer compris
        paths = "".join(f'<path d="{c}" fill="{couleur(val[i], lo, hi) if val[i] > 0 else VIDE}"/>'
                        for i, c in enumerate(chem) if c)
        top = sorted(((v, i) for i, v in enumerate(val) if v > 0), reverse=True)[:5]
        lignes = "".join(f'<div class="l"><span>{V["libs"][i]}</span><i style="width:{100 * v / top[0][0]:.0f}%;background:{couleur(v, lo, hi)}"></i>'
                         f'<b>{fmt_pct(v, lg)}</b></div>' for v, i in top)
        nom = p if lg == "fr" else NOMS_EN.get(p, m.get("en", p))
        drap = DRAPEAUX.get(p, '<rect width="3" height="2" fill="#ccc"/>')
        panneaux.append(f"""<section class="pan">
  <header><svg class="drap" viewBox="0 0 3 2" preserveAspectRatio="none">{drap}</svg>
    <div><h2>{nom}</h2><div class="tot">{T['total'](tot)}</div></div></header>
  <svg class="carte" viewBox="0 0 {pr.W:.0f} {pr.H:.0f}" width="{pr.W:.0f}" height="{pr.H:.0f}">
    <g class="bv">{paths}</g><g class="dep">{deps}</g></svg>
  <div class="top"><div class="tt">{T['top']}</div>{lignes}</div>
</section>""")

    tk = ticks_log(lo, hi)
    lw = 420
    pos = lambda v: lw * (math.log(v) - math.log(lo)) / (math.log(hi) - math.log(lo))
    stops = "".join(f'<stop offset="{k / 20:.2f}" stop-color="{couleur(math.exp(math.log(lo) + k / 20 * (math.log(hi) - math.log(lo))), lo, hi)}"/>' for k in range(21))
    legende = (f'<svg width="{lw + 40}" height="34"><defs><linearGradient id="g">{stops}</linearGradient></defs>'
               f'<rect x="20" y="2" width="{lw}" height="12" rx="2" fill="url(#g)"/>'
               + "".join(f'<line x1="{20 + pos(v):.1f}" x2="{20 + pos(v):.1f}" y1="14" y2="18" stroke="#5f584e"/>'
                         f'<text x="{20 + pos(v):.1f}" y="31" text-anchor="middle">{fmt_pct(v, lg, max(0, -math.floor(math.log10(100 * v) + 1e-9)))}</text>' for v in tk)
               + "</svg>")
    fr_ser, fr_sans = police("Fraunces.woff2"), police("Inter.woff2")
    fontes = "".join(f'@font-face{{font-family:"{n}";src:url(data:font/woff2;base64,{b}) format("woff2");font-weight:100 900;}}'
                     for n, b in (("Fraunces", fr_ser), ("Inter", fr_sans)) if b)
    return f"""<!DOCTYPE html><html lang="{lg}"><head><meta charset="utf-8"><title>{T['titre']}</title><style>
{fontes}
*{{box-sizing:border-box}}html,body{{margin:0}}
body{{width:{W_PAGE}px;height:{H_PAGE}px;background:#f6f1e8;color:#1d1b18;font:400 15px/1.45 Inter,"Segoe UI",Arial,sans-serif;
  padding:44px {MARGE}px 30px;display:flex;flex-direction:column;overflow:hidden}}
.surtitre{{font:600 12.5px/1 Inter,sans-serif;letter-spacing:.2em;text-transform:uppercase;color:#d2552a}}
h1{{font:560 46px/1.06 Fraunces,Georgia,serif;letter-spacing:-.02em;margin:12px 0 8px}}
.sous{{font-size:18px;color:#5f584e;margin:0 0 26px}}
.pans{{display:flex;gap:{GAP}px}}.pan{{width:{Wc:.0f}px}}
.pan header{{display:flex;align-items:center;gap:14px;margin-bottom:10px;padding-bottom:10px;border-bottom:1.5px solid #1d1b18}}
.drap{{width:54px;height:36px;flex:none;border-radius:2px;box-shadow:0 0 0 1px rgba(29,27,24,.18),0 2px 5px rgba(29,27,24,.12)}}
h2{{font:560 30px/1 Fraunces,Georgia,serif;margin:0 0 5px;letter-spacing:-.01em}}
.tot{{font-size:14px;color:#5f584e;font-variant-numeric:tabular-nums}}
.carte{{display:block}}.bv path{{stroke:#cfc5b5;stroke-width:.3}}.dep path{{fill:none;stroke:rgba(29,27,24,.42);stroke-width:.5}}
.top{{margin-top:8px;font-size:13px}}.tt{{font:600 11px/1 Inter,sans-serif;letter-spacing:.12em;text-transform:uppercase;color:#978f83;margin-bottom:6px}}
.l{{display:grid;grid-template-columns:170px 1fr 52px;align-items:center;gap:10px;height:19px}}
.l span{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}.l i{{display:block;height:9px;border-radius:1px}}
.l b{{text-align:right;font-weight:600;font-variant-numeric:tabular-nums}}
footer{{margin-top:auto;display:flex;gap:40px;align-items:flex-end;border-top:1px solid #d9d0c2;padding-top:14px}}
.leg{{flex:none}}.leg .lt{{font-size:12.5px;color:#5f584e;margin-bottom:4px;padding-left:20px}}.leg text{{font:500 11.5px Inter,sans-serif;fill:#5f584e}}
.leg .vide{{display:inline-flex;align-items:center;gap:6px;font-size:11.5px;color:#5f584e;padding-left:20px}}.leg .vide i{{width:14px;height:10px;background:{VIDE};display:inline-block}}
.src{{font-size:11.5px;line-height:1.45;color:#978f83}}.credit{{margin-top:6px;font-weight:600;letter-spacing:.06em;color:#5f584e}}
</style></head><body>
<div class="surtitre">{T['surtitre']}</div>
<h1>{T['titre']}</h1><p class="sous">{T['sous']}</p>
<div class="pans">{''.join(panneaux)}</div>
<footer><div class="leg"><div class="lt">{T['legende']}</div>{legende}<div class="vide"><i></i>{T['masque'](seuil)}</div></div>
<div class="src">{T['source'](seuil)}<div class="credit">{T['credit']}{(' · ' + credit) if credit else ''}</div></div></footer>
</body></html>"""


# ---------------------------------------------------------------- PNG
def navigateur():
    cands = [shutil.which(n) for n in ("chrome", "google-chrome", "chromium", "msedge")]
    for base in (os.environ.get("PROGRAMFILES", r"C:\Program Files"), os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "")):
        cands += [os.path.join(base, r"Google\Chrome\Application\chrome.exe"), os.path.join(base, r"Microsoft\Edge\Application\msedge.exe")]
    return next((c for c in cands if c and os.path.exists(c)), None)


def png(nav, html, dest):
    url = "file:///" + os.path.abspath(html).replace("\\", "/").lstrip("/")
    cmd = [nav, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--force-device-scale-factor={ECHELLE_PX}",
           f"--window-size={W_PAGE},{H_PAGE}", "--virtual-time-budget=3000", f"--screenshot={os.path.abspath(dest)}", url]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return os.path.exists(dest), r.stderr[-400:]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default=os.path.join(RACINE, "sorties", "site", "28_millions_de_vies.html"),
                    help="page du site (ou sorties/site/cache_diasporas.json)")
    ap.add_argument("--pays", default="Italie,Espagne,Pologne", help="trois origines du menu des diasporas, noms français")
    ap.add_argument("--langue", choices=["fr", "en", "les2"], default="les2")
    ap.add_argument("--titre", help="remplace le titre (une seule langue conseillée avec --langue)")
    ap.add_argument("--credit", help="signature ajoutée au crédit en bas à droite, ex. u/pseudo")
    ap.add_argument("--sortie", default=os.path.join(RACINE, "sorties", "reddit"))
    a = ap.parse_args()
    if not os.path.exists(a.source):
        alt = os.path.join(RACINE, "sorties", "site", "cache_diasporas.json")
        if os.path.exists(alt):
            a.source = alt
        else:
            sys.exit(f"{a.source} absent : lance d'abord py -3.12 src/S_site.py")
    D = lire_donnees(a.source)
    if not D.get("v1"):
        sys.exit("Pas de carte des diasporas dans la page (bv_contours.geojson manquait au moment de S_site.py)")
    pays = [p.strip() for p in a.pays.split(",") if p.strip()]
    os.makedirs(a.sortie, exist_ok=True)
    nav = navigateur()
    for lg in (["fr", "en"] if a.langue == "les2" else [a.langue]):
        h = os.path.join(a.sortie, f"diasporas_{lg}.html")
        open(h, "w", encoding="utf-8").write(page(D, pays, lg, a.titre, a.credit))
        if nav:
            ok, err = png(nav, h, os.path.join(a.sortie, f"diasporas_{lg}.png"))
            print(f"-> {os.path.join(a.sortie, f'diasporas_{lg}.png')}" if ok else f"PNG raté ({err}) ; ouvre {h} et fais une capture")
        else:
            print(f"-> {h} (Chrome/Edge introuvable : ouvre-le et fais une capture d'écran {W_PAGE}x{H_PAGE})")


if __name__ == "__main__":
    sys.exit(main())
