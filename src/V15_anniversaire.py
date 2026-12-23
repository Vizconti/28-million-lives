#!/usr/bin/env python3
"""V15. Meurt-on plus souvent le jour de son anniversaire ?

Pour chaque décès à date complète : écart en jours entre la date de décès et l'anniversaire le
plus proche (-182 … +182, 0 = le jour même). L'attendu « au hasard » est obtenu par permutation :
on redistribue les dates de naissance (jour, mois) entre personnes du même sexe, de la même
année de décès et de la même décennie de naissance, ce qui garde intactes la saisonnalité des
naissances et celle des décès. Rapport observé / attendu = effet anniversaire.

Champ : nés en France, date de naissance et de décès complètes, décédés à 1 an ou plus
(les décès de nourrissons sont par construction proches de la naissance), hors nés un 29 février.
Les nés un 1er janvier sont gardés mais testés à part (dates parfois reconstituées).

  py -3.12 src/V15_anniversaire.py
Sorties : sorties/V15_anniversaire/ (CSV + V15_anniversaire.html)
"""
import math
import os

from commun import config, chemin, connexion, sql_path, exiger, Chrono

DECAL = """CASE
  WHEN abs(date_diff('day', make_date(year({dd}), {m}, {j}), {dd})) <= abs(date_diff('day', make_date(year({dd})-1, {m}, {j}), {dd}))
   AND abs(date_diff('day', make_date(year({dd}), {m}, {j}), {dd})) <= abs(date_diff('day', make_date(year({dd})+1, {m}, {j}), {dd}))
       THEN date_diff('day', make_date(year({dd}), {m}, {j}), {dd})
  WHEN abs(date_diff('day', make_date(year({dd})-1, {m}, {j}), {dd})) < abs(date_diff('day', make_date(year({dd})+1, {m}, {j}), {dd}))
       THEN date_diff('day', make_date(year({dd})-1, {m}, {j}), {dd})
  ELSE date_diff('day', make_date(year({dd})+1, {m}, {j}), {dd}) END"""

GROUPES = {
    "Ensemble": "'Ensemble'",
    "Sexe": "CASE sexe WHEN 1 THEN 'Hommes' WHEN 2 THEN 'Femmes' ELSE 'Inconnu' END",
    "Âge au décès": """CASE WHEN age_deces < 40 THEN '1-39 ans' WHEN age_deces < 65 THEN '40-64 ans'
                         WHEN age_deces < 85 THEN '65-84 ans' ELSE '85 ans et plus' END""",
    "Décennie de décès": "(annee_deces // 10 * 10)::VARCHAR || 's'",
    "Né un 1er janvier": "CASE WHEN mois_naiss = 1 AND jour_naiss = 1 THEN 'oui' ELSE 'non' END",
}


