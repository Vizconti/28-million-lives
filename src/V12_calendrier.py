#!/usr/bin/env python3
"""V12. Le calendrier de la mort : chaque jour de 1970 à 2025, décès observés rapportés à un attendu.

Attendu d'un jour = médiane des décès des mêmes jours calendaires (± 3 jours) des deux années
d'avant et des deux années d'après. La canicule d'août 2003, le printemps 2020 et les grandes
grippes ressortent en rouge. Décès à date complète, tous lieux de naissance.

  py -3.12 src/V12_calendrier.py
Sorties : sorties/V12_calendrier/ (V12_jours.csv, V12_calendrier.html)
"""
import os

from commun import config, chemin, connexion, sql_path, exiger, Chrono


def main():
    cfg = config()
    src = os.path.join(cfg["chemins"]["base"], "deces.parquet")
    exiger(src, "src/10_ingestion.py")
    out = chemin(cfg, "sorties", "V12_calendrier")
    con = connexion(cfg)
    ch = Chrono("V12 : calendrier des décès")
    df = con.execute(f"""
        WITH j AS (SELECT date_deces d, count(*) n FROM read_parquet('{sql_path(src)}')
                   WHERE date_deces IS NOT NULL GROUP BY 1),
             bornes AS (SELECT min(year(d)) a0, max(d) dmax FROM j),
             cal AS (SELECT unnest(generate_series(make_date(a0,1,1), dmax, INTERVAL 1 DAY))::DATE d FROM bornes),
             ans AS (SELECT year(d) a FROM j GROUP BY 1 HAVING count(*) > 300),  -- années présentes dans data/raw
             c AS (SELECT cal.d, coalesce(j.n, 0) n FROM cal LEFT JOIN j USING (d) WHERE year(cal.d) IN (SELECT a FROM ans)),
             att AS (
               SELECT a.d, median(b.n) att
               FROM c a JOIN c b
                 ON abs(year(b.d) - year(a.d)) BETWEEN 1 AND 2
                AND abs(date_diff('day', b.d, a.d + to_years((year(b.d) - year(a.d))::INTEGER))) <= 3
               GROUP BY 1)
        SELECT c.d AS date, year(c.d) annee, dayofyear(c.d) jour, c.n AS deces, round(att.att, 1) attendu,
               round(c.n / att.att, 3) ratio
        FROM c JOIN att USING (d) ORDER BY 1""").df()
    df.to_csv(os.path.join(out, "V12_jours.csv"), index=False)
    print(f"{len(df):,} jours ; 10 jours les plus au-dessus de l'attendu :")
    print(df.nlargest(10, "ratio")[["date", "deces", "attendu", "ratio"]].to_string(index=False))

    import numpy as np
    import plotly.graph_objects as go
    piv = df.pivot(index="annee", columns="jour", values="ratio")
    dates = df.pivot(index="annee", columns="jour", values="date").astype(str)
    dec = df.pivot(index="annee", columns="jour", values="deces")
    z = np.log2(np.clip(piv.values.astype(float), 0.5, 2))
    fig = go.Figure(go.Heatmap(
        z=z, x=piv.columns, y=piv.index.astype(str), zmin=-0.6, zmax=0.6, zmid=0,
        colorscale=[[0, "#2a6fc0"], [0.5, "#f2f2f2"], [1, "#c8352f"]],
        customdata=np.dstack([dates.values, dec.values, piv.values]),
        hovertemplate="%{customdata[0]}<br>%{customdata[1]:,} décès<br>indice %{customdata[2]:.2f}<extra></extra>",
        colorbar=dict(title="observé /<br>attendu", tickvals=[-0.585, -0.263, 0, 0.263, 0.585],
                      ticktext=["×0,67", "×0,83", "×1", "×1,2", "×1,5"])))
    mois = [1, 32, 60, 91, 121, 152, 182, 213, 244, 274, 305, 335]
    fig.update_layout(template="simple_white", separators=", ", height=260 + 14 * len(piv), font=dict(family="system-ui, sans-serif", size=12),
        title=dict(text="Le calendrier de la mort, 1970-2025<br><sup style='color:#666'>Décès du jour rapportés à la moyenne des mêmes jours "
                        "des années voisines ; rouge = surmortalité</sup>"),
        xaxis=dict(tickvals=mois, ticktext=["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]),
        yaxis=dict(autorange="reversed", type="category"), margin=dict(l=50, r=20, t=80, b=40))
    p = os.path.join(out, "V12_calendrier.html")
    fig.write_html(p, include_plotlyjs=True)
    print(f"-> {p}")
    ch.fin()


if __name__ == "__main__":
    main()
