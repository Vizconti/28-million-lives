#!/usr/bin/env python3
"""V1. Matrice et flux : commune de naissance -> commune de décès.

Tables (data/base, restent sur le PC) :
  od_com.parquet  commune de naissance × commune de décès × n
  od_bv.parquet   bassin de vie × bassin de vie × n
  od_dep.parquet  département × département × décennie de décès × n
  (+ vues od_com, od_bv, od_dep dans migrations.duckdb)

Une matrice 35 000 × 35 000 ne se regarde pas : la diagonale (on meurt près d'où l'on est né)
écrase tout (les flux animés sont dans V2_flux_anime.py). La page V1_matrice_flux.html montre donc ce qui reste quand on l'enlève :
  1) Le solde des bassins de vie : décès dans le BV / natifs du BV décédés en France.
     Où l'on vient mourir (retraite au soleil, villes nouvelles) contre ce qui se vide.
  2) Les diasporas (menu) : part des décès de chaque BV nés dans une région, un département, un DOM,
     en Algérie ou dans un pays (liste DIASPORAS ci-dessous, complétée par config.toml [v1.diasporas]). Échelle log.
  3) La matrice département × département « à distance égale » : rapport entre le flux observé
     et celui qu'on attendrait vu la taille des deux départements et la distance qui les sépare.
     Fait ressortir les affinités lointaines (Corse -> Bouches-du-Rhône, Bretagne -> Paris...).
  4) Le Sankey des régions, sans ceux qui meurent dans leur région de naissance.

  py -3.12 src/V1_matrice_flux.py
  py -3.12 src/V1_matrice_flux.py --sans-tables     # ne refait que la page (tables déjà là)
Sortie : sorties/V1_matrice_flux/V1_matrice_flux.html + CSV (cases >= seuil_diffusion)
"""
import argparse
import json
import math
import os

import numpy as np
import pandas as pd

from commun import config, chemin, connexion, sql_path, exiger, Chrono

IDF = ("75", "77", "78", "91", "92", "93", "94", "95")
REGIONS = [  # ordre nord-ouest -> sud-est, pour que les blocs de la matrice se lisent
    ("Île-de-France", IDF),
    ("Hauts-de-France", ("02", "59", "60", "62", "80")),
    ("Normandie", ("14", "27", "50", "61", "76")),
    ("Bretagne", ("22", "29", "35", "56")),
    ("Pays de la Loire", ("44", "49", "53", "72", "85")),
    ("Centre-Val de Loire", ("18", "28", "36", "37", "41", "45")),
    ("Grand Est", ("08", "10", "51", "52", "54", "55", "57", "67", "68", "88")),
    ("Bourgogne-Franche-Comté", ("21", "25", "39", "58", "70", "71", "89", "90")),
    ("Nouvelle-Aquitaine", ("16", "17", "19", "23", "24", "33", "40", "47", "64", "79", "86", "87")),
    ("Auvergne-Rhône-Alpes", ("01", "03", "07", "15", "26", "38", "42", "43", "63", "69", "73", "74")),
    ("Occitanie", ("09", "11", "12", "30", "31", "32", "34", "46", "48", "65", "66", "81", "82")),
    ("Provence-Alpes-Côte d'Azur", ("04", "05", "06", "13", "83", "84")),
    ("Corse", ("2A", "2B")),
]
REG = {d: r for r, ds in REGIONS for d in ds}
DEPS = [d for _, ds in REGIONS for d in ds]  # 96 départements métropolitains, ordonnés par région
NOMS_DEP = {
    "01": "Ain", "02": "Aisne", "03": "Allier", "04": "Alpes-de-Haute-Provence", "05": "Hautes-Alpes",
    "06": "Alpes-Maritimes", "07": "Ardèche", "08": "Ardennes", "09": "Ariège", "10": "Aube", "11": "Aude",
    "12": "Aveyron", "13": "Bouches-du-Rhône", "14": "Calvados", "15": "Cantal", "16": "Charente",
    "17": "Charente-Maritime", "18": "Cher", "19": "Corrèze", "2A": "Corse-du-Sud", "2B": "Haute-Corse",
    "21": "Côte-d'Or", "22": "Côtes-d'Armor", "23": "Creuse", "24": "Dordogne", "25": "Doubs", "26": "Drôme",
    "27": "Eure", "28": "Eure-et-Loir", "29": "Finistère", "30": "Gard", "31": "Haute-Garonne", "32": "Gers",
    "33": "Gironde", "34": "Hérault", "35": "Ille-et-Vilaine", "36": "Indre", "37": "Indre-et-Loire",
    "38": "Isère", "39": "Jura", "40": "Landes", "41": "Loir-et-Cher", "42": "Loire", "43": "Haute-Loire",
    "44": "Loire-Atlantique", "45": "Loiret", "46": "Lot", "47": "Lot-et-Garonne", "48": "Lozère",
    "49": "Maine-et-Loire", "50": "Manche", "51": "Marne", "52": "Haute-Marne", "53": "Mayenne",
    "54": "Meurthe-et-Moselle", "55": "Meuse", "56": "Morbihan", "57": "Moselle", "58": "Nièvre", "59": "Nord",
    "60": "Oise", "61": "Orne", "62": "Pas-de-Calais", "63": "Puy-de-Dôme", "64": "Pyrénées-Atlantiques",
    "65": "Hautes-Pyrénées", "66": "Pyrénées-Orientales", "67": "Bas-Rhin", "68": "Haut-Rhin", "69": "Rhône",
    "70": "Haute-Saône", "71": "Saône-et-Loire", "72": "Sarthe", "73": "Savoie", "74": "Haute-Savoie",
    "75": "Paris", "76": "Seine-Maritime", "77": "Seine-et-Marne", "78": "Yvelines", "79": "Deux-Sèvres",
    "80": "Somme", "81": "Tarn", "82": "Tarn-et-Garonne", "83": "Var", "84": "Vaucluse", "85": "Vendée",
    "86": "Vienne", "87": "Haute-Vienne", "88": "Vosges", "89": "Yonne", "90": "Territoire de Belfort",
    "91": "Essonne", "92": "Hauts-de-Seine", "93": "Seine-Saint-Denis", "94": "Val-de-Marne", "95": "Val-d'Oise"}