def main():
    cfg = config()
    p = cfg["v15"]
    src = os.path.join(cfg["chemins"]["base"], "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", "V15_anniversaire")
    con = connexion(cfg)
    ch = Chrono("V15 : décès et anniversaire")
    gsel = ", ".join(f"{expr} AS g{i}" for i, expr in enumerate(GROUPES.values()))
    con.execute(f"""CREATE OR REPLACE TEMP TABLE champ AS
        SELECT id, date_deces AS dd, mois_naiss AS m, jour_naiss AS j,
               sexe || '-' || annee_deces || '-' || (annee_naiss // 10) AS strate, {gsel}
        FROM read_parquet('{sql_path(src)}')
        WHERE date_naiss IS NOT NULL AND date_deces IS NOT NULL AND age_deces >= 1
          AND NOT coalesce(ne_etranger, true) AND NOT (mois_naiss = 2 AND jour_naiss = 29)""")
    n = con.execute("SELECT count(*) FROM champ").fetchone()[0]
    print(f"Champ : {n:,} décès")
    gcols = ", ".join(f"g{i}" for i in range(len(GROUPES)))
    con.execute(f"CREATE OR REPLACE TEMP TABLE obs AS SELECT {DECAL.format(dd='dd', m='m', j='j')} AS decal, {gcols} FROM champ")

    con.execute(f"CREATE OR REPLACE TEMP TABLE att (decal INTEGER, {', '.join(f'g{i} VARCHAR' for i in range(len(GROUPES)))})")
    K = int(p["permutations"])
    for k in range(K):
        con.execute(f"SELECT setseed({(float(p['graine']) + k / (K + 1)) % 1})")
        con.execute(f"""INSERT INTO att
            WITH a AS (SELECT dd, strate, {gcols}, row_number() OVER (PARTITION BY strate ORDER BY r) rn
                       FROM (SELECT *, random() r FROM champ)),
                 b AS (SELECT m, j, strate, row_number() OVER (PARTITION BY strate ORDER BY r) rn
                       FROM (SELECT m, j, strate, random() r FROM champ))
            SELECT {DECAL.format(dd='a.dd', m='b.m', j='b.j')}, {', '.join(f'a.g{i}' for i in range(len(GROUPES)))}
            FROM a JOIN b USING (strate, rn)""")
        print(f"  permutation {k + 1}/{K}")

    # 1. profil complet autour de l'anniversaire
    prof = con.execute(f"""
        WITH o AS (SELECT decal, count(*) obs FROM obs GROUP BY 1),
             e AS (SELECT decal, count(*) / {K} att FROM att GROUP BY 1)
        SELECT decal, coalesce(obs, 0) obs, round(att, 1) att, round(obs / att, 4) ratio
        FROM o FULL JOIN e USING (decal) WHERE abs(decal) <= 182 ORDER BY decal""").df()
    prof.to_csv(os.path.join(out, "V15_profil_365j.csv"), index=False)

    # 2. jour J par sous-groupe
    lignes = []
    for i, (nom, _) in enumerate(GROUPES.items()):
        df = con.execute(f"""
            WITH o AS (SELECT g{i} AS modalite, count(*) FILTER (WHERE decal = 0) obs, count(*) total FROM obs GROUP BY 1),
                 e AS (SELECT g{i} AS modalite, count(*) FILTER (WHERE decal = 0) / {K} att FROM att GROUP BY 1)
            SELECT modalite, total, obs, att FROM o JOIN e USING (modalite) ORDER BY modalite""").fetchall()
        for mod, total, obs, att in df:
            r = obs / att if att else float("nan")
            se = 1.96 / math.sqrt(obs) if obs else float("nan")
            lignes.append(dict(groupe=nom, modalite=mod, deces=total, obs_jour_J=obs, att_jour_J=round(att, 1),
                               ratio=round(r, 4), ic95_bas=round(r * math.exp(-se), 4), ic95_haut=round(r * math.exp(se), 4)))
    import pandas as pd
    sg = pd.DataFrame(lignes)
    sg.to_csv(os.path.join(out, "V15_jour_J_sous_groupes.csv"), index=False)
    print(sg.to_string(index=False))
    j0 = prof[prof.decal == 0].iloc[0]
    print(f"\nJour J : {int(j0.obs):,} décès observés, {j0.att:,.0f} attendus, rapport {j0.ratio:.3f}")
    graphe(prof, sg, n, int(p["fenetre"]), os.path.join(out, "V15_anniversaire.html"))
    ch.fin()


def fr(x, d=0):
    """Nombre au format français : espace des milliers, virgule décimale."""
    return f"{x:,.{d}f}".replace(",", "\u202f").replace(".", ",")


