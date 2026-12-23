#!/usr/bin/env python3
"""V3. France des sédentaires.

Carte choroplèthe par bassin de vie : part des natifs morts dans le même bassin de vie,
cohortes 1910-1930, décédés à 65 ans et plus. Palette séquentielle (un seul hue, du clair au foncé).

  py -3.12 src/V3_sedentaires_exiles.py
Sortie : sorties/V3_sedentaires/V3_sedentaires.html + CSV
"""
import json
import os
import sys

import numpy as np

from commun import config, chemin, connexion, sql_path, exiger, Chrono

PALETTE = [
    (0, "#f3ebe6"),   # presque blanc
    (0.15, "#f1d2bd"),
    (0.3, "#e9aa84"),
    (0.5, "#dd7e52"),
    (0.7, "#c05b30"),
    (0.85, "#953e1c"),
    (1.0, "#602511"),  # brun profond
]


def main():
    cfg = config()
    base = cfg["chemins"]["base"]
    src = os.path.join(base, "indic_bv.parquet")
    fond = os.path.join(base, "bv_contours.geojson")
    exiger(src, "src/50_indic_bv.py")
    exiger(fond, "src/51_fond_bv.py")
    out = chemin(cfg, "sorties", "V3_sedentaires")
    con = connexion(cfg)
    ch = Chrono("V3 : rétention par bassin de vie")
    indic = con.execute(f"SELECT bv, natifs, retention_pct, rayon_median_km, part_idf_pct, part_sud_pct FROM '{sql_path(src)}'").df()
    fc = json.load(open(fond, encoding="utf-8"))
    # jointure : chaque feature reçoit ses indicateurs
    by_bv = {str(r.bv): r for r in indic.itertuples()}
    gardees = []
    sans_indic = 0
    for f in fc["features"]:
        bv = f.get("id") or (f.get("properties") or {}).get("bv")
        r = by_bv.get(str(bv))
        if r is None:
            sans_indic += 1
            continue
        f["id"] = str(bv)
        f["properties"] = {"bv": str(bv), "lib_bv": (f.get("properties") or {}).get("lib_bv"),
                           "retention": float(r.retention_pct), "natifs": int(r.natifs),
                           "rayon": None if r.rayon_median_km != r.rayon_median_km else float(r.rayon_median_km)}
        gardees.append(f)
    fc["features"] = gardees
    print(f"{len(gardees):,} bassins de vie cartographiés ({sans_indic} sans indicateurs, filtrés par le seuil >= 200 natifs)")

    # bornes : percentiles pondérés par le nombre de natifs
    v = indic.retention_pct.values
    w = indic.natifs.values
    idx = np.argsort(v); vs = v[idx]; ws = w[idx]
    cs = np.cumsum(ws) / ws.sum()
    def pct(q): return float(vs[np.searchsorted(cs, q)])
    p5, p95 = pct(0.05), pct(0.95)
    med = pct(0.5)
    print(f"Rétention : 5e centile {p5:.1f} % ; médiane pondérée {med:.1f} % ; 95e centile {p95:.1f} %")

    tab = indic.sort_values("retention_pct", ascending=False).head(15).copy()
    tab.to_csv(os.path.join(out, "V3_bv.csv"), index=False)
    print("\n15 bassins de vie les plus sédentaires :")
    print(tab[["bv", "natifs", "retention_pct", "rayon_median_km", "part_idf_pct"]].to_string(index=False))

    graphe(fc, p5, p95, med, len(gardees), os.path.join(out, "V3_sedentaires.html"))
    ch.fin()


def graphe(fc, pmin, pmax, med, n, path):
    import plotly.graph_objects as go
    ids = [f["id"] for f in fc["features"]]
    vals = [f["properties"]["retention"] for f in fc["features"]]
    nat = [f["properties"]["natifs"] for f in fc["features"]]
    ray = [f["properties"]["rayon"] for f in fc["features"]]
    noms = []
    for f in fc["features"]:
        lib = (f["properties"].get("lib_bv") or "").strip()
        # lib_bv peut être vide ou égal au code -> on préfixe pour que ce soit lisible
        if not lib or lib == str(f["id"]):
            noms.append(f"Bassin de vie {f['id']}")
        else:
            noms.append(f"Bassin de vie de {lib}")
    hover = [
        (f"<b>{nm}</b><br>{v:.1f} % de rétention<br>{na:,} natifs"
         + (f"<br>rayon médian partants : {ry:.0f} km" if ry is not None else ""))
        for nm, v, na, ry in zip(noms, vals, nat, ray)]
    fig = go.Figure(go.Choropleth(
        geojson=fc, locations=ids, z=vals, zmin=pmin, zmax=pmax,
        colorscale=PALETTE,
        marker_line_width=0.2, marker_line_color="rgba(255,255,255,0.6)",
        colorbar=dict(title=dict(text="% de natifs<br>morts dans le<br>même bassin<br>de vie", side="right"),
                      tickformat=".0f", thickness=12, len=0.6, x=0.95),
        hovertemplate="%{text}<extra></extra>", text=hover))
    fig.update_geos(projection_type="mercator", visible=False,
                    lataxis_range=[41.2, 51.5], lonaxis_range=[-5.5, 10])
    fig.update_layout(template="simple_white", separators=", ",
        font=dict(family="system-ui, sans-serif", size=13, color="#191919"),
        margin=dict(l=0, r=0, t=90, b=0), height=820,
        title=dict(text=f"France des sédentaires<br><sup style='color:#666'>"
                        f"Part des natifs morts dans le même bassin de vie. Cohortes 1910-1930, décédés à 65 ans et plus. "
                        f"{n:,} bassins de vie, médiane {med:.0f} %.</sup>"))

    html = ["<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>V3 : France des sédentaires</title>",
            "<style>body{font-family:system-ui,sans-serif;max-width:1200px;margin:24px auto;padding:0 16px;color:#191919}"
            "p{color:#444;line-height:1.5}</style></head><body>",
            "<h1>France des sédentaires</h1>",
            f"<p>Pour chaque bassin de vie, la carte montre la <b>part des natifs des cohortes 1910-1930 qui sont "
            f"morts dans le même bassin de vie</b>. Le brun foncé signale les territoires les plus sédentaires, "
            f"le crème les plus émetteurs. Médiane nationale : <b>{med:.0f} %</b>. "
            f"La borne basse de la palette est au 5e centile ({pmin:.0f} %), la borne haute au 95e centile ({pmax:.0f} %), "
            f"pour que les contrastes se voient sans que les extrêmes écrasent le reste.</p>",
            fig.to_html(full_html=False, include_plotlyjs=True),
            "<p style='font-size:12px;color:#666'>Source : INSEE, fichier des personnes décédées 1970-2025 ; "
            "contours etalab 100 m fusionnés par bassin de vie 2022. Données dans V3_bv.csv (15 premiers bassins).</p>",
            "</body></html>"]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(html))
    print(f"-> {path}")


if __name__ == "__main__":
    main()