BLEU, ORANGE, TXT, TXT2 = "#257de0", "#f47230", "#191919", "#666"
# divergente : bleu (perd ses natifs) - gris - orange (reçoit) ; séquentielle : un seul ton, clair -> foncé
DIVERGENTE = [(0, "#0f3a6e"), (0.2, "#257de0"), (0.4, "#a9c9ee"), (0.5, "#e8e6e3"),
              (0.6, "#f5bf9c"), (0.8, "#f47230"), (1, "#8a3510")]
SEQ_ORANGE = [(0, "#f6f1ec"), (0.15, "#f6dcc7"), (0.35, "#f5b58a"), (0.6, "#f47230"), (0.85, "#b6470f"), (1, "#6e2606")]
SEQ_BLEU = [(0, "#f1f5fa"), (0.2, "#cfe0f5"), (0.45, "#7fb1ec"), (0.7, "#257de0"), (1, "#0f3a6e")]


def nb(v):
    return f"{int(round(v)):,}".replace(",", " ")


def pc(v, d=1):
    return f"{v:.{d}f} %".replace(".", ",")


# ---------------------------------------------------------------- tables
def tables(con, src, base, an_min):
    ch = Chrono("Tables origine-destination")
    filtre = f"annee_deces >= {an_min}"
    for nom, sel, grp in (
        ("od_com", "com_naiss, com_deces", "com_naiss, com_deces"),
        ("od_bv", "bv_naiss, bv_deces", "bv_naiss, bv_deces"),
        ("od_dep", "dep_naiss, dep_deces, (annee_deces // 10 * 10)::SMALLINT AS decennie_deces",
         "dep_naiss, dep_deces, decennie_deces"),
    ):
        dest = os.path.join(base, f"{nom}.parquet")
        con.execute(f"""COPY (SELECT {sel}, count(*)::INTEGER AS n FROM read_parquet('{sql_path(src)}')
                        WHERE {filtre} GROUP BY {grp} ORDER BY n DESC)
                        TO '{sql_path(dest)}' (FORMAT parquet, COMPRESSION zstd)""")
        con.execute(f"CREATE OR REPLACE VIEW {nom} AS SELECT * FROM read_parquet('{sql_path(dest)}')")
        k = con.execute(f"SELECT count(*), sum(n) FROM {nom}").fetchone()
        print(f"  {nom}: {k[0]:,} couples, {k[1]:,} décès -> {dest}")
    ch.fin()


# ---------------------------------------------------------------- 1-2. cartes par bassin de vie
# encarts des DOM, à gauche de la métropole :
# nom, boîte de reconnaissance (lon min, lon max, lat min, lat max), position de l'encart (lon, lat du centre), hauteur (degrés)
ENCARTS = [
    ("Guadeloupe", (-62.0, -60.9, 15.8, 16.6), (-8.4, 50.45), 0.9),
    ("Martinique", (-61.3, -60.7, 14.3, 15.0), (-8.4, 49.25), 0.9),
    ("La Réunion", (55.1, 56.0, -21.5, -20.8), (-8.4, 48.05), 0.8),
    ("Mayotte", (44.9, 45.4, -13.1, -12.5), (-8.4, 46.95), 0.8),
    ("Guyane", (-54.7, -51.5, 2.0, 5.9), (-8.4, 45.0), 1.9),
]
LON_CARTE = [-9.4, 9.8]   # cadre des cartes de bassins de vie, encarts compris


def fond_bv(path, tol):
    """Contours des BV simplifiés (la page reste légère) ; coordonnées arrondies.
    Les bassins de vie des DOM sont déplacés et mis à l'échelle en encarts à gauche de la métropole."""
    from shapely.geometry import shape, mapping
    from shapely import affinity
    fc = json.load(open(path, encoding="utf-8"))

    def arrondi(c):
        return [arrondi(x) for x in c] if isinstance(c[0], (list, tuple)) else [round(c[0], 4), round(c[1], 4)]

    def encart(g):
        x, y = g.centroid.x, g.centroid.y
        for k, (_, (x0, x1, y0, y1), _, _) in enumerate(ENCARTS):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return k
        return None

    geoms, par_dom = [], {}
    for f in fc["features"]:
        bv = str(f.get("id") or (f.get("properties") or {}).get("bv"))
        try:
            g = shape(f["geometry"])
        except Exception:
            continue
        if g.is_empty:
            continue
        k = encart(g)
        geoms.append([bv, (f.get("properties") or {}).get("lib_bv"), g, k])
        if k is not None:
            par_dom.setdefault(k, []).append(g)
    # une transformation par DOM : échelle commune à tous ses bassins, formes conservées à l'écran (Mercator)
    transfo = {}
    for k, gs in par_dom.items():
        _, _, (cx, cy), h = ENCARTS[k]
        x0 = min(g.bounds[0] for g in gs); y0 = min(g.bounds[1] for g in gs)
        x1 = max(g.bounds[2] for g in gs); y1 = max(g.bounds[3] for g in gs)
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        sx = math.cos(math.radians(my)) / math.cos(math.radians(cy))  # degré de longitude source -> cible
        e = min(h / max(y1 - y0, 1e-6), 1.6 / max((x1 - x0) * sx, 1e-6))
        transfo[k] = (mx, my, e * sx, e, cx, cy)
    feats = []
    for bv, lib, g, k in geoms:
        if k is not None:
            mx, my, ex, ey, cx, cy = transfo[k]
            g = affinity.affine_transform(g, [ex, 0, 0, ey, cx - ex * mx, cy - ey * my])
        g = g.simplify(tol, preserve_topology=True)
        if g.is_empty:
            continue
        m = mapping(g)
        feats.append({"type": "Feature", "id": bv, "properties": {"lib_bv": lib},
                      "geometry": {"type": m["type"], "coordinates": arrondi(m["coordinates"])}})
    if par_dom:
        print(f"Encarts outre-mer : {', '.join(ENCARTS[k][0] for k in sorted(par_dom))}")
    return {"type": "FeatureCollection", "features": feats, "encarts": sorted(par_dom)}


