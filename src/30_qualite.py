#!/usr/bin/env python3
"""Étape 1c. Rapport qualité -> sorties/qualite/ (CSV + rapport_qualite.md)

Décès par année (à comparer à l'état civil), lieux de naissance non résolus par décennie de
naissance, dates partielles, âges aberrants, sur-représentation du 1er janvier (dates imputées).

  py -3.12 src/30_qualite.py
"""
import os

from commun import config, chemin, connexion, sql_path, exiger, Chrono

# Décès annuels France entière, état civil INSEE (ordre de grandeur pour contrôle, à compléter)
REPERES = {1975: 560_000, 1985: 552_000, 1995: 532_000, 2003: 562_000, 2010: 551_000,
           2015: 594_000, 2020: 669_000, 2022: 675_000}


def main():
    cfg = config()
    src = os.path.join(cfg["chemins"]["base"], "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", "qualite")
    con = connexion(cfg)
    con.execute(f"CREATE OR REPLACE VIEW deces_n AS SELECT * FROM read_parquet('{sql_path(src)}')")
    ch = Chrono("Rapport qualité")
    md = ["# Rapport qualité\n"]

    def section(titre, sql, fichier, note=""):
        df = con.execute(sql).df()
        df.to_csv(os.path.join(out, fichier), index=False)
        md.append(f"## {titre}\n\n{note}\n\n" + df.to_markdown(index=False) + "\n")
        print(f"\n{titre}\n{df.to_string(index=False)}")
        return df

    tot = con.execute("SELECT count(*) FROM deces_n").fetchone()[0]
    md.append(f"{tot:,} décès uniques.\n")
    par_an = section("Décès par année de décès",
        "SELECT annee_deces, count(*) n, count(*) FILTER (WHERE com_deces LIKE '99%') a_l_etranger FROM deces_n GROUP BY 1 ORDER BY 1",
        "deces_par_annee.csv",
        "Comparer aux séries de l'état civil (environ 550 000 par an dans les années 1970-2010, 670 000 en 2020-2022).")
    ecarts = []
    for a, ref in REPERES.items():
        r = par_an[par_an.annee_deces == a]
        if len(r):
            ecarts.append(f"{a} : {int(r.n.iloc[0]):,} contre ~{ref:,} ({100 * (r.n.iloc[0] / ref - 1):+.1f} %)")
    if ecarts:
        md.append("Repères : " + " ; ".join(ecarts) + "\n")
    section("Lieu de naissance non résolu, par décennie de naissance",
        """SELECT (annee_naiss // 10 * 10) AS decennie_naiss, count(*) n,
             round(100.0 * count(*) FILTER (WHERE statut_naiss = 'etranger') / count(*), 2) AS pct_ne_etranger,
             round(100.0 * count(*) FILTER (WHERE statut_naiss = 'converti') / count(*), 2) AS pct_code_converti,
             round(100.0 * count(*) FILTER (WHERE statut_naiss = 'inconnu' OR statut_naiss IS NULL)
                   / nullif(count(*) FILTER (WHERE statut_naiss <> 'etranger' OR statut_naiss IS NULL), 0), 2) AS pct_non_resolu_france
           FROM deces_n GROUP BY 1 ORDER BY 1""",
        "naissance_non_resolue.csv", "Porte de sortie de l'étape 1 : moins de 1 % de non résolus pour les naissances en France.")
    section("Codes de naissance non résolus les plus fréquents",
        """SELECT com_naiss_hist, any_value(lib_naiss_hist) libelle, count(*) n FROM deces_n
           WHERE statut_naiss = 'inconnu' GROUP BY 1 ORDER BY n DESC LIMIT 40""",
        "codes_non_resolus.csv", "À traiter dans une table de correspondance complémentaire (anciens départements, Algérie avant 1962…).")
    section("Dates et âges",
        """SELECT
             round(100.0*count(*) FILTER (WHERE date_naiss IS NULL)/count(*), 3) pct_date_naiss_partielle,
             round(100.0*count(*) FILTER (WHERE date_deces IS NULL)/count(*), 3) pct_date_deces_partielle,
             count(*) FILTER (WHERE age_deces < 0) age_negatif,
             count(*) FILTER (WHERE age_deces > 115) age_sup_115,
             round(100.0*count(*) FILTER (WHERE mois_naiss=1 AND jour_naiss=1 AND NOT ne_etranger)/count(*) FILTER (WHERE NOT ne_etranger), 3) pct_ne_1er_janvier_france,
             round(100.0*count(*) FILTER (WHERE mois_naiss=1 AND jour_naiss=1 AND ne_etranger)/nullif(count(*) FILTER (WHERE ne_etranger),0), 3) pct_ne_1er_janvier_etranger
           FROM deces_n""",
        "dates_ages.csv", "Attendu sans imputation : 1er janvier ≈ 0,27 % (1/365). Un excès signale des dates de naissance reconstituées.")
    section("Sexe", "SELECT sexe, count(*) n FROM deces_n GROUP BY 1 ORDER BY 1", "sexe.csv")
    with open(os.path.join(out, "rapport_qualite.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    print(f"\n-> {out}")
    ch.fin()


if __name__ == "__main__":
    main()
