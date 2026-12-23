#!/usr/bin/env python3
"""V15b. L'effet anniversaire selon l'âge au décès : une courbe en U ?

Pour chaque âge, rapport entre les décès survenus le jour même de l'anniversaire et ceux
qu'on attendrait si date de naissance et date de décès étaient indépendantes. Ruban = IC 95 %.

Pourquoi pas simplement l'attendu de V15 découpé par âge : l'âge au décès dépend lui-même de la
date d'anniversaire. Quand la mortalité varie vite avec l'âge (petite enfance, grand âge), le
nombre de décès à l'âge exact a (le jour J) diffère de la moyenne de l'année d'âge, et
l'attendu « au hasard » par âge est biaisé de plusieurs % (testé sur données simulées sans
aucun effet : +12 % à 1-4 ans, −5 à −9 % vers 75-87 ans, +7 à +11 % vers 94-97 ans).

Méthode retenue (double rapport) :
  1. âge = âge atteint à l'anniversaire le plus proche du décès (le jour J appartient à l'âge a,
     les jours voisins aussi) ;
  2. référence = décès des jours voisins de l'anniversaire (couronne de `couronne_min` à
     `couronne_max` jours avant et après) : la pente de la mortalité avec l'âge s'annule par symétrie ;
  3. correction calendaire : on multiplie par le rapport entre l'attendu exact du jour J et celui
     des jours de la couronne, calculés comme dans V15 (dates de naissance redistribuées au hasard
     entre personnes de même sexe, même année de décès, même décennie de naissance, mais en
     espérance exacte plutôt que par tirages). Cela neutralise la saisonnalité et les
     concentrations de dates (1er du mois…).
  attendu(J) = décès couronne × attendu_calendaire(J) / attendu_calendaire(couronne)
  IC 95 % : log-normal, var = 1/observé(J) + 1/décès couronne (lois de Poisson).

Courbe : moyenne mobile sur `lissage` années d'âge (effectifs cumulés sur la fenêtre, donc IC exact ;
fenêtre élargie là où les décès sont rares). Points gris : âges bruts, regroupés jusqu'à
`attendu_min` décès attendus le jour J. Les points lissés voisins partagent des décès : le ruban
vaut point par point, pas pour la courbe entière.
Le CSV donne aussi `ratio_v15` (méthode V15 brute) pour comparer.

Champ : nés en France, dates complètes, âge ≥ 1 an, hors nés un 29 février, par défaut hors nés
un 1er janvier (dates parfois reconstituées) et décès à partir de 1973 (fichier incomplet avant).

  py -3.12 src/V15b_anniversaire_age.py
Sorties : sorties/V15b_anniversaire_age/ (CSV + V15b_anniversaire_age.html)
"""
import math
import os

from commun import config, chemin, connexion, sql_path, exiger, Chrono

DEFAUTS = dict(attendu_min=400, age_max=105, exclure_1er_janvier=True, annee_min=1973,
               couronne_min=4, couronne_max=30, lissage=5)
TRANCHES_EN = [(1, 29, "1-29"), (30, 49, "30-49"), (50, 69, "50-69"), (70, 84, "70-84"), (85, 100, "85-100")]
TRANCHES = [(1, 39, "1-39 ans"), (40, 64, "40-64 ans"), (65, 84, "65-84 ans"), (85, 200, "85 ans et plus")]
SOMMES = ["deces", "obs", "couronne", "att_j", "att_couronne", "att_v15"]

# écart signé (jours) entre le décès et l'anniversaire le plus proche, repris de V15
DECAL = """CASE
  WHEN abs(date_diff('day', make_date(year(dd), m, j), dd)) <= abs(date_diff('day', make_date(year(dd)-1, m, j), dd))
   AND abs(date_diff('day', make_date(year(dd), m, j), dd)) <= abs(date_diff('day', make_date(year(dd)+1, m, j), dd))
       THEN date_diff('day', make_date(year(dd), m, j), dd)
  WHEN abs(date_diff('day', make_date(year(dd)-1, m, j), dd)) < abs(date_diff('day', make_date(year(dd)+1, m, j), dd))
       THEN date_diff('day', make_date(year(dd)-1, m, j), dd)
  ELSE date_diff('day', make_date(year(dd)+1, m, j), dd) END"""