def cartes_bv(con, src, cfg, v1):
    seuil = cfg["analyse"]["seuil_diffusion"]
    an_min, nes_avant = v1["deces_de"], v1["solde_nes_avant"]
    # solde : nés en France (hors 99) des deux côtés ; cohortes anciennes pour limiter l'effet maternité
    solde = con.execute(f"""
        WITH d AS (SELECT bv_naiss, bv_deces, dep_naiss FROM read_parquet('{sql_path(src)}')
                   WHERE annee_deces >= {an_min} AND annee_naiss < {nes_avant}
                     AND bv_naiss IS NOT NULL AND bv_deces IS NOT NULL),
        nat AS (SELECT bv_naiss AS bv, count(*) natifs, count(*) FILTER (WHERE bv_deces = bv_naiss) restes FROM d GROUP BY 1),
        dec AS (SELECT bv_deces AS bv, count(*) deces FROM d GROUP BY 1),
        ori AS (SELECT bv_deces AS bv, dep_naiss, count(*) n,
                       row_number() OVER (PARTITION BY bv_deces ORDER BY count(*) DESC) rg
                FROM d WHERE bv_naiss <> bv_deces GROUP BY 1, 2)
        SELECT coalesce(nat.bv, dec.bv) bv, coalesce(natifs, 0) natifs, coalesce(restes, 0) restes,
               coalesce(deces, 0) deces,
               (SELECT string_agg(dep_naiss || ':' || n, ',' ORDER BY rg) FROM ori WHERE ori.bv = coalesce(nat.bv, dec.bv) AND rg <= 3) top_origines
        FROM nat FULL JOIN dec ON nat.bv = dec.bv""").df()
    solde = solde[(solde.natifs >= 200) | (solde.deces >= 200)].copy()
    solde["indice"] = solde.deces / solde.natifs.where(solde.natifs > 0)
    solde["log2"] = np.log2(solde.indice.clip(1 / 8, 8))
    print(f"Solde : {len(solde):,} BV ; indice décès/natifs médian {solde.indice.median():.2f}")

    # diasporas : décès par bassin de vie × département de naissance (régions et départements s'en déduisent),
    # plus les groupes définis par une condition SQL (pays, Algérie française...)
    groupes = dict(DIASPORAS)
    groupes.update(v1.get("diasporas", {}))
    expr = ", ".join(f"count(*) FILTER (WHERE {cond}) AS g{i}" for i, cond in enumerate(groupes.values()))
    dia = con.execute(f"""SELECT bv_deces AS bv, count(*) AS deces, {expr}
        FROM read_parquet('{sql_path(src)}') WHERE annee_deces >= {an_min} AND bv_deces IS NOT NULL
        GROUP BY 1""").df()
    pardep = con.execute(f"""SELECT bv_deces AS bv, dep_naiss AS dep, count(*) AS n
        FROM read_parquet('{sql_path(src)}') WHERE annee_deces >= {an_min} AND bv_deces IS NOT NULL AND dep_naiss IS NOT NULL
        GROUP BY 1, 2""").df().pivot_table(index="bv", columns="dep", values="n", aggfunc="sum", fill_value=0)
    return solde, dia, list(groupes), pardep, seuil


# entrées du menu définies par une condition SQL ; « Catégorie · libellé ». Régions, départements et DOM sont générés.
DIASPORAS = {
    "Algérie · Algérie française (nés avant 1963)": "annee_naiss < 1963 AND (com_naiss_hist = '99352' OR upper(coalesce(pays_naiss,'')) LIKE 'ALG%' OR (statut_naiss = 'inconnu' AND left(com_naiss_hist, 2) IN ('91','92','93','94')))",
    "Algérie · Algérie (nés à partir de 1963)": "annee_naiss >= 1963 AND (com_naiss_hist = '99352' OR upper(coalesce(pays_naiss,'')) LIKE 'ALG%')",
    "Pays · Maroc": "com_naiss_hist = '99350' OR upper(coalesce(pays_naiss,'')) LIKE 'MAROC%'",
    "Pays · Tunisie": "com_naiss_hist = '99351' OR upper(coalesce(pays_naiss,'')) LIKE 'TUNISIE%'",
    "Pays · Italie": "com_naiss_hist = '99127' OR upper(coalesce(pays_naiss,'')) LIKE 'ITALIE%'",
    "Pays · Espagne": "com_naiss_hist = '99134' OR upper(coalesce(pays_naiss,'')) LIKE 'ESPAGNE%'",
    "Pays · Portugal": "com_naiss_hist = '99139' OR upper(coalesce(pays_naiss,'')) LIKE 'PORTUGAL%'",
    "Pays · Pologne": "com_naiss_hist = '99122' OR upper(coalesce(pays_naiss,'')) LIKE 'POLOGNE%'",
    "Pays · Belgique": "com_naiss_hist = '99131' OR upper(coalesce(pays_naiss,'')) LIKE 'BELGIQUE%'",
    "Pays · Allemagne": "com_naiss_hist = '99109' OR upper(coalesce(pays_naiss,'')) LIKE 'ALLEMAGNE%'",
    "Pays · Suisse": "com_naiss_hist = '99140' OR upper(coalesce(pays_naiss,'')) LIKE 'SUISSE%'",
    "Pays · Royaume-Uni": "com_naiss_hist = '99132' OR upper(coalesce(pays_naiss,'')) LIKE 'ROYAUME%'",
    "Pays · Turquie": "com_naiss_hist = '99208' OR upper(coalesce(pays_naiss,'')) LIKE 'TURQUIE%'",
    "Pays · Viêt Nam, Laos, Cambodge": "com_naiss_hist IN ('99243','99241','99234') OR regexp_matches(upper(coalesce(pays_naiss,'')), '^(VIET|LAOS|CAMBODGE)')",
    "Pays · Afrique subsaharienne (15 pays)": "com_naiss_hist IN ('99341','99335','99326','99322','99336','99328','99324','99312','99330','99331','99333','99337','99327','99345','99344')",
    "Pays · Tous les nés à l'étranger": "com_naiss_hist LIKE '99%'",
    "Autre · Paris intra-muros": "dep_naiss = '75'",
    "Autre · Massif central": "dep_naiss IN ('03','12','15','19','23','43','48','63','87')",
}
NOMS_DOM = {"971": "Guadeloupe", "972": "Martinique", "973": "Guyane", "974": "La Réunion", "976": "Mayotte"}


