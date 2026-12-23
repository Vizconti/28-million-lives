#!/usr/bin/env python3
"""Étape 1a. Ingestion de tous les fichiers de décès de data/raw -> data/base/deces.parquet.

- lit les zip INSEE (décennaux CSV, annuels Deces_AAAA.zip) sans toucher à data/raw ;
  accepte aussi des .csv ou des .txt largeur fixe posés directement ;
- un Parquet par fichier source dans data/base/brut/ (refait seulement si la source a changé) ;
- dédoublonne (chevauchements entre fichiers), applique le fichier des oppositions s'il est là ;
- découpe nom / prénoms, dates (jour ou mois inconnus = 0), âge au décès.

  py -3.12 src/10_ingestion.py            (--force pour tout relire)
"""
import argparse
import glob
import os
import re
import sys
import zipfile

import pandas as pd

from commun import config, chemin, connexion, sql_path, Chrono

FIXED = [
    ("nomprenom", 1, 80), ("sexe", 81, 1), ("datenaiss", 82, 8), ("lieunaiss", 90, 5),
    ("commnaiss", 95, 30), ("paysnaiss", 125, 30), ("datedeces", 155, 8),
    ("lieudeces", 163, 5), ("actedeces", 168, 9),
]
COLS = [c[0] for c in FIXED]
ALIASES = {
    "nomprenom": ["nomprenom", "nomprenoms", "nometprenoms", "nom"],
    "sexe": ["sexe"],
    "datenaiss": ["datenaiss", "datenaissance", "datedenaissance"],
    "lieunaiss": ["lieunaiss", "codelieunaissance", "codedulieudenaissance", "codelieunaiss"],
    "commnaiss": ["commnaiss", "communenaissance", "libellecommunenaissance", "communedenaissance"],
    "paysnaiss": ["paysnaiss", "paysnaissance", "paysdenaissance"],
    "datedeces": ["datedeces", "datedudeces", "datededeces"],
    "lieudeces": ["lieudeces", "codelieudeces", "codedulieudedeces"],
    "actedeces": ["actedeces", "numeroacte", "numeroactedeces", "numerodactededeces"],
}


def norm(s):
    s = s.lower()
    for a, b in (("é", "e"), ("è", "e"), ("ê", "e"), ("à", "a"), ("ô", "o")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z]", "", s)


def parse_fixed(path):
    """Largeur fixe INSEE. Positions comptées en octets ou en caractères selon les millésimes :
    on garde la découpe où la date de décès (pos. 155-162) fait 8 chiffres."""
    dd = re.compile(rb"^\d{8}$")
    rows = []
    with open(path, "rb") as fh:
        for raw in fh:
            raw = raw.rstrip(b"\r\n")
            if not raw.strip():
                continue
            cand = raw
            if not dd.match(raw[154:162]):
                try:
                    alt = raw.decode("utf-8").encode("latin-1", errors="replace")
                    if dd.match(alt[154:162]):
                        cand = alt
                except UnicodeDecodeError:
                    pass
            rec = []
            for _, st, ln in FIXED:
                b = cand[st - 1:st - 1 + ln]
                try:
                    v = b.decode("utf-8")
                except UnicodeDecodeError:
                    v = b.decode("latin-1")
                rec.append(v.strip())
            rows.append(rec)
    return pd.DataFrame(rows, columns=COLS)


def sources(raw, work):
    """Liste (nom_source, chemin_fichier_texte, mtime) ; les zip sont extraits dans work."""
    out = []
    for f in sorted(os.listdir(raw)):
        p = os.path.join(raw, f)
        low = f.lower()
        if "oppos" in low or "metadon" in low or not low.startswith("deces"):
            continue
        if low.endswith(".zip"):
            if not zipfile.is_zipfile(p):
                sys.exit(f"{p} n'est pas un zip valide (taille {os.path.getsize(p):,} octets). "
                         "Retéléchargement : supprime-le, puis relance src/00_telechargement.py ou "
                         "récupère-le à la main depuis insee.fr.")
            with zipfile.ZipFile(p) as zf:
                for m in zf.namelist():
                    b = os.path.basename(m)
                    if not b.lower().endswith((".csv", ".txt")) or "metadon" in b.lower() or "oppos" in b.lower():
                        continue
                    dst = os.path.join(work, f"{os.path.splitext(f)[0]}__{b}")
                    if not os.path.exists(dst) or os.path.getmtime(dst) < os.path.getmtime(p):
                        with zf.open(m) as s, open(dst, "wb") as d:
                            while chunk := s.read(1 << 24):
                                d.write(chunk)
                    out.append((os.path.splitext(os.path.basename(dst))[0], dst, os.path.getmtime(p)))
        elif low.endswith((".csv", ".txt")):
            out.append((os.path.splitext(f)[0], p, os.path.getmtime(p)))
    return out