def main():
    cfg = config()
    p = {**DEFAUTS, **cfg.get("v15b", {})}
    src = os.path.join(cfg["chemins"]["base"], "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", "V15b_anniversaire_age")
    con = connexion(cfg)
    ch = Chrono("V15b : effet anniversaire par âge")
    k0, k1, amax = int(p["couronne_min"]), int(p["couronne_max"]), int(p["age_max"])

    filtre_1j = "AND NOT (mois_naiss = 1 AND jour_naiss = 1)" if p["exclure_1er_janvier"] else ""
    con.execute(f"""CREATE OR REPLACE TEMP TABLE base AS
        SELECT date_deces AS dd, mois_naiss AS m, jour_naiss AS j, sexe, annee_naiss,
               sexe || '-' || annee_deces || '-' || (annee_naiss // 10) AS strate
        FROM read_parquet('{sql_path(src)}')
        WHERE date_naiss IS NOT NULL AND date_deces IS NOT NULL AND age_deces >= 0
          AND annee_deces >= {int(p['annee_min'])}
          AND NOT coalesce(ne_etranger, true) AND NOT (mois_naiss = 2 AND jour_naiss = 29) {filtre_1j}""")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE champ AS
        SELECT *, least(year(dd - decal) - annee_naiss, {amax}) AS age
        FROM (SELECT *, ({DECAL})::INTEGER AS decal FROM base)
        WHERE year(dd - decal) - annee_naiss >= 1""")
    n = con.execute("SELECT count(*) FROM champ").fetchone()[0]
    print(f"Champ : {n:,} décès")

    # observé : jour J et couronne, par sexe et âge
    obs = con.execute(f"""SELECT sexe, age, count(*) AS deces,
               count(*) FILTER (WHERE decal = 0) AS obs,
               count(*) FILTER (WHERE abs(decal) BETWEEN {k0} AND {k1}) AS couronne
        FROM champ GROUP BY ALL""").df()

    # attendu calendaire exact pour chaque décalage k : P(naissance le jour-mois de dd - k) dans la strate
    att = con.execute(f"""
        WITH freq AS (SELECT strate, m, j, count(*) AS nb FROM champ GROUP BY ALL),
             tot  AS (SELECT strate, count(*) AS nt FROM champ GROUP BY 1),
             agg  AS (SELECT strate, sexe, age, dd, count(*) AS c FROM champ GROUP BY ALL),
             ks   AS (SELECT unnest(range(-{k1}, {k1} + 1))::INTEGER AS k),
             x    AS (SELECT a.sexe, a.age, ks.k, a.c * coalesce(f.nb, 0) / t.nt AS e
                      FROM agg a CROSS JOIN ks JOIN tot t USING (strate)
                      LEFT JOIN freq f ON f.strate = a.strate AND f.m = month(a.dd - ks.k) AND f.j = day(a.dd - ks.k)
                      WHERE ks.k = 0 OR abs(ks.k) >= {k0})
        SELECT sexe, age, sum(e) FILTER (WHERE k = 0) AS att_j,
               sum(e) FILTER (WHERE k <> 0) AS att_couronne
        FROM x GROUP BY ALL""").df()
    # attendu V15 brut (âge en années révolues), pour comparaison
    v15 = con.execute("""
        WITH freq AS (SELECT strate, m, j, count(*) AS nb FROM champ GROUP BY ALL),
             tot  AS (SELECT strate, count(*) AS nt FROM champ GROUP BY 1)
        SELECT c.sexe, least(c.age - (c.decal < 0)::INTEGER, 200) AS age_revolu,
               count(*) FILTER (WHERE c.decal = 0) AS obs_v15, sum(coalesce(f.nb, 0) / t.nt) AS att_v15
        FROM champ c JOIN tot t USING (strate)
        LEFT JOIN freq f ON f.strate = c.strate AND f.m = month(c.dd) AND f.j = day(c.dd)
        GROUP BY ALL""").df().rename(columns={"age_revolu": "age"})

    import pandas as pd
    brut = obs.merge(att, on=["sexe", "age"], how="left").merge(
        v15[["sexe", "age", "att_v15"]], on=["sexe", "age"], how="left").fillna(0)
    for c in ("deces", "obs", "couronne"):
        brut[c] = brut[c].astype("int64")
    for c in ("att_j", "att_couronne", "att_v15"):
        brut[c] = brut[c].astype(float)
    groupes = {"Ensemble": brut.groupby("age", as_index=False)[SOMMES].sum(),
               "Hommes": brut[brut.sexe == 1].drop(columns="sexe"),
               "Femmes": brut[brut.sexe == 2].drop(columns="sexe")}
    courbes = pd.concat([regrouper(df, float(p["attendu_min"]), amax).assign(groupe=g)
                         for g, df in groupes.items()], ignore_index=True)
    courbes.to_csv(os.path.join(out, "V15b_ratio_par_age.csv"), index=False)
    lisse = pd.concat([lisser(df, int(p["lissage"]), float(p["attendu_min"]), amax).assign(groupe=g)
                       for g, df in groupes.items()], ignore_index=True)
    lisse.to_csv(os.path.join(out, "V15b_ratio_lisse.csv"), index=False)

    synth = []
    for g, df in groupes.items():
        for a0, a1, lab in TRANCHES + [(1, 999, "Tous âges")]:
            s = df[(df.age >= a0) & (df.age <= a1)][SOMMES].sum()
            synth.append(dict(groupe=g, tranche=lab, **ligne(s)))
    synth = pd.DataFrame(synth)
    synth.to_csv(os.path.join(out, "V15b_synthese_tranches.csv"), index=False)
    print(synth[["groupe", "tranche", "deces", "obs", "att", "ratio", "ic95_bas", "ic95_haut", "ratio_v15"]].to_string(index=False))

    graphe(courbes, lisse, synth, n, p, os.path.join(out, "V15b_anniversaire_age.html"))
    reddit(groupes, n, p, os.path.join(out, "V15b_reddit_en.html"))
    composite(groupes, n, p, os.path.join(out, "V15b_reddit_composite.html"))
    ch.fin()


def ligne(s):
    """Double rapport et IC 95 % à partir des sommes d'une classe."""
    o, cour = float(s["obs"]), float(s["couronne"])
    att = cour * s["att_j"] / s["att_couronne"] if s["att_couronne"] and cour else float("nan")
    r = o / att if att and o else float("nan")
    se = math.sqrt(1 / o + 1 / cour) if o and cour else float("nan")
    return dict(deces=int(s["deces"]), obs=int(o), att=round(att, 1), ratio=round(r, 4),
                ic95_bas=round(r * math.exp(-1.96 * se), 4), ic95_haut=round(r * math.exp(1.96 * se), 4),
                couronne=int(cour), ratio_v15=round(o / s["att_v15"], 4) if s["att_v15"] else float("nan"))