def donnees_diasporas(ids, d, pardep, groupes):
    """Comptes par bassin de vie (alignés sur ids) pour chaque entrée du menu ; la page calcule parts et couleurs."""
    pd_ = pardep.reindex(ids).fillna(0)

    def col(deps):
        deps = [x for x in deps if x in pd_.columns]
        return pd_[deps].sum(axis=1).astype(int).tolist() if deps else [0] * len(ids)

    menu = []
    for r, ds in REGIONS:
        menu.append(("Régions", r, f"Natifs de la région {r}", col(ds)))
    for dep in sorted(DEPS):
        menu.append(("Départements", f"{dep} {NOMS_DEP[dep]}", f"Natifs du département {NOMS_DEP[dep]} ({dep})", col([dep])))
    doms = [c for c in pd_.columns if str(c).startswith("97")]
    menu.append(("Outre-mer", "Tous les DOM", "Natifs des DOM", col(doms)))
    menu.append(("Outre-mer", "Antilles", "Natifs des Antilles", col(["971", "972"])))
    for c, nm in NOMS_DOM.items():
        menu.append(("Outre-mer", nm, f"Natifs de {nm}", col([c])))
    for i, g in enumerate(groupes):
        cat, lib = g.split(" · ", 1) if " · " in g else ("Autre", g)
        menu.append((cat, lib, f"Nés : {lib}" if cat != "Pays" else f"Nés en {lib}" if not lib.startswith("Tous") else lib,
                     d[f"g{i}"].fillna(0).astype(int).tolist()))
    return [{"cat": c, "l": l, "t": t, "n": n} for c, l, t, n in menu]


def figure_cartes(fc, solde, dia, groupes, pardep, seuil, v1):
    import plotly.graph_objects as go
    libs = {f["id"]: (f["properties"].get("lib_bv") or f["id"]) for f in fc["features"]}
    ids = [f["id"] for f in fc["features"]]
    s = solde.set_index("bv").reindex(ids)
    d = dia.set_index("bv").reindex(ids)

    def orig(t):
        if not isinstance(t, str):
            return ""
        out = []
        for x in t.split(","):
            dep, n = x.split(":")
            if int(n) >= seuil:
                out.append(f"{NOMS_DEP.get(dep, 'Étranger' if dep == '99' else dep)} ({nb(int(n))})")
        return "<br>venus surtout de : " + ", ".join(out) if out else ""

    txt_solde = [
        (f"<b>{libs[b]}</b><br>{nb(r.deces)} décès de natifs d'avant {v1['solde_nes_avant']}"
         f"<br>{nb(r.natifs)} natifs décédés en France<br>indice {r.indice:.2f}".replace(".", ",") + orig(r.top_origines))
        if r.natifs == r.natifs and r.natifs > 0 else f"<b>{libs[b]}</b><br>effectif trop faible"
        for b, r in s.iterrows()]
    z_solde = [None if v != v else round(float(v), 3) for v in s.log2]
    titre0 = f"Où l'on vient mourir : décès / natifs par bassin de vie (nés avant {v1['solde_nes_avant']})"
    fig = go.Figure(go.Choropleth(geojson=fc, locations=ids, z=z_solde, text=txt_solde, zmin=-2, zmax=2, colorscale=DIVERGENTE,
                                  colorbar=dict(title=dict(text="décès / natifs", side="right"), tickvals=[-2, -1, 0, 1, 2],
                                                ticktext=["÷4", "÷2", "=", "×2", "×4"], thickness=12, len=0.7, x=0.97),
                                  marker_line_width=0.15, marker_line_color="rgba(255,255,255,0.7)",
                                  hovertemplate="%{text}<extra></extra>"))
    for k in fc.get("encarts", []):  # noms des encarts
        nom, _, (cx, cy), h = ENCARTS[k]
        fig.add_trace(go.Scattergeo(lon=[cx], lat=[cy - h / 2 - 0.12], text=[nom], mode="text", hoverinfo="skip",
                                    textfont=dict(size=10, color=TXT2), showlegend=False))
    fig.update_geos(projection_type="mercator", visible=False, lataxis_range=[41.2, 51.3], lonaxis_range=LON_CARTE)
    fig.update_layout(template="simple_white", separators=", ", height=680,
                      font=dict(family="system-ui, sans-serif", size=13, color=TXT),
                      margin=dict(l=0, r=0, t=40, b=0), title=dict(text=titre0, x=0.01, y=0.985, font=dict(size=15)))
    data = {"seuil": seuil, "libs": [libs[b] for b in ids], "deces": d.deces.fillna(0).astype(int).tolist(),
            "solde": {"z": z_solde, "text": txt_solde, "titre": titre0},
            "menu": donnees_diasporas(ids, d, pardep, groupes), "echelle": SEQ_ORANGE, "divergente": DIVERGENTE}
    return fig, data


