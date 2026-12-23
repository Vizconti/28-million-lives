#!/usr/bin/env python3
"""V5. Maternités et « Où meurt-on ? » : naissance et mort se concentrent.

Côté naissance : pour chaque année de naissance, combien de communes différentes apparaissent comme lieu
de naissance, et quelle part des naissances se fait dans les 10 / 50 premières communes de l'année
(fin des naissances à domicile, puis fermeture des petites maternités).
Côté décès, en miroir : la même chose pour la commune de décès, par année de décès :
le fichier nominal donne la commune, pas le type de lieu.

Piège évité : l'effectif par année de naissance varie énormément (le fichier ne contient que les morts de
1970-2025 : ~500 000 personnes nées en 1920, quelques milliers nées en 2005), et le nombre brut de communes
suit surtout cet effectif. On compte donc les communes distinctes dans un tirage de même taille pour chaque
année (--effectif, 3 000 par défaut, tirage reproductible), des deux côtés.
Paris, Lyon et Marseille sont comptées comme une seule commune (arrondissements regroupés).

Champ : nés en France (métropole et DOM) pour la naissance ; morts en France pour le décès ;
commune résolue au COG 2026. Naissance : 1890-1995 par défaut (après, seuls les morts jeunes sont
dans le fichier). Décès : 1972-2025 (couverture incomplète en 1970-1971).

  py -3.12 src/V5_maternites.py
  py -3.12 src/V5_maternites.py --effectif 5000 --de 1900 --a 2010
Sortie : sorties/V5_maternites/V5_maternites.html (+ .png si kaleido) et CSV
"""
import argparse
import os

from commun import config, chemin, connexion, sql_path, exiger, Chrono

NOMS_MERES = {"75056": "Paris", "69123": "Lyon", "13055": "Marseille"}
DECES_DE, DECES_A = 1972, 2025


def com_mere(col):
    return f"""CASE WHEN {col} LIKE '751%' AND {col} <> '75100' THEN '75056'
              WHEN {col} LIKE '6938%' THEN '69123'
              WHEN {col} LIKE '132%' THEN '13055'
              ELSE {col} END"""