def regrouper(df, attendu_min, age_max):
    """Âges consécutifs fusionnés jusqu'à `attendu_min` décès attendus le jour J ; le reliquat final
    rejoint la classe précédente."""
    import pandas as pd
    df = df.sort_values("age")
    classes, cur = [], None
    for r in df.to_dict("records"):
        if cur is None:
            cur = dict(a0=r["age"], **{c: 0 for c in SOMMES})
        cur["a1"] = r["age"]
        for c in SOMMES:
            cur[c] += r[c]
        if cur["att_couronne"] and cur["couronne"] * cur["att_j"] / cur["att_couronne"] >= attendu_min:
            classes.append(cur)
            cur = None
    if cur is not None:
        if classes:
            classes[-1]["a1"] = cur["a1"]
            for c in SOMMES:
                classes[-1][c] += cur[c]
        else:
            classes.append(cur)
    rows = []
    for c in classes:
        lab = f"{c['a0']} ans" if c["a0"] == c["a1"] else f"{c['a0']}-{c['a1']} ans"
        if c["a1"] >= age_max:
            lab = f"{c['a0']} ans et plus"
        rows.append(dict(age_debut=c["a0"], age_fin=c["a1"], age_milieu=(c["a0"] + c["a1"]) / 2, classe=lab, **ligne(c)))
    return pd.DataFrame(rows)