# la page recalcule la carte choisie dans le menu (parts, échelle log, bulles) : le HTML reste léger
SCRIPT_MENU = r"""
const MB=/*MENU*/null;const RS=(gd,o)=>Plotly.restyle(gd,o,[0]);
(function(){const sel=document.getElementById('menu-bv');
 const cats=[...new Set(MB.menu.map(m=>m.cat))];let h='<option value="-1">Solde : où l’on vient mourir</option>';
 for(const c of cats){h+='<optgroup label="'+c+'">';MB.menu.forEach((m,i)=>{if(m.cat===c)h+='<option value="'+i+'">'+m.l+'</option>'});h+='</optgroup>'}
 sel.innerHTML=h;
 const pc=(v,d)=>v.toLocaleString('fr-FR',{minimumFractionDigits:d,maximumFractionDigits:d})+' %';
 const nb=v=>Math.round(v).toLocaleString('fr-FR');
 const TICKS=[0.03,0.1,0.3,1,3,10,30,100];
 sel.onchange=function(){const gd=window.gdBV,k=+sel.value;
  if(k<0){RS(gd,{z:[MB.solde.z],text:[MB.solde.text],zmin:-2,zmax:2,colorscale:[MB.divergente],
    'colorbar.tickvals':[[-2,-1,0,1,2]],'colorbar.ticktext':[['÷4','÷2','=','×2','×4']],'colorbar.title.text':'décès / natifs'});
   Plotly.relayout(gd,{'title.text':MB.solde.titre});return}
  const m=MB.menu[k],D=MB.deces,S=MB.seuil,nombre=document.getElementById('mesure-bv').value==='n';let tot=0,totd=0;
  if(nombre){m.n.forEach((n,i)=>{tot+=n;totd+=D[i]});
   const v=m.n.filter(n=>n>=S).sort((a,b)=>a-b),hi=v.length?v[Math.min(v.length-1,Math.floor(0.995*v.length))]:100;
   const zmax=Math.log10(Math.max(hi,S*10)),zmin=Math.log10(S);
   const z=m.n.map(n=>n>=S?Math.max(Math.log10(n),zmin):zmin);
   const txt=m.n.map((n,i)=>'<b>'+MB.libs[i]+'</b><br>'+m.l+' : '+(n>=S?nb(n)+' décès ('+pc(D[i]>0?100*n/D[i]:0,1)+' des décès du bassin)':'moins de '+S+' décès'));
   const tv=[10,30,100,300,1000,3000,10000,30000,100000,300000,1000000].filter(t=>Math.log10(t)>=zmin-1e-9&&Math.log10(t)<=zmax+1e-9);
   RS(gd,{z:[z],text:[txt],zmin:zmin,zmax:zmax,colorscale:[MB.echelle],'colorbar.tickvals':[tv.map(Math.log10)],
    'colorbar.ticktext':[tv.map(nb)],'colorbar.title.text':'décès<br>(échelle log)'});
   Plotly.relayout(gd,{'title.text':m.t+' : nombre de décès par bassin de vie ('+nb(tot)+' en tout)'});return}
  const part=m.n.map((n,i)=>{tot+=n;totd+=D[i];return D[i]>0?100*n/D[i]:0});
  const forts=part.filter((p,i)=>m.n[i]>=S&&D[i]>=200).sort((a,b)=>a-b);
  const p995=forts.length?forts[Math.min(forts.length-1,Math.floor(0.995*forts.length))]:100;
  const zmax=Math.log10(Math.max(p995,1)),zmin=Math.max(zmax-3,Math.log10(0.03));
  const z=part.map((p,i)=>m.n[i]>=S?Math.max(Math.log10(Math.max(p,1e-9)),zmin):zmin);
  const txt=part.map((p,i)=>'<b>'+MB.libs[i]+'</b><br>'+m.l+' : '+(m.n[i]>=S?pc(p,1)+' des décès ('+nb(m.n[i])+' sur '+nb(D[i])+')':'moins de '+S+' décès'));
  const tv=TICKS.filter(t=>Math.log10(t)>=zmin-1e-9&&Math.log10(t)<=zmax+1e-9);
  RS(gd,{z:[z],text:[txt],zmin:zmin,zmax:zmax,colorscale:[MB.echelle],'colorbar.tickvals':[tv.map(Math.log10)],
   'colorbar.ticktext':[tv.map(t=>pc(t,t>=1?0:(t>=0.1?1:2)))],'colorbar.title.text':'% des décès<br>(échelle log)'});
  Plotly.relayout(gd,{'title.text':m.t+' : part des décès de chaque bassin de vie (moyenne France '+pc(100*tot/Math.max(totd,1),2)+', '+nb(tot)+' décès)'})};
document.getElementById('mesure-bv').onchange=sel.onchange;
})();
"""


# ---------------------------------------------------------------- centres des départements
def centres_dep(con, base):
    p = os.path.join(base, "passage_cog.csv")
    c = con.execute(f"""SELECT dep, avg(TRY_CAST(lat AS DOUBLE)) lat, avg(TRY_CAST(lon AS DOUBLE)) lon
        FROM (SELECT DISTINCT code_2026, dep, lat, lon FROM read_csv('{sql_path(p)}', all_varchar=true))
        WHERE lat IS NOT NULL GROUP BY 1""").df().set_index("dep")
    if "75" in c.index:
        c.loc["IDF"] = c.loc["75"]  # l'Île-de-France est un seul nœud, placé sur Paris
    return c


def dist_km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


# ---------------------------------------------------------------- 4. matrice à distance égale
def matrice(con, centres, seuil, nb_classes=25, iters=60):
    od = con.execute(f"""SELECT dep_naiss o, dep_deces d, sum(n)::BIGINT n FROM od_dep
        WHERE dep_naiss IN {tuple(DEPS)} AND dep_deces IN {tuple(DEPS)} GROUP BY 1, 2""").df()
    deps = [d for d in DEPS if d in centres.index]
    ix = {d: i for i, d in enumerate(deps)}
    k = len(deps)
    N = np.zeros((k, k))
    for r in od.itertuples():
        if r.o in ix and r.d in ix:
            N[ix[r.o], ix[r.d]] = r.n
    D = np.array([[dist_km(centres.loc[a], centres.loc[b]) for b in deps] for a in deps])
    hors = ~np.eye(k, dtype=bool)
    # attendu = a_i × b_j × f(classe de distance), ajusté hors diagonale (IPF sur trois marges)
    q = np.quantile(D[hors], np.linspace(0, 1, nb_classes + 1)[1:-1])
    C = np.digitize(D, q)
    a, b, f = np.ones(k), np.ones(k), np.ones(nb_classes)
    Nh = np.where(hors, N, 0)
    lig, col = Nh.sum(1), Nh.sum(0)
    cls = np.bincount(C[hors], weights=N[hors], minlength=nb_classes)
    for _ in range(iters):
        E = np.outer(a, b) * f[C] * hors
        a *= np.divide(lig, E.sum(1), out=np.ones(k), where=E.sum(1) > 0)
        E = np.outer(a, b) * f[C] * hors
        b *= np.divide(col, E.sum(0), out=np.ones(k), where=E.sum(0) > 0)
        E = np.outer(a, b) * f[C] * hors
        ec = np.bincount(C[hors], weights=E[hors], minlength=nb_classes)
        f *= np.divide(cls, ec, out=np.ones(nb_classes), where=ec > 0)
    E = np.outer(a, b) * f[C]
    R = np.where(hors & (N >= seuil) & (E > 0), N / np.where(E > 0, E, 1), np.nan)
    part = 100 * N / N.sum(1, keepdims=True).clip(1)
    long = pd.DataFrame([(deps[i], deps[j], int(N[i, j]), E[i, j], R[i, j], D[i, j])
                         for i in range(k) for j in range(k) if i != j and N[i, j] >= seuil],
                        columns=["dep_naiss", "dep_deces", "n", "attendu", "rapport", "km"])
    return deps, N, E, R, part, D, long


