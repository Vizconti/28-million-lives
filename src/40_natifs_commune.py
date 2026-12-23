#!/usr/bin/env python3
"""Où meurent les natifs d'une commune ? (reprise du test 2000-2009, sur toute la base)

  py -3.12 src/40_natifs_commune.py                       # commune de config.toml (75112)
  py -3.12 src/40_natifs_commune.py --origine 69381 --deces-de 2000 --deces-a 2009
Sorties : sorties/natifs_<code>/ (rétention, top communes, départements, bassins de vie, carte)
"""
import argparse
import json
import os
import sys

from commun import config, chemin, connexion, sql_path, exiger, commune_mere, Chrono

IDF = "('75','77','78','91','92','93','94','95')"


def main():
    cfg = config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--origine", default=cfg["analyse"]["origine"])
    ap.add_argument("--deces-de", type=int, default=1970)
    ap.add_argument("--deces-a", type=int, default=2100)
    a = ap.parse_args()
    o = a.origine
    base = cfg["chemins"]["base"]
    src = os.path.join(base, "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", f"natifs_{o}")
    con = connexion(cfg)
    ch = Chrono(f"Natifs de {o}")
    con.execute(f"CREATE OR REPLACE TEMP VIEW passage AS SELECT * FROM read_csv('{sql_path(os.path.join(base, 'passage_cog.csv'))}', all_varchar=true)")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE natifs AS
        SELECT n.*, p.libelle AS lib_deces FROM read_parquet('{sql_path(src)}') n
        LEFT JOIN (SELECT DISTINCT code_2026, libelle FROM passage) p ON p.code_2026 = n.com_deces
        WHERE com_naiss = '{o}' AND annee_deces BETWEEN {a.deces_de} AND {a.deces_a}""")
    tot = con.execute("SELECT count(*) FROM natifs").fetchone()[0]
    if tot == 0:
        sys.exit(f"Aucun natif de {o} trouvé")
    lib_o = (con.execute(f"SELECT libelle FROM passage WHERE code_2026 = '{o}' LIMIT 1").fetchone() or [o])[0]
    per = f"décès {max(a.deces_de, 1970)}-{min(a.deces_a, 2025)}"
    print(f"{lib_o} ({o}) : {tot:,} natifs décédés ({per})")
    r = con.execute(f"""SELECT
        count(*) FILTER (WHERE com_deces = '{o}'),
        count(*) FILTER (WHERE com_deces LIKE '751%'),
        count(*) FILTER (WHERE dep_deces IN {IDF}),
        count(*) FILTER (WHERE com_deces LIKE '99%'),
        count(*) FILTER (WHERE com_deces IS NULL),
        count(*) FILTER (WHERE meme_bv),
        median(distance_km), quantile_cont(distance_km, 0.9),
        min(annee_naiss), median(annee_naiss), max(annee_naiss) FROM natifs""").fetchone()
    import pandas as pd
    ret = pd.DataFrame([
        ("Même commune ou arrondissement", r[0]), ("Même bassin de vie", r[5]),
        ("Paris (tous arrondissements)", r[1]), ("Île-de-France", r[2]),
        ("Hors Île-de-France, en France", tot - r[2] - r[3] - r[4]), ("Étranger", r[3]), ("Code non résolu", r[4])],
        columns=["zone", "n"])
    ret["part_%"] = (100 * ret.n / tot).round(1)
    print(ret.to_string(index=False))
    print(f"Distance médiane {r[6]} km, 90e centile {r[7]:.0f} km ; nés {r[8]}-{r[10]} (médiane {r[9]})" if r[6] is not None else "")
    ret.to_csv(os.path.join(out, "retention.csv"), index=False)
    top = con.execute(f"""SELECT com_deces, coalesce(lib_deces, com_deces) commune, count(*) n,
        round(100.0*count(*)/{tot},2) part_pct FROM natifs GROUP BY ALL ORDER BY n DESC LIMIT 30""").df()
    top.to_csv(os.path.join(out, "top_communes.csv"), index=False)
    print("\nTop 15 communes :\n", top.head(15).to_string(index=False))
    con.execute(f"""COPY (SELECT dep_deces dep, count(*) n, round(100.0*count(*)/{tot},2) part_pct FROM natifs
                    GROUP BY ALL ORDER BY n DESC) TO '{sql_path(os.path.join(out, 'departements.csv'))}' (HEADER)""")
    con.execute(f"""COPY (SELECT bv_deces bv, count(*) n, round(100.0*count(*)/{tot},2) part_pct FROM natifs
                    GROUP BY ALL ORDER BY n DESC) TO '{sql_path(os.path.join(out, 'bassins_vie.csv'))}' (HEADER)""")
    carte(con, cfg, o, lib_o, tot, per, out)
    ch.fin()


def carte(con, cfg, o, lib_o, tot, per, out, n_max=300):
    import importlib
    norm = importlib.import_module("20_normalisation") if False else None
    ref = cfg["chemins"]["ref"]
    pts = {}
    p = os.path.join(ref, "communes_centres.json")
    if os.path.exists(p):
        for c in json.load(open(p, encoding="utf-8")):
            if c.get("centre"):
                lon, lat = c["centre"]["coordinates"]
                pts[c["code"]] = (lat, lon)
    # replis sur les GeoJSON de contours
    for nom in ("communes-100m.geojson", "arrondissements-municipaux-100m.geojson"):
        fp = os.path.join(ref, nom)
        if not os.path.exists(fp):
            continue
        for f in json.load(open(fp, encoding="utf-8"))["features"]:
            code = (f.get("properties") or {}).get("code") or f.get("id")
            if code and code not in pts:
                g = f.get("geometry") or {}
                t = g.get("type")
                if t == "Polygon":
                    anneau = g["coordinates"][0]
                elif t == "MultiPolygon":
                    anneau = max(g["coordinates"], key=lambda p: len(p[0]))[0]
                else:
                    continue
                lon = sum(p[0] for p in anneau) / len(anneau)
                lat = sum(p[1] for p in anneau) / len(anneau)
                pts[code] = (lat, lon)
    if not pts:
        print("Pas de centroïdes : carte ignorée")
        return
    import plotly.graph_objects as go
    seuil = cfg["analyse"]["seuil_diffusion"]
    flux = con.execute(f"""SELECT com_deces, coalesce(lib_deces, com_deces) lib, count(*) n FROM natifs
        WHERE com_deces IS NOT NULL AND com_deces NOT LIKE '99%' AND com_deces <> '{o}'
        GROUP BY ALL HAVING count(*) >= {seuil} ORDER BY n DESC LIMIT {n_max}""").df()
    po = pts.get(o) or pts.get(commune_mere(o))
    if not po or flux.empty:
        print("Carte ignorée (origine sans coordonnées ou aucun flux au-dessus du seuil)")
        return
    ll = flux.com_deces.map(lambda c: pts.get(c) or pts.get(commune_mere(c)) or (None, None))
    flux["lat"], flux["lon"] = ll.str[0], ll.str[1]
    flux = flux.dropna(subset=["lat"])
    nmax = flux.n.max()
    fig = go.Figure()
    for _, f in flux.iloc[::-1].iterrows():
        fig.add_trace(go.Scattergeo(lat=[po[0], f.lat], lon=[po[1], f.lon], mode="lines",
                                    line=dict(width=0.5 + 4 * f.n / nmax, color="rgba(37,125,224,0.35)"),
                                    hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scattergeo(lat=flux.lat, lon=flux.lon, mode="markers",
                                marker=dict(size=4 + 30 * (flux.n / nmax) ** 0.5, color="rgba(244,114,48,0.8)",
                                            line=dict(width=0.5, color="white")),
                                text=[f"{l} ({c}) : {n} décès" for l, c, n in zip(flux.lib, flux.com_deces, flux.n)],
                                hoverinfo="text", name="Commune de décès"))
    fig.add_trace(go.Scattergeo(lat=[po[0]], lon=[po[1]], mode="markers", marker=dict(size=12, color="black", symbol="star"),
                                text=[lib_o], hoverinfo="text", name="Naissance"))
    fig.update_geos(scope="europe", resolution=50, showcountries=True, showsubunits=True,
                    lataxis_range=[41, 51.5], lonaxis_range=[-5.5, 10], projection_type="mercator")
    fig.update_layout(title=f"Où meurent les natifs de {lib_o} ({o}), {per} : {tot:,} natifs, "
                            f"{len(flux)} destinations d'au moins {seuil} décès hors commune natale",
                      height=850, margin=dict(l=0, r=0, t=50, b=0))
    path = os.path.join(out, "carte_flux.html")
    fig.write_html(path, include_plotlyjs=True)
    print(f"Carte : {path}")


if __name__ == "__main__":
    main()