def indicateurs(con, table, K):
    """Table (id, an, com, dep) -> indicateurs par année + top 10 par décennie."""
    an = con.execute(f"""
        WITH c AS (SELECT an, com, count(*) AS nb FROM {table} GROUP BY ALL),
        r AS (SELECT *, row_number() OVER (PARTITION BY an ORDER BY nb DESC, com) AS rang,
                     sum(nb) OVER (PARTITION BY an ORDER BY nb DESC, com) AS cumul,
                     sum(nb) OVER (PARTITION BY an) AS total FROM c)
        SELECT an AS annee, any_value(total)::BIGINT AS effectif, count(*) AS communes_brut,
               100.0 * sum(nb) FILTER (WHERE rang <= 10) / any_value(total) AS part_top10,
               100.0 * sum(nb) FILTER (WHERE rang <= 50) / any_value(total) AS part_top50,
               count(*) FILTER (WHERE cumul - nb < total / 2.0) AS communes_pour_50pct
        FROM r GROUP BY an ORDER BY an""").df()
    # communes distinctes à effectif égal : K personnes par année (ordre pseudo-aléatoire fixe)
    tir = con.execute(f"""
        WITH s AS (SELECT an, com, row_number() OVER (PARTITION BY an ORDER BY hash(id)) AS k FROM {table})
        SELECT an AS annee, count(DISTINCT com) AS communes_tirage FROM s WHERE k <= {K} GROUP BY an""").df()
    an = an.merge(tir, on="annee", how="left")
    an.loc[an.effectif < K, "communes_tirage"] = None
    top = con.execute(f"""
        WITH c AS (SELECT (an // 10 * 10) AS decennie, com, any_value(dep) AS dep, count(*) AS nb FROM {table} GROUP BY ALL),
        r AS (SELECT *, 100.0 * nb / sum(nb) OVER (PARTITION BY decennie) AS part,
                     row_number() OVER (PARTITION BY decennie ORDER BY nb DESC, com) AS rang FROM c)
        SELECT decennie, rang, com, dep, nb, round(part, 2) AS part_pct FROM r WHERE rang <= 10 ORDER BY 1, 2""").df()
    return an.round(2), top


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--effectif", type=int, default=3000, help="taille du tirage par année")
    ap.add_argument("--de", type=int, default=1890, help="première année de naissance")
    ap.add_argument("--a", type=int, default=1995, help="dernière année de naissance (après, seuls les morts jeunes sont dans le fichier)")
    a = ap.parse_args()
    import pandas as pd

    cfg = config()
    base = cfg["chemins"]["base"]
    src = os.path.join(base, "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", "V5_maternites")
    con = connexion(cfg)
    ch = Chrono("V5 : concentration des lieux de naissance et de décès")
    K = a.effectif
    pq = f"read_parquet('{sql_path(src)}')"

    con.execute(f"""CREATE OR REPLACE TEMP TABLE n AS
        SELECT id, annee_naiss AS an, {com_mere('com_naiss')} AS com, dep_naiss AS dep FROM {pq}
        WHERE com_naiss IS NOT NULL AND NOT coalesce(ne_etranger, true)
          AND annee_naiss BETWEEN {a.de} AND {a.a}""")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE m AS
        SELECT id, annee_deces AS an, {com_mere('com_deces')} AS com, dep_deces AS dep FROM {pq}
        WHERE com_deces IS NOT NULL AND com_deces NOT LIKE '99%'
          AND annee_deces BETWEEN {DECES_DE} AND {DECES_A}""")

    libs = {}
    pp = os.path.join(base, "passage_cog.csv")
    if os.path.exists(pp):
        p = pd.read_csv(pp, dtype=str).dropna(subset=["code_2026", "libelle"])
        libs = dict(zip(p.code_2026, p.libelle))
    libs.update(NOMS_MERES)

    res = {}
    for cle, table, nom in (("naissance", "n", "naissances"), ("deces", "m", "décès")):
        an, top = indicateurs(con, table, K)
        top["commune"] = [libs.get(c, c) for c in top.com]
        an.rename(columns={"annee": f"annee_{cle}"}).to_csv(os.path.join(out, f"V5_{cle}_par_annee.csv"), index=False)
        top.to_csv(os.path.join(out, f"V5_{cle}_top10_decennie.csv"), index=False)
        petites = an[an.effectif < K].annee.tolist()
        if petites:
            print(f"{nom} : années avec moins de {K:,} personnes (pas de tirage) : {petites}")
        print(f"\n{nom.capitalize()} (une ligne sur 10) :")
        print(an.iloc[::10].to_string(index=False))
        res[cle] = (an, top)

    graphe(res, K, a, os.path.join(out, "V5_maternites.html"))
    ch.fin()


def graphe(res, K, a, path):
    import plotly.graph_objects as go
    BLEU, ORANGE, TXT, TXT2 = "#257de0", "#f47230", "#191919", "#666"
    COUL = {"naissance": BLEU, "deces": ORANGE}
    NOM = {"naissance": "Communes de naissance (par année de naissance)",
           "deces": "Communes de décès (par année de décès)"}
    COURT = {"naissance": "naissances", "deces": "décès"}
    lay = dict(template="simple_white", separators=", ", font=dict(family="system-ui, sans-serif", size=13, color=TXT),
               margin=dict(l=70, r=30, t=90, b=60), hovermode="x unified")

    def nb(v):
        return f"{int(v):,}".replace(",", " ")

    def pc(v):
        return f"{v:.1f} %".replace(".", ",")

    # Fig. 1 : communes distinctes à effectif égal, naissance et décès sur le même axe calendaire
    f1 = go.Figure()
    for cle in ("naissance", "deces"):
        t = res[cle][0].dropna(subset=["communes_tirage"])
        f1.add_trace(go.Scatter(
            x=t.annee, y=t.communes_tirage, mode="lines", line=dict(color=COUL[cle], width=2.5), name=NOM[cle],
            customdata=[[nb(x), nb(y)] for x, y in zip(t.effectif, t.communes_brut)],
            hovertemplate=f"{COURT[cle]} : <b>%{{y:,.0f}}</b> communes"
                          f"<br>(%{{customdata[0]}} {COURT[cle]} dans le fichier, %{{customdata[1]}} communes en tout)<extra></extra>"))
    f1.update_layout(**lay, height=500,
        title=dict(text="On naît et on meurt dans de moins en moins de communes<br>"
                        f"<sup style='color:{TXT2}'>Nombre de communes différentes parmi {nb(K)} personnes tirées au sort "
                        f"par année. Paris, Lyon, Marseille = une commune.</sup>"),
        xaxis=dict(title="Année (de naissance en bleu, de décès en orange)", dtick=10),
        yaxis=dict(title="Communes distinctes", rangemode="tozero", gridcolor="#eeeeee", showgrid=True),
        legend=dict(orientation="h", x=0, y=-0.18))

    # Fig. 2 : part des 10 / 50 premières communes de l'année
    f2 = go.Figure()
    for cle in ("naissance", "deces"):
        an = res[cle][0]
        for col, k, dash in (("part_top50", 50, "solid"), ("part_top10", 10, "dot")):
            f2.add_trace(go.Scatter(x=an.annee, y=an[col], mode="lines", line=dict(color=COUL[cle], width=2.5, dash=dash),
                                    name=f"{COURT[cle].capitalize()} : {k} premières communes",
                                    hovertemplate=f"{COURT[cle]}, top {k} : %{{y:.1f}} %<extra></extra>"))
    f2.update_layout(**lay, height=500,
        title=dict(text="Les grandes villes captent les naissances, puis les décès<br>"
                        f"<sup style='color:{TXT2}'>Part de l'année dans les 10 (pointillés) et 50 (trait plein) communes "
                        "qui en comptent le plus (classement refait chaque année).</sup>"),
        xaxis=dict(title="Année", dtick=10),
        yaxis=dict(title="Part", ticksuffix=" %", rangemode="tozero", gridcolor="#eeeeee", showgrid=True),
        legend=dict(orientation="h", x=0, y=-0.18))

    def tableau(top):
        decs = sorted(top.decennie.unique())
        lignes = ["<table><tr><th>Rang</th>" + "".join(f"<th>{d}s</th>" for d in decs) + "</tr>"]
        for r in range(1, 11):
            cel = []
            for d in decs:
                x = top[(top.decennie == d) & (top.rang == r)]
                cel.append(f"<td>{x.commune.iloc[0]} <span style='color:{TXT2}'>{pc(x.part_pct.iloc[0])}</span></td>" if len(x) else "<td></td>")
            lignes.append(f"<tr><td>{r}</td>" + "".join(cel) + "</tr>")
        return "\n".join(lignes) + "</table>"

    cfg_png = dict(toImageButtonOptions=dict(format="png", filename="V5_maternites", width=1200, height=600, scale=2))
    html = ["<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>V5 : Maternités, où meurt-on ?</title>",
            "<style>body{font-family:system-ui,sans-serif;max-width:1200px;margin:24px auto;padding:0 16px;color:#191919}"
            "p{color:#444;line-height:1.5}table{border-collapse:collapse;font-size:12px;margin:12px 0;display:block;overflow-x:auto}"
            "th,td{padding:4px 8px;text-align:left;white-space:nowrap;border-bottom:1px solid #eee}</style></head><body>",
            "<h1>Naître et mourir à l'hôpital : la concentration des lieux</h1>",
            f"<p>La commune de naissance inscrite à l'état civil est celle de l'accouchement, la commune de décès celle où "
            f"l'on meurt. Tant qu'on naissait et mourait à la maison, il y avait presque autant de lieux que de villages. "
            f"Avec la maternité, puis l'hôpital et l'EHPAD, naissances et décès se regroupent dans les communes équipées. "
            f"Le fichier ne donne que la commune, pas le type de lieu (hôpital, domicile, EHPAD).</p>"
            f"<p>Bleu : par année de naissance, {a.de}-{a.a} (au-delà, le fichier ne contient que des personnes mortes jeunes). "
            f"Orange : par année de décès, {DECES_DE}-{DECES_A} (couverture incomplète en 1970-1971). Les effectifs varient "
            f"beaucoup d'une année de naissance à l'autre : la première courbe compte donc les communes distinctes parmi "
            f"{nb(K)} personnes tirées au sort par année.</p>",
            f1.to_html(full_html=False, include_plotlyjs=True, config=cfg_png),
            f2.to_html(full_html=False, include_plotlyjs=False, config=cfg_png),
            "<h2>Les dix premières communes de naissance par décennie</h2>", tableau(res["naissance"][1]),
            "<h2>Les dix premières communes de décès par décennie</h2>", tableau(res["deces"][1]),
            "<p style='font-size:12px;color:#666'>Source : INSEE, fichier des personnes décédées 1970-2025. "
            "Commune résolue au COG 2026 ; naissances à l'étranger et décès à l'étranger exclus. Données : "
            "V5_naissance_par_annee.csv, V5_deces_par_annee.csv, V5_*_top10_decennie.csv.</p>",
            "</body></html>"]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(html))
    print(f"\n-> {path}")
    for fig, suff in ((f1, "_communes"), (f2, "_concentration")):
        png = path.replace(".html", suff + ".png")
        try:
            fig.write_image(png, width=1200, height=600, scale=2)
            print(f"-> {png}")
        except Exception as e:
            print(f"PNG non écrit ({e}). Pour l'avoir : py -3.12 -m pip install kaleido")
            break


if __name__ == "__main__":
    main()