def lisser(df, largeur, attendu_min, age_max):
    """Moyenne mobile sur `largeur` années d'âge centrées, calculée sur les effectifs cumulés de la
    fenêtre (donc IC exact de la fenêtre). Là où les décès sont rares (enfance), la fenêtre s'élargit
    jusqu'à `attendu_min` décès attendus le jour J, 41 ans au plus."""
    import pandas as pd
    t = df.set_index("age")[SOMMES].reindex(range(1, age_max + 1), fill_value=0)
    rows = []
    for a in range(1, age_max + 1):
        h = max(0, largeur // 2)
        while True:
            w = t.loc[max(1, a - h):min(age_max, a + h)].sum()
            e = w["couronne"] * w["att_j"] / w["att_couronne"] if w["att_couronne"] else 0
            if e >= attendu_min or h >= 20:
                break
            h += 1
        lo, hi = max(1, a - h), min(age_max, a + h)
        if w["obs"] == 0:
            continue
        rows.append(dict(age=a, fenetre=f"{lo}-{hi} ans" + (" et plus" if hi >= age_max else ""), **ligne(w)))
    return pd.DataFrame(rows)


def reddit(groupes, n, p, path):
    """Version anglaise simplifiée pour Reddit : excès de décès le jour J par grande tranche d'âge,
    barres + IC 95 %. Le titre est choisi d'après les résultats, jamais écrit d'avance."""
    import pandas as pd
    import plotly.graph_objects as go
    BLEU, GRIS, TXT, TXT2 = "#257de0", "#c3c3c3", "#191919", "#666666"
    df = groupes["Ensemble"]
    t = pd.DataFrame([dict(tranche=lab, **ligne(df[(df.age >= a0) & (df.age <= a1)][SOMMES].sum()))
                      for a0, a1, lab in TRANCHES_EN])
    tot = ligne(df[df.age <= 100][SOMMES].sum())
    t["exces"] = 100 * (t.ratio - 1)
    t["bas"], t["haut"] = 100 * (t.ic95_bas - 1), 100 * (t.ic95_haut - 1)
    t["signif"] = (t.bas > 0) | (t.haut < 0)
    t.to_csv(path.replace(".html", ".csv"), index=False)

    g_exc = 100 * (tot["ratio"] - 1)
    sig_tot = tot["ic95_bas"] > 1
    top = t.loc[t.exces.idxmax()]
    if not sig_tot:
        titre = "Are you more likely to die on your birthday? Not measurably"
    elif top.tranche == "1-29" and top.signif:
        titre = "You're more likely to die on your birthday, especially if you're young"
    elif top.tranche == "85-100" and top.signif:
        titre = "You're more likely to die on your birthday, especially if you're very old"
    else:
        titre = "You're more likely to die on your birthday"
    sous = (f"Excess deaths on the birthday vs. chance, by age at death. All ages: {g_exc:+.0f}%. "
            f"France, {fr_en(n)} deaths, {int(p['annee_min'])}-2025")

    lab = [f"{e:+.0f}%" if s_ else f"{e:+.0f}%<br><span style='font-size:13px'>not significant</span>"
           for e, s_ in zip(t.exces, t.signif)]
    fig = go.Figure(go.Bar(
        x=t.tranche, y=t.exces, marker_color=[BLEU if s_ else GRIS for s_ in t.signif], marker_line_width=0,
        width=0.62,
        error_y=dict(type="data", symmetric=False, array=t.haut - t.exces, arrayminus=t.exces - t.bas,
                     color=TXT2, thickness=1.5, width=6),
        customdata=t[["obs", "att", "bas", "haut"]],
        hovertemplate="Age %{x}<br>%{y:+.1f}% (95% CI %{customdata[2]:+.1f} to %{customdata[3]:+.1f})<br>"
                      "deaths on birthday: %{customdata[0]:,} (expected %{customdata[1]:,.0f})<extra></extra>"))
    fig.add_hline(y=0, line=dict(color=TXT, width=1))
    hi = max(t.haut.max() + 6, 5)
    lo = min(t.bas.min(), 0)
    fig.update_layout(
        template="simple_white", width=1200, height=675, separators=".,",
        font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif", color=TXT, size=18),
        margin=dict(l=80, r=40, t=130, b=120), showlegend=False, bargap=0.3,
        title=dict(text=f"<b>{titre}</b><br><span style='font-size:18px;color:{TXT2}'>{sous}</span>",
                   x=0.02, y=0.95, font=dict(size=30)),
        xaxis=dict(title="Age at death", tickfont=dict(size=20), showline=False, ticks=""),
        yaxis=dict(title="Excess deaths on birthday (%)", ticksuffix="%", range=[lo * 1.25 - 2, hi * 1.35 + 3],
                   showgrid=True, gridcolor="#eeeeee", zeroline=False),
        annotations=[dict(x=a, y=max(h, 0), text=l_, showarrow=False, yanchor="bottom", yshift=6,
                          font=dict(size=30, color=TXT))
                     for a, e, b, h, l_ in zip(t.tranche, t.exces, t.bas, t.haut, lab)]
                    + [dict(x=0, xref="paper", y=-0.2, yref="paper", xanchor="left", yanchor="top", showarrow=False,
                            align="left", font=dict(size=13, color=TXT2),
                            text="Source: INSEE (French national death records), people born in France, aged 1 to 100. Whiskers: 95% confidence interval.<br>"
                                 "Expected = deaths 4 to 30 days before and after the birthday, adjusted for birth and death seasonality.")])
    cfg = dict(toImageButtonOptions=dict(format="png", filename="birthday_deaths_by_age", width=1200, height=675, scale=2),
               displaylogo=False)
    fig2 = courbes_sexe_en(groupes, n, p)
    cfg2 = dict(cfg, toImageButtonOptions=dict(cfg["toImageButtonOptions"], filename="birthday_deaths_men_women"))
    html = ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Dying on your birthday</title>"
            "<style>body{margin:16px;font-family:system-ui,sans-serif;color:#666}</style></head><body>"
            + fig.to_html(full_html=False, include_plotlyjs=True, config=cfg)
            + "<p style='font-size:13px'>PNG: camera icon at the top right of each chart (1200×675 at 2x).</p>"
            + fig2.to_html(full_html=False, include_plotlyjs=False, config=cfg2)
            + "</body></html>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"-> {path}")
    print(t[["tranche", "obs", "att", "exces", "bas", "haut", "signif"]].round(1).to_string(index=False))


def courbes_sexe_en(groupes, n, p, age_fin=100):
    """Courbes lissées hommes / femmes superposées, en anglais, arrêtées à `age_fin` ans
    (au-delà, effectifs trop faibles et dates moins sûres)."""
    import plotly.graph_objects as go
    TXT, TXT2 = "#191919", "#666666"
    series = [("Men", "Hommes", "#257de0", "rgba(37,125,224,0.15)"),
              ("Women", "Femmes", "#f47230", "rgba(244,114,48,0.15)")]
    fig = go.Figure()
    fins = []
    for en, fr_, col, rub in series:
        d = groupes[fr_]
        l = lisser(d[d.age <= age_fin], int(p["lissage"]), float(p["attendu_min"]), age_fin)
        l = l.assign(e=100 * (l.ratio - 1), b=100 * (l.ic95_bas - 1), h=100 * (l.ic95_haut - 1))
        fig.add_trace(go.Scatter(x=l.age, y=l.h, mode="lines", line=dict(width=0), hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=l.age, y=l.b, mode="lines", line=dict(width=0), fill="tonexty",
                                 fillcolor=rub, hoverinfo="skip"))
        fig.add_trace(go.Scatter(
            x=l.age, y=l.e, mode="lines", name=en, line=dict(color=col, width=3, shape="spline", smoothing=0.6),
            customdata=l[["b", "h", "obs", "att"]],
            hovertemplate=f"<b>{en}, age %{{x}}</b><br>%{{y:+.1f}}% (95% CI %{{customdata[0]:+.1f}} to %{{customdata[1]:+.1f}})"
                          "<br>deaths on birthday: %{customdata[2]:,} (expected %{customdata[3]:,.0f})<extra></extra>"))
        fins.append((en, col, float(l.e.iloc[-1])))
    fig.add_hline(y=0, line=dict(color=TXT, width=1))
    # étiquettes en bout de courbe, écartées si elles se chevauchent
    (n1, c1, y1), (n2, c2, y2) = fins
    if abs(y1 - y2) < 4:
        y1, y2 = (y1 + 2, y2 - 2) if y1 >= y2 else (y1 - 2, y2 + 2)
    ann = [dict(x=age_fin, y=y, text=f"<b>{nm}</b>", showarrow=False, xanchor="left", xshift=8,
                font=dict(size=20, color=TXT)) for nm, c, y in ((n1, c1, y1), (n2, c2, y2))]
    ann.append(dict(x=0, xref="paper", y=-0.2, yref="paper", xanchor="left", yanchor="top", showarrow=False, align="left",
                    font=dict(size=13, color=TXT2),
                    text=f"Source: INSEE (French national death records), {fr_en(n)} people born in France, aged 1+, deaths "
                         f"{int(p['annee_min'])}-2025.<br>{int(p['lissage'])}-year moving average by age; shaded band: 95% confidence "
                         "interval. Expected = deaths 4 to 30 days around the birthday, adjusted for seasonality."))
    fig.update_layout(
        template="simple_white", width=1200, height=675, separators=".,", showlegend=False, hovermode="closest",
        font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif", color=TXT, size=18),
        margin=dict(l=80, r=110, t=130, b=120),
        title=dict(text="<b>Excess deaths on your birthday, by age at death</b><br>"
                        f"<span style='font-size:18px;color:{TXT2}'>Deaths on the birthday vs. chance (0% = no birthday effect), men and women</span>",
                   x=0.02, y=0.95, font=dict(size=30)),
        xaxis=dict(title="Age at death", range=[0, age_fin + 1], dtick=10, tickfont=dict(size=18)),
        yaxis=dict(title="Excess deaths on birthday (%)", ticksuffix="%", showgrid=True, gridcolor="#eeeeee",
                   zeroline=False),
        annotations=ann)
    return fig


def composite(groupes, n, p, path):
    """Deux panneaux côte à côte : barres par tranche d'âge (reddit) + courbes H/F (courbes_sexe_en),
    en PNG prêt à poster. Ne recalcule rien : réutilise exactement les mêmes données et
    appelle `lisser()` avec les mêmes paramètres."""
    import pandas as pd
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    BLEU, GRIS, ORANGE, TXT, TXT2 = "#257de0", "#c3c3c3", "#f47230", "#191919", "#666666"

    # --- Panneau 1 : mêmes données que reddit()
    df = groupes["Ensemble"]
    t = pd.DataFrame([dict(tranche=lab, **ligne(df[(df.age >= a0) & (df.age <= a1)][SOMMES].sum()))
                      for a0, a1, lab in TRANCHES_EN])
    tot = ligne(df[df.age <= 100][SOMMES].sum())
    t["exces"] = 100 * (t.ratio - 1)
    t["bas"], t["haut"] = 100 * (t.ic95_bas - 1), 100 * (t.ic95_haut - 1)
    t["signif"] = (t.bas > 0) | (t.haut < 0)
    g_exc = 100 * (tot["ratio"] - 1)

    # --- Panneau 2 : mêmes données que courbes_sexe_en(), age_fin=100
    age_fin = 100
    series = [("Men", "Hommes", BLEU, "rgba(37,125,224,0.15)"),
              ("Women", "Femmes", ORANGE, "rgba(244,114,48,0.15)")]
    courbes_hf = []
    for en, fr_, col, rub in series:
        d = groupes[fr_]
        l = lisser(d[d.age <= age_fin], int(p["lissage"]), float(p["attendu_min"]), age_fin)
        l = l.assign(e=100 * (l.ratio - 1), b=100 * (l.ic95_bas - 1), h=100 * (l.ic95_haut - 1))
        courbes_hf.append((en, col, rub, l))

    # --- Titre choisi comme dans reddit()
    sig_tot = tot["ic95_bas"] > 1
    top = t.loc[t.exces.idxmax()]
    if not sig_tot:
        titre = "Are you more likely to die on your birthday? Not measurably"
    elif top.tranche == "1-29" and top.signif:
        titre = "You're more likely to die on your birthday, especially if you're young"
    elif top.tranche == "85-100" and top.signif:
        titre = "You're more likely to die on your birthday, especially if you're very old"
    else:
        titre = "You're more likely to die on your birthday"
    sous = (f"Excess deaths on the birthday vs. chance. All ages: {g_exc:+.0f}%. "
            f"France, {fr_en(n)} deaths, {int(p['annee_min'])}-2025.")

    fig = make_subplots(rows=1, cols=2, column_widths=[0.42, 0.58], horizontal_spacing=0.09,
                        subplot_titles=("By age at death", "Men and women"))

    # Barres
    lab = [f"{e:+.0f}%" if s_ else f"{e:+.0f}%<br><span style='font-size:11px'>n.s.</span>"
           for e, s_ in zip(t.exces, t.signif)]
    fig.add_trace(go.Bar(
        x=t.tranche, y=t.exces, marker_color=[BLEU if s_ else GRIS for s_ in t.signif],
        marker_line_width=0, width=0.62,
        error_y=dict(type="data", symmetric=False, array=t.haut - t.exces, arrayminus=t.exces - t.bas,
                     color=TXT2, thickness=1.2, width=5),
        customdata=t[["obs", "att", "bas", "haut"]],
        hovertemplate="Age %{x}<br>%{y:+.1f}% (95%% CI %{customdata[2]:+.1f} to %{customdata[3]:+.1f})<br>"
                      "deaths on birthday: %{customdata[0]:,} (expected %{customdata[1]:,.0f})<extra></extra>",
        showlegend=False), row=1, col=1)
    fig.add_hline(y=0, line=dict(color=TXT, width=1), row=1, col=1)

    # Courbes H/F : ruban IC95 + ligne lissée
    fins = []
    for en, col, rub, l in courbes_hf:
        fig.add_trace(go.Scatter(x=l.age, y=l.h, mode="lines", line=dict(width=0),
                                 hoverinfo="skip", showlegend=False), row=1, col=2)
        fig.add_trace(go.Scatter(x=l.age, y=l.b, mode="lines", line=dict(width=0), fill="tonexty",
                                 fillcolor=rub, hoverinfo="skip", showlegend=False), row=1, col=2)
        fig.add_trace(go.Scatter(
            x=l.age, y=l.e, mode="lines", name=en,
            line=dict(color=col, width=2.6, shape="spline", smoothing=0.6),
            customdata=l[["b", "h", "obs", "att"]],
            hovertemplate=f"<b>{en}, age %{{x}}</b><br>%{{y:+.1f}}% (95%% CI %{{customdata[0]:+.1f}} to %{{customdata[1]:+.1f}})"
                          "<br>deaths on birthday: %{customdata[2]:,} (expected %{customdata[3]:,.0f})<extra></extra>",
            showlegend=True), row=1, col=2)
        fins.append((en, col, float(l.e.iloc[-1])))
    fig.add_hline(y=0, line=dict(color=TXT, width=1), row=1, col=2)

    # Étiquettes en bout de courbe (écartées si elles se chevauchent)
    (n1, c1, y1), (n2, c2, y2) = fins
    if abs(y1 - y2) < 4:
        y1, y2 = (y1 + 2, y2 - 2) if y1 >= y2 else (y1 - 2, y2 + 2)

    fig.update_layout(
        template="simple_white", width=1400, height=720, separators=".,",
        font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif", color=TXT, size=14),
        margin=dict(l=70, r=40, t=140, b=120), bargap=0.3,
        legend=dict(x=0.62, y=1.02, bgcolor="rgba(255,255,255,0.85)", font=dict(size=13), orientation="h"),
        title=dict(text=f"<b>{titre}</b><br><span style='font-size:14px;color:{TXT2}'>{sous}</span>",
                   x=0.02, y=0.96, font=dict(size=22)))
    fig.update_xaxes(title_text="Age at death", tickfont=dict(size=15), showline=False, ticks="", row=1, col=1)
    fig.update_yaxes(title_text="Excess deaths on birthday (%)", ticksuffix="%", showgrid=True,
                     gridcolor="#eeeeee", zeroline=False, row=1, col=1)
    fig.update_xaxes(title_text="Age at death", range=[0, age_fin + 1], dtick=10,
                     tickfont=dict(size=14), row=1, col=2)
    fig.update_yaxes(title_text=None, ticksuffix="%", showgrid=True, gridcolor="#eeeeee", zeroline=False, row=1, col=2)

    # Ajoute l'annotation source + les étiquettes en bout de courbe
    extra = [dict(x=age_fin, y=y, text=f"<b>{nm}</b>", showarrow=False, xanchor="left", xshift=6,
                  font=dict(size=14, color=c), xref="x2", yref="y2")
             for nm, c, y in ((n1, c1, y1), (n2, c2, y2))]
    extra.append(dict(x=0, xref="paper", y=-0.17, yref="paper", xanchor="left", yanchor="top",
                      showarrow=False, align="left", font=dict(size=11, color=TXT2),
                      text="Source: INSEE (French national death records), people born in France, aged 1 to 100. "
                           "Whiskers / shaded band: 95%% CI. "
                           f"Expected = deaths {int(p['couronne_min'])} to {int(p['couronne_max'])} days before "
                           "and after the birthday, adjusted for birth and death seasonality."))
    fig.update_layout(annotations=list(fig.layout.annotations) + extra)
    for a in fig.layout.annotations[:2]:
        a.font.update(size=14, color=TXT)

    fig.write_html(path, include_plotlyjs=True, full_html=True)
    print(f"-> {path}")
    png = path.replace(".html", ".png")
    try:
        fig.write_image(png, width=1400, height=720, scale=2)
        print(f"-> {png}")
    except Exception as e:
        print(f"PNG not written ({e}). Install with: py -3.12 -m pip install kaleido")


def fr_en(x):
    return f"{x / 1e6:.1f} million" if x >= 1e6 else f"{x:,.0f}"


def fr(x, d=0):
    """Nombre au format français : espace des milliers, virgule décimale."""
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


def pct(r, d=1):
    e = 100 * (r - 1)
    return f"{'+' if e >= 0 else '−'}{fr(abs(e), d)} %"


def graphe(courbes, lisse, synth, n, p, path):
    import plotly.graph_objects as go
    BLEU, RUBAN, TXT, TXT2 = "#257de0", "rgba(37,125,224,0.18)", "#191919", "#666666"
    noms = ["Ensemble", "Hommes", "Femmes"]
    fig = go.Figure()
    for g in noms:
        d, l = courbes[courbes.groupe == g], lisse[lisse.groupe == g]
        vis = g == "Ensemble"
        fig.add_trace(go.Scatter(x=l.age, y=100 * l.ic95_haut, mode="lines", line=dict(width=0),
                                 hoverinfo="skip", showlegend=False, visible=vis))
        fig.add_trace(go.Scatter(x=l.age, y=100 * l.ic95_bas, mode="lines", line=dict(width=0),
                                 fill="tonexty", fillcolor=RUBAN, hoverinfo="skip", showlegend=False, visible=vis))
        fig.add_trace(go.Scatter(
            x=d.age_milieu, y=100 * d.ratio, mode="markers", showlegend=False, visible=vis,
            marker=dict(size=5, color="#b4b4b4"),
            customdata=d[["classe", "obs", "att"]],
            hovertemplate="<b>%{customdata[0]}</b> (point brut)<br>indice jour J : %{y:.1f}<br>"
                          "décès le jour J : %{customdata[1]:,} (attendus %{customdata[2]:,.0f})<extra></extra>"))
        fig.add_trace(go.Scatter(
            x=l.age, y=100 * l.ratio, mode="lines", line=dict(color=BLEU, width=2.5, shape="spline", smoothing=0.6),
            showlegend=False, visible=vis,
            customdata=l[["fenetre", "obs", "att", "ic95_bas", "ic95_haut", "deces"]].assign(
                ic95_bas=100 * l.ic95_bas, ic95_haut=100 * l.ic95_haut),
            hovertemplate="<b>%{x} ans</b> (moyenne mobile %{customdata[0]})<br>indice jour J : %{y:.1f} (100 = hasard)<br>"
                          "IC 95 % : %{customdata[3]:.1f} – %{customdata[4]:.1f}<br>"
                          "décès le jour J : %{customdata[1]:,} (attendus %{customdata[2]:,.0f})<br>"
                          "décès dans la fenêtre : %{customdata[5]:,}<extra></extra>"))
    fig.add_hline(y=100, line=dict(color=TXT2, width=1, dash="dot"))
    fig.add_annotation(x=1, xref="paper", xanchor="right", y=100, yanchor="bottom", text="hasard",
                       showarrow=False, font=dict(size=11, color=TXT2))

    def titre(g):
        s = synth[(synth.groupe == g)].set_index("tranche")
        return (f"Mourir le jour de son anniversaire, selon l'âge<br>"
                f"<sup style='color:{TXT2}'>{g} · décès le jour J rapportés au hasard (100) · moyenne mobile sur {int(p['lissage'])} ans, ruban IC 95 %, points gris : âges bruts · "
                f"1-39 ans {pct(s.loc['1-39 ans', 'ratio'])}, 85 ans et plus {pct(s.loc['85 ans et plus', 'ratio'])}</sup>")

    boutons = [dict(label=g, method="update",
                    args=[{"visible": [h == g for h in noms for _ in range(4)]}, {"title.text": titre(g)}])
               for g in noms]
    fig.update_layout(
        template="simple_white", separators=", ", height=580,
        font=dict(family="system-ui, sans-serif", color=TXT, size=13),
        margin=dict(l=60, r=30, t=125, b=100), hoverlabel=dict(bgcolor="white"), hovermode="closest",
        title=dict(text=titre("Ensemble"), x=0.01),
        updatemenus=[dict(type="buttons", direction="right", buttons=boutons, x=0, xanchor="left", y=1.0,
                          yanchor="bottom", pad=dict(b=6), showactive=True, bgcolor="white", font=dict(size=12))],
        xaxis=dict(title="Âge au décès (ans)", dtick=10, range=[0, int(p["age_max"]) + 2], showgrid=False),
        yaxis=dict(title="Indice jour J (100 = hasard)", showgrid=True, gridcolor="#eeeeee", zeroline=False),
        annotations=list(fig.layout.annotations) + [dict(
            x=0, xref="paper", y=-0.22, yref="paper", xanchor="left", showarrow=False, align="left",
            font=dict(size=11, color=TXT2),
            text=f"Source : INSEE, fichier des personnes décédées {int(p['annee_min'])}-2025, {fr(n)} décès de personnes nées en France. "
                 f"Moyenne mobile sur {int(p['lissage'])} ans d'âge.")])

    s = synth[synth.groupe == "Ensemble"].set_index("tranche")
    tab = "".join(f"<tr><td>{t}</td><td>{fr(r.deces)}</td><td>{fr(r.obs)}</td><td>{fr(r.att)}</td>"
                  f"<td><b>{pct(r.ratio)}</b></td><td>{pct(r.ic95_bas)} à {pct(r.ic95_haut)}</td></tr>"
                  for t, r in s.iterrows())
    cfg_png = dict(toImageButtonOptions=dict(format="png", filename="anniversaire_age", width=1200, height=675, scale=2),
                   displaylogo=False)
    html = ["<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>V15b. Mourir le jour de son anniversaire, selon l'âge</title>",
            "<style>body{font-family:system-ui,sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;color:#191919}"
            "p{color:#444;line-height:1.5}table{border-collapse:collapse;font-size:14px;margin:12px 0}"
            "td,th{padding:4px 12px;border-bottom:1px solid #eee;text-align:right}td:first-child,th:first-child{text-align:left}"
            "th{color:#666;font-weight:500}</style></head><body>",
            "<h1>Mourir le jour de son anniversaire, selon l'âge</h1>",
            f"<p>Pour chaque âge, nombre de décès survenus le jour même de l'anniversaire, rapporté au nombre attendu si la date de "
            f"décès était indépendante de la date de naissance (indice 100). Tous âges confondus : <b>{pct(s.loc['Tous âges', 'ratio'])}</b>. "
            f"L'attendu part des décès survenus entre {int(p['couronne_min'])} et {int(p['couronne_max'])} jours avant et après "
            "l'anniversaire, ce qui neutralise la variation de la mortalité avec l'âge, corrigés de la saisonnalité des naissances et "
            "des décès (dates de naissance redistribuées entre personnes du même sexe, de la même année de décès et de la même "
            "décennie de naissance). L'âge est celui atteint à l'anniversaire le plus proche du décès. Le ruban est l'intervalle "
            "de confiance à 95 % : là où il ne touche pas la ligne 100, l'écart n'est pas dû au hasard.</p>",
            fig.to_html(full_html=False, include_plotlyjs=True, config=cfg_png),
            "<table><tr><th>Âge au décès</th><th>Décès</th><th>Le jour J</th><th>Attendus</th><th>Écart</th><th>IC 95 %</th></tr>",
            tab, "</table>",
            "<p style='font-size:12px;color:#666'>Champ : nés en France, dates complètes, âgés d'au moins 1 an, hors nés un "
            f"29 février{', hors nés un 1er janvier (dates parfois reconstituées)' if p['exclure_1er_janvier'] else ''}, "
            f"décès {int(p['annee_min'])}-2025 (fichier incomplet avant). Courbe : moyenne mobile sur {int(p['lissage'])} ans d'âge (fenêtre élargie jusqu'à "
            f"{fr(float(p['attendu_min']))} décès attendus le jour J) ; points gris : âges bruts, regroupés de même. Données : V15b_ratio_lisse.csv, V15b_ratio_par_age.csv, V15b_synthese_tranches.csv. "
            "Bouton appareil photo en haut à droite du graphique : export PNG 1200×675.</p></body></html>"]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(html))
    print(f"-> {path}")


if __name__ == "__main__":
    main()
