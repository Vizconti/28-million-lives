#!/usr/bin/env python3
"""Étape 1b. Normalisation géographique -> data/base/deces_n.parquet

- codes communes historiques -> COG 2026 (fusions, communes nouvelles, codes d'avant 1968),
  en suivant les événements de v_mvt_commune (en cas de scission : l'événement le plus récent) ;
- département, bassin de vie 2022, centroïde, distance naissance -> décès (km, à vol d'oiseau) ;
- indicateurs meme_com / meme_bv / meme_dep.
Les arrondissements de Paris, Lyon, Marseille restent distincts ; ils sont rattachés à leur
commune pour le bassin de vie et, à défaut, pour le centroïde. Les 99xxx (étranger) restent tels quels.

  py -3.12 src/20_normalisation.py
"""
import glob
import io
import json
import os
import re
import zipfile

import pandas as pd

from commun import config, chemin, connexion, sql_path, exiger, commune_mere, Chrono


def xlsx_sheets(data_bytes):
    """Lecteur xlsx minimal (zip + XML) : le fichier BV2022 casse openpyxl (styles)."""
    import xml.etree.ElementTree as ET
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    zf = zipfile.ZipFile(io.BytesIO(data_bytes))
    shared = []
    if "xl/sharedStrings.xml" in zf.namelist():
        for si in ET.fromstring(zf.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))}
    out = {}
    for sh in ET.fromstring(zf.read("xl/workbook.xml")).find("m:sheets", ns):
        target = rels[sh.get(f"{{{ns['r']}}}id")].lstrip("/")
        path = target if target.startswith("xl/") else "xl/" + target
        rows = []
        for row in ET.fromstring(zf.read(path)).iter(f"{{{ns['m']}}}row"):
            vals = {}
            for c in row.findall("m:c", ns):
                ref = re.match(r"([A-Z]+)", c.get("r", "")).group(1) if c.get("r") else "A"
                col = 0
                for chx in ref:
                    col = col * 26 + ord(chx) - 64
                t = c.get("t")
                if t == "inlineStr":
                    v = "".join(x.text or "" for x in c.iter(f"{{{ns['m']}}}t"))
                else:
                    ve = c.find("m:v", ns)
                    v = ve.text if ve is not None else None
                    if t == "s" and v is not None:
                        v = shared[int(v)]
                vals[col - 1] = v
            if vals:
                rows.append([vals.get(i) for i in range(max(vals) + 1)])
        out[sh.get("name")] = pd.DataFrame(rows)
    return out


def bassins_de_vie(ref):
    z = glob.glob(os.path.join(ref, "BV2022*.zip")) + glob.glob(os.path.join(ref, "BV2022*.xlsx"))
    if not z:
        print("Pas de fichier bassins de vie dans data/ref : bv_* resteront vides")
        return None
    f = z[0]
    if f.lower().endswith(".zip"):
        with zipfile.ZipFile(f) as zf:
            x = [m for m in zf.namelist() if m.lower().endswith(".xlsx")]
            if not x:
                print("Pas de .xlsx dans le zip bassins de vie")
                return None
            data = zf.read(x[0])
    else:
        data = open(f, "rb").read()
    for sh, raw in xlsx_sheets(data).items():
        up = raw.astype(str).apply(lambda col: col.str.strip().str.upper())
        hit = up.eq("CODGEO").any(axis=1)
        if not hit.any():
            continue
        h = int(hit.idxmax())
        df = raw.iloc[h + 1:].copy()
        df.columns = [str(c).strip().upper() if c is not None else f"_c{i}" for i, c in enumerate(raw.iloc[h])]
        if "BV2022" not in df.columns:
            continue
        if "LIBBV2022" not in df.columns:
            df["LIBBV2022"] = df["BV2022"]
        df = df[["CODGEO", "BV2022", "LIBBV2022"]].dropna(subset=["CODGEO"])
        df["CODGEO"] = df["CODGEO"].astype(str).str.strip().str.zfill(5)
        print(f"Bassins de vie : {len(df):,} communes (feuille {sh})")
        return dict(zip(df.CODGEO, zip(df.BV2022, df.LIBBV2022)))
    print("Feuille bassins de vie non reconnue")
    return None