def figure_matrice(deps, N, R, part, D, seuil):
    import plotly.graph_objects as go
    lab = [f"{d} {NOMS_DEP.get(d, d)}" for d in deps]
    k = len(deps)
    hov = [[(f"Nés : {lab[i]}<br>Morts : {lab[j]}<br>{nb(N[i, j])} décès ({pc(part[i, j], 2)} des natifs)"
             + (f"<br>{R[i, j]:.1f} fois l'attendu à distance égale".replace(".", ",") if R[i, j] == R[i, j] else "")
             + f"<br>{D[i, j]:.0f} km") if N[i, j] >= seuil else f"{lab[i]} → {lab[j]}<br>moins de {seuil} décès"
            for j in range(k)] for i in range(k)]
    zr = np.log2(np.clip(R, 1 / 16, 16))
    zp = np.where(N >= seuil, np.log10(np.clip(part, 0.001, 100)), np.nan)
    fig = go.Figure(go.Heatmap(z=zr, x=lab, y=lab, text=hov, hovertemplate="%{text}<extra></extra>",
                               colorscale=DIVERGENTE, zmin=-4, zmax=4, xgap=0, ygap=0,
                               colorbar=dict(title=dict(text="observé /<br>attendu", side="right"),
                                             tickvals=[-4, -2, 0, 2, 4], ticktext=["÷16", "÷4", "=", "×4", "×16"],
                                             thickness=12, len=0.5)))
    # séparateurs de régions
    pos, i0 = [], 0
    for r, ds in REGIONS:
        n = sum(d in deps for d in ds)
        if n:
            pos.append((r, i0, i0 + n - 1))
            i0 += n
    for _, lo, hi in pos[1:]:
        for kk in ("x", "y"):
            fig.add_shape(type="line", xref="x" if kk == "x" else "paper", yref="paper" if kk == "x" else "y",
                          x0=lo - 0.5 if kk == "x" else 0, x1=lo - 0.5 if kk == "x" else 1,
                          y0=0 if kk == "x" else lo - 0.5, y1=1 if kk == "x" else lo - 0.5,
                          line=dict(color="rgba(0,0,0,0.35)", width=0.7))
    boutons = [
        dict(label="À distance égale (observé / attendu)", method="restyle",
             args=[{"z": [zr], "colorscale": [DIVERGENTE], "zmin": -4, "zmax": 4,
                    "colorbar.tickvals": [[-4, -2, 0, 2, 4]], "colorbar.ticktext": [["÷16", "÷4", "=", "×4", "×16"]],
                    "colorbar.title.text": "observé /<br>attendu"}]),
        dict(label="Part des natifs (brut, diagonale comprise)", method="restyle",
             args=[{"z": [zp], "colorscale": [SEQ_BLEU], "zmin": -2, "zmax": 2,
                    "colorbar.tickvals": [[-2, -1, 0, 1, 2]], "colorbar.ticktext": [["0,01 %", "0,1 %", "1 %", "10 %", "100 %"]],
                    "colorbar.title.text": "% des natifs"}]),
    ]
    fig.update_layout(template="simple_white", height=1000, width=1060, separators=", ",
                      font=dict(family="system-ui, sans-serif", size=12, color=TXT),
                      margin=dict(l=170, r=30, t=110, b=150),
                      title=dict(text="Département de naissance (lignes) × département de décès (colonnes)", y=0.97),
                      xaxis=dict(tickangle=-90, tickfont=dict(size=7), side="bottom", showgrid=False, title="Département de décès"),
                      yaxis=dict(autorange="reversed", tickfont=dict(size=7), showgrid=False, title="Département de naissance"),
                      updatemenus=[dict(type="buttons", direction="right", x=0, xanchor="left", y=1.07, yanchor="top",
                                        buttons=boutons, bgcolor="#f4f4f4")])
    return fig