def lire_source(con, f):
    if f.lower().endswith(".txt"):
        df = parse_fixed(f)
        con.register("_fw", df)
        return "SELECT * FROM _fw"
    con.execute(f"""CREATE OR REPLACE TEMP VIEW _raw AS SELECT * FROM read_csv('{sql_path(f)}',
                    all_varchar=true, header=true, ignore_errors=true)""")
    src = [r[0] for r in con.execute("DESCRIBE _raw").fetchall()]
    mapping = {}
    for c in COLS:
        for s in src:
            if norm(s) in ALIASES[c]:
                mapping[c] = s
                break
    if len(mapping) < 7 and len(src) == 9:
        print("  colonnes non reconnues par leur nom, lecture par position :", src)
        mapping = dict(zip(COLS, src))
    missing = [c for c in COLS if c not in mapping]
    if missing:
        sys.exit(f"Colonnes introuvables dans {f}: {missing}. Colonnes présentes : {src}")
    return "SELECT " + ", ".join(f'trim("{mapping[c]}") AS {c}' for c in COLS) + " FROM _raw"


def oppositions(con, ref):
    """Le fichier des oppositions liste des décès (date, lieu, n° d'acte) à ne pas rediffuser."""
    fs = [f for f in glob.glob(os.path.join(ref, "*")) if "oppos" in os.path.basename(f).lower()]
    if not fs:
        print("Pas de fichier d'oppositions dans data/ref : non appliqué")
        return False
    con.execute(f"CREATE OR REPLACE TEMP VIEW _opp AS SELECT * FROM read_csv('{sql_path(fs[0])}', all_varchar=true, header=true, ignore_errors=true)")
    cols = [r[0] for r in con.execute("DESCRIBE _opp").fetchall()]
    n = {c: norm(c) for c in cols}
    date = next((c for c in cols if "date" in n[c] and "deces" in n[c]), None)
    lieu = next((c for c in cols if ("lieu" in n[c] or "code" in n[c]) and "deces" in n[c]), None)
    acte = next((c for c in cols if "acte" in n[c]), None)
    if not (date and lieu and acte):
        print(f"!! Fichier d'oppositions non reconnu (colonnes : {cols}) : non appliqué")
        return False
    con.execute(f"""CREATE OR REPLACE TEMP TABLE opp AS SELECT DISTINCT
        regexp_replace("{date}", '[^0-9]', '', 'g') AS d, lpad(trim("{lieu}"),5,'0') AS l, ltrim(trim("{acte}"),'0') AS a FROM _opp""")
    print(f"Oppositions : {con.execute('SELECT count(*) FROM opp').fetchone()[0]:,} lignes ({os.path.basename(fs[0])})")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    cfg = config()
    raw, ref = chemin(cfg, "raw"), chemin(cfg, "ref")
    brut, work = chemin(cfg, "base", "brut"), chemin(cfg, "base", "_extrait")
    con = connexion(cfg)

    ch = Chrono("Lecture des fichiers sources")
    srcs = sources(raw, work)
    if not srcs:
        sys.exit(f"Aucun fichier de décès dans {raw} (lance src/00_telechargement.py)")
    for nom, f, mt in srcs:
        pq = os.path.join(brut, nom + ".parquet")
        if os.path.exists(pq) and os.path.getmtime(pq) > mt and not a.force:
            print(f"{nom} : déjà lu")
            continue
        sel = lire_source(con, f)
        con.execute(f"COPY (SELECT *, '{nom}' AS source FROM ({sel})) TO '{sql_path(pq)}' (FORMAT parquet)")
        n = con.execute(f"SELECT count(*) FROM '{sql_path(pq)}'").fetchone()[0]
        print(f"{nom} : {n:,} lignes")
    # supprime les Parquet dont la source a disparu
    gardes = {n for n, *_ in srcs}
    for pq in glob.glob(os.path.join(brut, "*.parquet")):
        if os.path.splitext(os.path.basename(pq))[0] not in gardes:
            os.remove(pq)
    ch.fin()

    ch = Chrono("Dédoublonnage et enrichissement")
    has_opp = oppositions(con, ref)
    con.execute(f"CREATE OR REPLACE TEMP VIEW u AS SELECT * FROM read_parquet('{sql_path(brut)}/*.parquet')")
    n_brut = con.execute("SELECT count(*) FROM u").fetchone()[0]
    filtre_opp = """AND NOT EXISTS (SELECT 1 FROM opp WHERE opp.d = regexp_replace(u.datedeces,'[^0-9]','','g')
                    AND opp.l = lpad(u.lieudeces,5,'0') AND opp.a = ltrim(u.actedeces,'0'))""" if has_opp else ""
    dest = os.path.join(cfg["chemins"]["base"], "deces.parquet")
    con.execute(f"""
    COPY (
      WITH d AS (
        SELECT * FROM u WHERE TRUE {filtre_opp}
        QUALIFY row_number() OVER (PARTITION BY nomprenom, datenaiss, lieunaiss, datedeces, lieudeces
                                   ORDER BY source DESC) = 1
      ), c AS (
        SELECT *,
          regexp_replace(datenaiss, '[^0-9]', '', 'g') AS dn,
          regexp_replace(datedeces, '[^0-9]', '', 'g') AS dd
        FROM d
      ), e AS (
        SELECT
          trim(split_part(nomprenom, '*', 1)) AS nom,
          trim(replace(split_part(nomprenom, '*', 2), '/', '')) AS prenoms,
          nomprenom, try_cast(sexe AS TINYINT) AS sexe,
          try_cast(substr(dn,1,4) AS SMALLINT) AS annee_naiss,
          coalesce(try_cast(substr(dn,5,2) AS TINYINT), 0) AS mois_naiss,
          coalesce(try_cast(substr(dn,7,2) AS TINYINT), 0) AS jour_naiss,
          try_cast(substr(dn,1,4)||'-'||substr(dn,5,2)||'-'||substr(dn,7,2) AS DATE) AS date_naiss,
          lpad(lieunaiss, 5, '0') AS com_naiss_hist, commnaiss AS lib_naiss_hist, paysnaiss AS pays_naiss,
          try_cast(substr(dd,1,4) AS SMALLINT) AS annee_deces,
          coalesce(try_cast(substr(dd,5,2) AS TINYINT), 0) AS mois_deces,
          coalesce(try_cast(substr(dd,7,2) AS TINYINT), 0) AS jour_deces,
          try_cast(substr(dd,1,4)||'-'||substr(dd,5,2)||'-'||substr(dd,7,2) AS DATE) AS date_deces,
          lpad(lieudeces, 5, '0') AS com_deces_hist, actedeces, source
        FROM c
      )
      SELECT row_number() OVER (ORDER BY date_deces, com_deces_hist, actedeces, nomprenom)::INTEGER AS id,
             * EXCLUDE (nomprenom),
             split_part(prenoms, ' ', 1) AS prenom1,
             CASE WHEN date_naiss IS NOT NULL AND date_deces IS NOT NULL
                  THEN date_sub('year', date_naiss, date_deces)
                  ELSE annee_deces - annee_naiss END::SMALLINT AS age_deces,
             (annee_naiss // 5 * 5)::SMALLINT AS cohorte_5ans
      FROM e
    ) TO '{sql_path(dest)}' (FORMAT parquet, COMPRESSION zstd)""")
    n = con.execute(f"SELECT count(*) FROM '{sql_path(dest)}'").fetchone()[0]
    con.execute(f"CREATE OR REPLACE VIEW deces AS SELECT * FROM read_parquet('{sql_path(dest)}')")
    print(f"{n_brut:,} lignes lues, {n:,} décès uniques ({n_brut - n:,} doublons ou oppositions retirés)")
    print(con.execute("""SELECT source, count(*) n, min(date_deces) premier, max(date_deces) dernier
                         FROM deces GROUP BY ALL ORDER BY source""").df().to_string(index=False))
    print(f"-> {dest}")
    ch.fin()


if __name__ == "__main__":
    main()