def centroide_feature(f):
    """Centroïde approximé d'une feature GeoJSON : moyenne des sommets. Suffisant pour une
    distance à vol d'oiseau à l'échelle communale."""
    g = f.get("geometry") or {}
    t = g.get("type")
    if t == "Polygon":
        anneaux = g["coordinates"]
    elif t == "MultiPolygon":
        # plus gros polygone (approx par nombre de points)
        polys = g["coordinates"]
        anneaux = max(polys, key=lambda p: len(p[0]))
    else:
        return None
    pts = anneaux[0]
    lon = sum(p[0] for p in pts) / len(pts)
    lat = sum(p[1] for p in pts) / len(pts)
    return (lat, lon)


def centroides(ref):
    pts = {}
    p = os.path.join(ref, "communes_centres.json")
    if os.path.exists(p):
        for c in json.load(open(p, encoding="utf-8")):
            if c.get("centre"):
                lon, lat = c["centre"]["coordinates"]
                pts[c["code"]] = (lat, lon)
    # complément / repli : calcul à partir des GeoJSON de contours s'ils sont là
    for nom in ("communes-100m.geojson", "arrondissements-municipaux-100m.geojson"):
        fp = os.path.join(ref, nom)
        if not os.path.exists(fp):
            continue
        try:
            d = json.load(open(fp, encoding="utf-8"))
        except Exception as e:
            print(f"!! {nom} illisible ({e}) : ignoré")
            continue
        if not isinstance(d, dict) or d.get("type") != "FeatureCollection":
            print(f"!! {nom} n'est pas un GeoJSON FeatureCollection : ignoré. "
                  f"Relance src/01_importer_fond.py après avoir supprimé le fichier.")
            continue
        for f in d.get("features", []):
            code = (f.get("properties") or {}).get("code") or f.get("id")
            if code and code not in pts:
                c = centroide_feature(f)
                if c:
                    pts[code] = c
    if not pts:
        print("Pas de communes_centres.json ni de GeoJSON de contours : pas de distances")
    else:
        print(f"Centroïdes disponibles pour {len(pts):,} communes/arrondissements")
    return pts


