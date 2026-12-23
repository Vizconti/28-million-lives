#!/usr/bin/env python3
"""Étape 2a. Indicateurs par bassin de vie de naissance -> data/base/indic_bv.parquet

Pour chaque bassin de vie de naissance : natifs décédés, rétention (% morts dans le même BV),
rayon médian et 90e centile en km des partants, part partie à Paris / IDF / dans le Sud,
entropie de la distribution des destinations.

Filtre par défaut : cohortes 1910-1930, décédés en France à 65 ans ou plus (fichier presque
complet pour ces générations, biais de la troncature 1970+ limité).

  py -3.12 src/50_indic_bv.py
Sortie : data/base/indic_bv.parquet
"""
import math
import os

from commun import config, chemin, connexion, sql_path, exiger, Chrono

SUD = "('06','83','13','84','04','05','11','66','34','30','40','64','65','32','33','47','24','46','12','81','82')"


def main():
    cfg = config()
    src = os.path.join(cfg["chemins"]["base"], "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    con = connexion(cfg)
    ch = Chrono("Indicateurs par bassin de vie de naissance")
    dest = os.path.join(cfg["chemins"]["base"], "indic_bv.parquet")
    con.execute(f"""COPY (
      WITH d AS (SELECT * FROM read_parquet('{sql_path(src)}')
                 WHERE bv_naiss IS NOT NULL AND statut_naiss = 'inchange'
                   AND cohorte_5ans BETWEEN 1910 AND 1930
                   AND com_deces NOT LIKE '99%' AND age_deces >= 65),
           dist AS (SELECT bv_naiss AS bv, bv_deces, com_deces, dep_deces, distance_km FROM d WHERE bv_deces IS NOT NULL),
           parts AS (SELECT bv, bv_deces, count(*) n FROM dist GROUP BY 1, 2),
           ent AS (SELECT bv, -sum((n / tot) * ln(n / tot)) entropie
                   FROM (SELECT bv, bv_deces, n, sum(n) OVER (PARTITION BY bv)::DOUBLE tot FROM parts) GROUP BY 1),
           base AS (
             SELECT bv_naiss AS bv,
                    count(*) AS natifs,
                    count(*) FILTER (WHERE bv_deces = bv_naiss) AS sedentaires,
                    round(100.0 * count(*) FILTER (WHERE bv_deces = bv_naiss) / count(*), 1) AS retention_pct,
                    count(*) FILTER (WHERE dep_deces IN ('75','77','78','91','92','93','94','95')) AS vers_idf,
                    count(*) FILTER (WHERE dep_deces IN {SUD}) AS vers_sud,
                    round(100.0 * count(*) FILTER (WHERE dep_deces IN {SUD}) / count(*), 1) AS part_sud_pct,
                    round(100.0 * count(*) FILTER (WHERE dep_deces IN ('75','77','78','91','92','93','94','95')) / count(*), 1) AS part_idf_pct
             FROM d GROUP BY 1
           ),
           dis AS (
             SELECT bv_naiss AS bv,
                    round(median(distance_km) FILTER (WHERE bv_deces <> bv_naiss AND distance_km IS NOT NULL), 1) AS rayon_median_km,
                    round(quantile_cont(distance_km, 0.9) FILTER (WHERE bv_deces <> bv_naiss AND distance_km IS NOT NULL), 0) AS rayon_p90_km
             FROM d GROUP BY 1
           )
      SELECT b.bv, natifs, sedentaires, retention_pct, rayon_median_km, rayon_p90_km,
             part_idf_pct, part_sud_pct, round(entropie, 3) AS entropie
      FROM base b LEFT JOIN dis USING (bv) LEFT JOIN ent USING (bv)
      WHERE natifs >= 200
    ) TO '{sql_path(dest)}' (FORMAT parquet)""")
    n = con.execute(f"SELECT count(*) FROM '{sql_path(dest)}'").fetchone()[0]
    print(f"{n} bassins de vie retenus (>= 200 natifs décédés à 65+, cohortes 1910-1930)")
    df = con.execute(f"SELECT * FROM '{sql_path(dest)}' ORDER BY natifs DESC LIMIT 5").df()
    print(df.to_string(index=False))
    print(f"-> {dest}")
    ch.fin()


if __name__ == "__main__":
    main()
