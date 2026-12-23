#!/usr/bin/env python3
"""Fabrique une fois pour toutes le fond cartographique des bassins de vie :
fusion des contours de communes par BV, GeoJSON de ~1 680 polygones écrit dans data/base/.

  py -3.12 src/51_fond_bv.py
Sortie : data/base/bv_contours.geojson
"""
import json
import os

from shapely.geometry import shape, mapping
from shapely.ops import unary_union

from commun import config, chemin, connexion, sql_path, exiger, commune_mere, Chrono


def main():
    cfg = config()
    base = cfg["chemins"]["base"]
    ref = cfg["chemins"]["ref"]
    exiger(os.path.join(ref, "communes-100m.geojson"), "src/00_telechargement.py")
    con = connexion(cfg)
    ch = Chrono("Fusion des contours par bassin de vie")
    # table code commune -> bv, libellé bv
    con.execute(f"CREATE OR REPLACE TEMP VIEW passage AS SELECT * FROM read_csv('{sql_path(os.path.join(base, 'passage_cog.csv'))}', all_varchar=true)")
    com2bv = dict(con.execute("SELECT DISTINCT code_2026, bv FROM passage WHERE bv IS NOT NULL").fetchall())
    bv2lib = dict(con.execute("SELECT DISTINCT bv, lib_bv FROM passage WHERE bv IS NOT NULL").fetchall())

    geoms = {}
    stats = {"total": 0, "sans_bv": 0}
    for g in ("communes-100m.geojson", "arrondissements-municipaux-100m.geojson"):
        p = os.path.join(ref, g)
        if not os.path.exists(p):
            print(f"{g} absent, ignoré")
            continue
        d = json.load(open(p, encoding="utf-8"))
        for f in d.get("features", []):
            code = (f.get("properties") or {}).get("code") or f.get("id")
            if not code:
                continue
            stats["total"] += 1
            # pour les arrondissements, rattacher au BV via la commune mère
            bv = com2bv.get(code) or com2bv.get(commune_mere(code))
            if not bv:
                stats["sans_bv"] += 1
                continue
            try:
                geoms.setdefault(bv, []).append(shape(f["geometry"]))
            except Exception:
                pass
    print(f"{stats['total']:,} communes lues, {stats['sans_bv']:,} sans BV, {len(geoms):,} BV à fusionner")
    fc = {"type": "FeatureCollection", "features": []}
    for i, (bv, gs) in enumerate(geoms.items(), 1):
        if i % 500 == 0:
            print(f"  {i}/{len(geoms)}")
        try:
            u = unary_union(gs)
        except Exception as e:
            print(f"!! {bv} : {e}, union naïve")
            u = unary_union([g.buffer(0) for g in gs])
        fc["features"].append({"type": "Feature", "id": bv,
                               "properties": {"bv": bv, "lib_bv": bv2lib.get(bv)},
                               "geometry": mapping(u)})
    dest = os.path.join(base, "bv_contours.geojson")
    json.dump(fc, open(dest, "w", encoding="utf-8"))
    print(f"-> {dest} ({os.path.getsize(dest) // 1024:,} Ko, {len(fc['features']):,} bassins de vie)")
    ch.fin()


if __name__ == "__main__":
    main()