def graphe(prof, sg, n, fen, path):
    import plotly.graph_objects as go
    GRIS, BLEU, TXT, TXT2 = "#c3c3c3", "#257de0", "#191919", "#666666"
    j0 = prof[prof.decal == 0].iloc[0]
    exces = 100 * (j0.ratio - 1)
    lay = dict(template="simple_white", separators=", ", font=dict(family="system-ui, sans-serif", color=TXT, size=13),
               margin=dict(l=60, r=30, t=70, b=50), hoverlabel=dict(bgcolor="white"))

    w = prof[prof.decal.abs() <= fen]
    f1 = go.Figure(go.Bar(
        x=w.decal, y=100 * w.ratio, marker_color=[BLEU if d == 0 else GRIS for d in w.decal],
        marker_line_width=0, customdata=w[["obs", "att"]],
        hovertemplate="J%{x:+d}<br>%{y:.1f} (base 100 = hasard)<br>observés : %{customdata[0]:,}<br>attendus : %{customdata[1]:,.0f}<extra></extra>"))
    f1.add_hline(y=100, line=dict(color=TXT2, width=1, dash="dot"))
    lo = min(95, 100 * w.ratio.min() - 1)
    f1.update_layout(**lay, height=460, bargap=0.15,
        title=dict(text=f"Décès autour de l'anniversaire : {'+' if exces >= 0 else ''}{fr(exces, 1)} % le jour J<br>"
                        f"<sup style='color:{TXT2}'>Rapport observé / attendu au hasard (base 100), {fr(n)} décès de personnes nées en France, 1970-2025</sup>"),
        xaxis=dict(title="Jours par rapport à l'anniversaire", dtick=5, zeroline=False),
        yaxis=dict(title="Indice (100 = hasard)", range=[lo, max(105, 100 * w.ratio.max() + 2)], showgrid=True, gridcolor="#eeeeee"))

    full = prof[prof.decal.abs() <= 182]
    theta = full.decal * 360 / 365
    f2 = go.Figure(go.Barpolar(
        r=100 * full.ratio, theta=theta, width=360 / 365,
        marker_color=[BLEU if d == 0 else GRIS for d in full.decal], marker_line_width=0,
        customdata=full[["decal", "obs", "att"]],
        hovertemplate="J%{customdata[0]:+d}<br>indice %{r:.1f}<br>observés : %{customdata[1]:,}<extra></extra>"))
    f2.update_layout(**lay, height=560, showlegend=False,
        title=dict(text="L'année vue depuis l'anniversaire<br><sup style='color:#666'>Chaque rayon = un jour ; en haut, le jour J ; indice 100 = hasard</sup>"),
        polar=dict(radialaxis=dict(range=[lo, 100 * full.ratio.max() + 1], showticklabels=True, gridcolor="#eeeeee"),
                   angularaxis=dict(rotation=90, direction="clockwise", tickvals=[0, 90, 180, 270],
                                    ticktext=["anniversaire", "+3 mois", "±6 mois", "-3 mois"])))

    sg = sg[sg.obs_jour_J >= 100].copy()
    sg["lab"] = (sg.groupe + " : " + sg.modalite.astype(str)).where(sg.groupe != "Ensemble", "Ensemble")
    sg = sg.iloc[::-1]
    f3 = go.Figure(go.Scatter(
        x=100 * sg.ratio, y=sg.lab, mode="markers", marker=dict(size=9, color=BLEU, line=dict(width=2, color="white")),
        error_x=dict(type="data", symmetric=False, array=100 * (sg.ic95_haut - sg.ratio),
                     arrayminus=100 * (sg.ratio - sg.ic95_bas), color=BLEU, thickness=2, width=0),
        customdata=sg[["obs_jour_J", "att_jour_J", "deces"]],
        hovertemplate="%{y}<br>indice jour J : %{x:.1f}<br>observés : %{customdata[0]:,}, attendus : %{customdata[1]:,.0f}<br>champ : %{customdata[2]:,} décès<extra></extra>"))
    f3.add_vline(x=100, line=dict(color=TXT2, width=1, dash="dot"))
    f3.update_layout(**lay, height=120 + 28 * len(sg),
        title=dict(text="Jour J selon le profil<br><sup style='color:#666'>Indice observé / attendu, intervalle de confiance à 95 %</sup>"),
        xaxis=dict(title="Indice jour J (100 = hasard)", showgrid=True, gridcolor="#eeeeee"), yaxis=dict(title=None))

    html = ["<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>V15. Mourir le jour de son anniversaire</title>",
            "<style>body{font-family:system-ui,sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;color:#191919}"
            "p{color:#444;line-height:1.5}</style></head><body>",
            "<h1>Mourir le jour de son anniversaire</h1>",
            f"<p>Le jour de leur anniversaire, on observe <b>{fr(j0.obs)}</b> décès contre <b>{fr(j0.att)}</b> attendus si la date de "
            f"décès était indépendante de la date de naissance, soit un indice de <b>{fr(100 * j0.ratio, 1)}</b> (100 = hasard). L'attendu est calculé en "
            "redistribuant au hasard les dates de naissance entre personnes du même sexe, de la même année de décès et de la même "
            "décennie de naissance : la saisonnalité des naissances et des décès est donc neutralisée.</p>"]
    for k, f in enumerate((f1, f2, f3)):
        html.append(f.to_html(full_html=False, include_plotlyjs=True if k == 0 else False))
    html.append("<p style='font-size:12px;color:#666'>Source : INSEE, fichier des personnes décédées 1970-2025. Champ : nés en France, "
                "dates complètes, décédés à 1 an ou plus, hors nés un 29 février. Données dans V15_profil_365j.csv et "
                "V15_jour_J_sous_groupes.csv.</p></body></html>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(html))
    print(f"-> {path}")


if __name__ == "__main__":
    main()