# ---------------------------------------------------------------- 5. Sankey des régions
def figure_sankey(con, seuil, liens_max=40):
    import plotly.graph_objects as go
    cas = " ".join(f"WHEN {{c}} IN {tuple(ds)} THEN '{r.replace("'", "''")}'" for r, ds in REGIONS)
    od = con.execute(f"""SELECT CASE {cas.format(c='dep_naiss')} END o, CASE {cas.format(c='dep_deces')} END d, sum(n)::BIGINT n
        FROM od_dep WHERE dep_naiss IN {tuple(DEPS)} AND dep_deces IN {tuple(DEPS)} GROUP BY 1, 2""").df()
    tot = od.n.sum()
    rest = od[od.o == od.d].n.sum()
    od = od[(od.o != od.d) & (od.n >= seuil)]
    bouge = od.n.sum()
    od = od.sort_values("n", ascending=False).head(liens_max)  # au-delà, c'est un plat de spaghettis
    part_tracee = 100 * od.n.sum() / bouge if bouge else 0
    regs = [r for r, _ in REGIONS]
    gauche = {r: i for i, r in enumerate(regs)}
    droite = {r: i + len(regs) for i, r in enumerate(regs)}
    cat = ["#257de0", "#f47230", "#2a9d8f", "#8e6bbf", "#d1495b", "#6c8f3a", "#c9a227",
           "#4f6d7a", "#b5651d", "#3a86ff", "#9c6644", "#e07a5f", "#5c677d"]
    col = {r: cat[i % len(cat)] for i, r in enumerate(regs)}

    def rgba(h, a):
        return f"rgba({int(h[1:3], 16)},{int(h[3:5], 16)},{int(h[5:7], 16)},{a})"

    fig = go.Figure(go.Sankey(
        arrangement="snap", valueformat=",.0f",
        node=dict(label=regs + regs, pad=10, thickness=14, color=[col[r] for r in regs] * 2,
                  hovertemplate="%{label}<br>%{value:,.0f} décès<extra></extra>"),
        link=dict(source=[gauche[o] for o in od.o], target=[droite[d] for d in od.d], value=od.n,
                  color=[rgba(col[o], 0.35) for o in od.o],
                  hovertemplate="%{source.label} → %{target.label}<br>%{value:,.0f} décès<extra></extra>")))
    fig.update_layout(template="simple_white", height=760, separators=", ",
                      font=dict(family="system-ui, sans-serif", size=12, color=TXT), margin=dict(l=10, r=10, t=80, b=20),
                      title=dict(text=f"Ceux qui ont changé de région : {nb(tot - rest)} décès sur {nb(tot)} ({pc(100 * (tot - rest) / tot)})<br>"
                                      f"<sup style='color:{TXT2}'>Région de naissance à gauche, région de décès à droite. "
                                      f"Les {nb(rest)} morts dans leur région de naissance sont retirés ; les {len(od)} plus gros courants "
                                      f"(sur 156 possibles) font {pc(part_tracee, 0)} des changements de région.</sup>"))
    return fig


# ---------------------------------------------------------------- page
# plotly n'a pas de zoom minimal pour les cartes : on revient à l'échelle 1 (France entière) si on dézoome plus loin
BLOQUE_DEZOOM = """(function(){const gd=document.getElementById('{plot_id}');
 const c0=Object.assign({},gd._fullLayout.geo.center);let enCours=false;
 gd.on('plotly_relayout',function(e){if(enCours)return;const s=e['geo.projection.scale'];
  if(s!==undefined&&s<1){enCours=true;Plotly.relayout(gd,{'geo.projection.scale':1,'geo.center.lon':c0.lon,'geo.center.lat':c0.lat})
   .then(function(){enCours=false})}});})();"""
def tableau(df, cols, titres):
    h = "<table><tr>" + "".join(f"<th>{t}</th>" for t in titres) + "</tr>"
    for r in df.itertuples():
        h += "<tr>" + "".join(f"<td>{getattr(r, c)}</td>" for c in cols) + "</tr>"
    return h + "</table>"


def main():
    cfg = config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--sans-tables", action="store_true", help="réutilise od_*.parquet déjà calculés")
    a = ap.parse_args()
    v1 = cfg.get("v1", {})
    v1.setdefault("deces_de", 1972)
    v1.setdefault("solde_nes_avant", 1940)
    v1.setdefault("distance_min_km", 150)
    v1.setdefault("simplification", 0.004)
    v1.setdefault("diasporas", {})
    seuil = cfg["analyse"]["seuil_diffusion"]
    base = cfg["chemins"]["base"]
    src = os.path.join(base, "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", "V1_matrice_flux")
    con = connexion(cfg)
    if a.sans_tables:
        for nom in ("od_com", "od_bv", "od_dep"):
            p = os.path.join(base, f"{nom}.parquet")
            exiger(p, "src/V1_matrice_flux.py (sans --sans-tables)")
            con.execute(f"CREATE OR REPLACE VIEW {nom} AS SELECT * FROM read_parquet('{sql_path(p)}')")
    else:
        tables(con, src, base, v1["deces_de"])

    ch = Chrono("V1 : cartes par bassin de vie")
    fond = os.path.join(base, "bv_contours.geojson")
    fig_bv = None
    if os.path.exists(fond):
        solde, dia, groupes, pardep, _ = cartes_bv(con, src, cfg, v1)
        fc = fond_bv(fond, v1["simplification"])
        fig_bv, menu_bv = figure_cartes(fc, solde, dia, groupes, pardep, seuil, v1)
        s = solde[solde.natifs >= 500].copy()
        s["lib_bv"] = s.bv.map({f["id"]: f["properties"].get("lib_bv") for f in fc["features"]})
        cols = ["bv", "lib_bv", "natifs", "restes", "deces", "indice"]
        s.sort_values("indice", ascending=False)[cols].round(3).to_csv(os.path.join(out, "V1_solde_bv.csv"), index=False)
        top_g = s.sort_values("indice", ascending=False).head(12)
        top_p = s.sort_values("indice").head(12)
    else:
        print("bv_contours.geojson absent (lance src/51_fond_bv.py) : cartes par bassin de vie ignorées")
    ch.fin()

    ch = Chrono("V1 : matrice et Sankey")
    centres = centres_dep(con, base)
    deps, N, E, R, part, D, long = matrice(con, centres, seuil)
    long.round(3).to_csv(os.path.join(out, "V1_matrice_dep.csv"), index=False)
    fig_mat = figure_matrice(deps, N, R, part, D, seuil)
    lointaines = long[(long.km >= 300) & (long.n >= 20 * seuil)].sort_values("rapport", ascending=False).head(20).copy()
    fig_sk = figure_sankey(con, seuil)
    ch.fin()

    # repères globaux
    r = con.execute(f"""SELECT count(*), count(*) FILTER (WHERE meme_com), count(*) FILTER (WHERE meme_bv),
        count(*) FILTER (WHERE meme_dep), count(*) FILTER (WHERE com_deces LIKE '99%')
        FROM read_parquet('{sql_path(src)}') WHERE annee_deces >= {v1['deces_de']} AND NOT coalesce(ne_etranger, true)
          AND com_naiss IS NOT NULL""").fetchone()
    print(f"Nés en France : {r[0]:,} ; même commune {100 * r[1] / r[0]:.1f} %, même BV {100 * r[2] / r[0]:.1f} %, "
          f"même département {100 * r[3] / r[0]:.1f} %")

    nomd = lambda d: f"{NOMS_DEP.get(d, d)} ({d})"
    if len(lointaines):
        lointaines["naissance"] = lointaines.dep_naiss.map(nomd)
        lointaines["deces"] = lointaines.dep_deces.map(nomd)
        lointaines["n_"] = lointaines.n.map(nb)
        lointaines["r_"] = lointaines.rapport.map(lambda v: f"× {v:.1f}".replace(".", ","))
        lointaines["km_"] = lointaines.km.map(lambda v: f"{v:.0f} km")
    css = ("body{font-family:system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#191919}"
           "p,li{color:#444;line-height:1.5}h2{margin-top:48px}table{border-collapse:collapse;margin:12px 0;font-size:13px}"
           "th,td{padding:4px 10px;text-align:left;border-bottom:1px solid #eee}th{color:#666;font-weight:600}"
           ".cols{display:flex;gap:32px;flex-wrap:wrap}")
    html = ["<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>V1 : Migrations de vie</title>",
            f"<style>{css}</style></head><body>",
            "<h1>Migrations de vie : d'où l'on naît, où l'on meurt</h1>",
            f"<p>{nb(r[0])} personnes nées en France et décédées entre {v1['deces_de']} et 2025. "
            f"<b>{pc(100 * r[1] / r[0])}</b> meurent dans leur commune de naissance, <b>{pc(100 * r[2] / r[0])}</b> "
            f"dans leur bassin de vie, <b>{pc(100 * r[3] / r[0])}</b> dans leur département. La matrice brute est "
            "donc une diagonale épaisse ; tout l'intérêt est dans ce qui s'en écarte. Les vues qui suivent retirent "
            "la diagonale de trois façons différentes ; l'animation des flux est dans V2_flux_anime.html.</p>"]
    plotly_inclus = False

    def fig_html(f, extra=""):
        nonlocal plotly_inclus
        s = f.to_html(full_html=False, include_plotlyjs=not plotly_inclus, config={"displaylogo": False},
                      post_script=(BLOQUE_DEZOOM + extra) if f.layout.geo.projection.type else None)
        plotly_inclus = True
        return s

    if fig_bv is not None:
        html += ["<h2>1. Où l'on vient mourir, et d'où l'on vient</h2>",
                 f"<p><b>Solde</b> : pour chaque bassin de vie, le nombre de décès qui s'y produisent rapporté au nombre de "
                 f"ses natifs décédés en France (nés en France avant {v1['solde_nes_avant']}, pour limiter l'effet des "
                 "maternités qui fait naître tout le monde en ville après-guerre). Orange : le bassin reçoit plus de morts "
                 "qu'il n'a produit de natifs (retraite, croissance, hôpitaux) ; bleu : il s'est vidé. Le menu "
                 "affiche les <b>diasporas</b> : la part des décès du bassin nés dans une région, un département, un DOM, "
                 "en Algérie ou dans un pays d'immigration ancienne (échelle logarithmique, pour voir à la fois le pays "
                 "d'origine et la diaspora). Le second menu passe du pourcentage au nombre : le pourcentage montre où la "
                 "diaspora pèse localement (une petite ville du Var où 8 % des morts sont nés en Corse), le nombre montre où "
                 "elle est la plus nombreuse (et favorise mécaniquement les grandes villes).</p>",
                 "<p><select id='menu-bv' style='font:inherit;font-size:14px;padding:6px 8px;min-width:340px'></select> "
                 "<select id='mesure-bv' style='font:inherit;font-size:14px;padding:6px 8px'><option value='p'>en % des décès du bassin</option>"
                 "<option value='n'>en nombre de décès</option></select></p>",
                 fig_html(fig_bv, "window.gdBV=document.getElementById('{plot_id}');"),
                 "<script>" + SCRIPT_MENU.replace("/*MENU*/null", json.dumps(menu_bv, ensure_ascii=False, separators=(",", ":"))) + "</script>",
                 "<div class='cols'><div><b>Reçoivent le plus</b>" +
                 tableau(top_g.assign(i=top_g.indice.map(lambda v: f"× {v:.2f}".replace(".", ",")), d=top_g.deces.map(nb)),
                         ["lib_bv", "d", "i"], ["Bassin de vie", "Décès", "Décès / natifs"]) +
                 "</div><div><b>Se vident le plus</b>" +
                 tableau(top_p.assign(i=top_p.indice.map(lambda v: f"× {v:.2f}".replace(".", ",")), d=top_p.natifs.map(nb)),
                         ["lib_bv", "d", "i"], ["Bassin de vie", "Natifs", "Décès / natifs"]) + "</div></div>"]
    html += [             "<h2>2. La matrice, à distance égale</h2>",
             "<p>96 × 96 départements, rangés par région. Chaque case compare le nombre de natifs de la ligne morts dans "
             "la colonne à ce qu'on attendrait <b>vu la taille des deux départements et la distance entre eux</b> "
             "(modèle gravitaire ajusté hors diagonale). Orange : affinité ; bleu : évitement. Les blocs le long de la "
             "diagonale sont les régions ; les taches orange isolées sont les liens lointains. Le second bouton montre "
             f"la matrice brute (part des natifs), où la diagonale écrase tout. Cases de moins de {seuil} décès masquées.</p>",
             fig_html(fig_mat)]
    if len(lointaines):
        html += ["<p><b>Les 20 affinités lointaines les plus fortes</b> (plus de 300 km, au moins "
                 f"{nb(20 * seuil)} décès) :</p>",
                 tableau(lointaines, ["naissance", "deces", "n_", "r_", "km_"],
                         ["Nés dans", "Morts dans", "Décès", "Observé / attendu", "Distance"])]
    html += ["<h2>3. Ceux qui ont changé de région</h2>", fig_html(fig_sk),
             "<p style='font-size:12px;color:#666'>Source : INSEE, fichier des personnes décédées 1970-2025 ; COG 2026 ; "
             "bassins de vie 2022 ; contours etalab. Lieu de décès = commune où l'acte est dressé (souvent l'hôpital). "
             "Données : V1_solde_bv.csv, V1_matrice_dep.csv ; tables complètes od_*.parquet dans "
             "data/base (à ne pas diffuser telles quelles).</p></body></html>"]
    dest = os.path.join(out, "V1_matrice_flux.html")
    with open(dest, "w", encoding="utf-8") as f:
        f.write("\n".join(html))
    print(f"-> {dest} ({os.path.getsize(dest) // 1024:,} Ko)")


if __name__ == "__main__":
    main()