def main():
    cfg = config()
    ref, base = chemin(cfg, "ref"), cfg["chemins"]["base"]
    src = os.path.join(base, "deces.parquet")
    exiger(src, "src/10_ingestion.py")
    for f in ("v_commune_2026.csv", "v_mvt_commune_2026.csv"):
        exiger(os.path.join(ref, f), "src/00_telechargement.py (ou pose le fichier dans data/ref)")
    con = connexion(cfg)
    ch = Chrono("Table de passage COG historique -> 2026")
    con.execute(f"CREATE OR REPLACE TEMP TABLE cog AS SELECT * FROM read_csv('{sql_path(os.path.join(ref,'v_commune_2026.csv'))}', all_varchar=true, header=true)")
    con.execute(f"CREATE OR REPLACE TEMP TABLE mvt AS SELECT * FROM read_csv('{sql_path(os.path.join(ref,'v_mvt_commune_2026.csv'))}', all_varchar=true, header=true)")
    C = {c.upper(): c for c, *_ in con.execute("DESCRIBE cog").fetchall()}
    M = {c.upper(): c for c, *_ in con.execute("DESCRIBE mvt").fetchall()}
    actuels = {}
    for com, lib, typ, dep, parent in con.execute(
            f"""SELECT {C['COM']}, {C['LIBELLE']}, {C['TYPECOM']}, {C['DEP']}, {C.get('COMPARENT', 'NULL')}
                FROM cog WHERE {C['TYPECOM']} IN ('COM','ARM')""").fetchall():
        actuels[com] = (lib, dep, parent)
    dep_of = {c: (d or (actuels.get(p, (None, None))[1] if p else None)) for c, (l, d, p) in actuels.items()}
    suivant = {}
    for av, ap in con.execute(f"""
        SELECT {M['COM_AV']}, {M['COM_AP']} FROM mvt
        WHERE {M['TYPECOM_AV']} = 'COM' AND {M['TYPECOM_AP']} IN ('COM','ARM') AND {M['COM_AV']} <> {M['COM_AP']}
        ORDER BY {M['DATE_EFF']}""").fetchall():
        suivant[av] = ap  # le plus récent l'emporte

    def resoudre(code):
        k = 0
        while code not in actuels and code in suivant and k < 20:
            code, k = suivant[code], k + 1
        return code if code in actuels else None

    con.execute(f"CREATE OR REPLACE VIEW deces AS SELECT * FROM read_parquet('{sql_path(src)}')")
    codes = [r[0] for r in con.execute(
        "SELECT DISTINCT com_naiss_hist FROM deces UNION SELECT DISTINCT com_deces_hist FROM deces").fetchall() if r[0]]
    bv = bassins_de_vie(ref) or {}
    pts = centroides(ref)
    rows = []
    for c in codes:
        if c.startswith("99"):
            code, statut = c, "etranger"
        elif c in actuels:
            code, statut = c, "inchange"
        else:
            code = resoudre(c)
            statut = "converti" if code else "inconnu"
        if code and not code.startswith("99"):
            mere = commune_mere(code)
            b = bv.get(mere) or bv.get(code) or (None, None)
            lat, lon = pts.get(code) or pts.get(mere) or (None, None)
            dep = dep_of.get(code) or (code[:3] if code.startswith("97") else code[:2])
            lib = actuels[code][0]
        else:
            b, lat, lon, lib = (None, None), None, None, None
            dep = "99" if code else None
        rows.append((c, code, statut, lib, dep, b[0], b[1], lat, lon))
    passage = pd.DataFrame(rows, columns=["code_hist", "code_2026", "statut", "libelle", "dep", "bv", "lib_bv", "lat", "lon"])
    con.register("_passage", passage)
    con.execute("CREATE OR REPLACE TABLE passage AS SELECT * FROM _passage")
    passage.to_csv(os.path.join(base, "passage_cog.csv"), index=False)
    ch.fin()

    ch = Chrono("Écriture deces_n.parquet")
    dest = os.path.join(base, "deces_n.parquet")
    con.execute(f"""COPY (
        SELECT d.*,
          pn.code_2026 AS com_naiss, pn.statut AS statut_naiss, pn.dep AS dep_naiss, pn.bv AS bv_naiss,
          pd.code_2026 AS com_deces, pd.statut AS statut_deces, pd.dep AS dep_deces, pd.bv AS bv_deces,
          (pn.code_2026 LIKE '99%') AS ne_etranger,
          round(2 * 6371 * asin(sqrt(
              pow(sin(radians(pd.lat - pn.lat) / 2), 2) +
              cos(radians(pn.lat)) * cos(radians(pd.lat)) * pow(sin(radians(pd.lon - pn.lon) / 2), 2))), 1)::FLOAT AS distance_km,
          (pn.code_2026 = pd.code_2026) AS meme_com,
          (pn.bv = pd.bv) AS meme_bv,
          (pn.dep = pd.dep) AS meme_dep
        FROM deces d
        LEFT JOIN passage pn ON pn.code_hist = d.com_naiss_hist
        LEFT JOIN passage pd ON pd.code_hist = d.com_deces_hist
    ) TO '{sql_path(dest)}' (FORMAT parquet, COMPRESSION zstd)""")
    con.execute(f"CREATE OR REPLACE VIEW deces_n AS SELECT * FROM read_parquet('{sql_path(dest)}')")
    stats = con.execute("""
        SELECT 'naissance' AS lieu, statut_naiss AS statut, count(*) n FROM deces_n GROUP BY ALL
        UNION ALL SELECT 'deces', statut_deces, count(*) FROM deces_n GROUP BY ALL ORDER BY 1, 3 DESC""").df()
    stats["part_%"] = (100 * stats.n / stats.groupby("lieu").n.transform("sum")).round(2)
    print(stats.to_string(index=False))
    out = chemin(cfg, "sorties", "qualite")
    stats.to_csv(os.path.join(out, "normalisation_cog.csv"), index=False)
    print(f"-> {dest}")
    ch.fin()


if __name__ == "__main__":
    main()
