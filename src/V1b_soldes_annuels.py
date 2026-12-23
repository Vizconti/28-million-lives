#!/usr/bin/env python3
"""V1b. Le solde de chaque région et de chaque département, année de décès par année (1972-2025).

Pour un territoire X et une année :
  entrants = décès survenus dans X de personnes nées ailleurs en France,
  sortants = natifs de X décédés ailleurs en France,
  solde    = entrants - sortants (positif : X reçoit plus de morts venus d'ailleurs qu'il n'en « exporte »).
Rapporté à 100 décès survenus dans X pour comparer les territoires.
Nés et morts en France seulement (les natifs morts à l'étranger sont mal couverts par le fichier).

Attention : l'année de décès mélange les générations. En 1975 meurent surtout des gens nés vers 1890-1900
(exode rural), en 2020 des gens nés vers 1930-1945 (retraite au soleil). La bascule d'un territoire dit
donc autant « quelle génération meurt » que « quelle époque ».

  py -3.12 src/V1b_soldes_annuels.py
Sortie : sorties/V1b_soldes_annuels/V1b_soldes_annuels.html + V1b_regions.csv, V1b_departements.csv
"""
import os

import numpy as np
import pandas as pd

from commun import config, chemin, connexion, sql_path, exiger, Chrono
from V1_matrice_flux import REGIONS, NOMS_DEP, DEPS, DIVERGENTE, BLEU, ORANGE, TXT, TXT2, nb, pc

DOM = {"971": "Guadeloupe", "972": "Martinique", "973": "Guyane", "974": "La Réunion", "976": "Mayotte"}


def soldes(od, cle):
    """od : annee, o, d, n (o != d déjà filtré). Renvoie annee × territoire : entrants, sortants, solde, deces."""
    e = od.groupby(["annee", "d"]).n.sum().rename("entrants")
    s = od.groupby(["annee", "o"]).n.sum().rename("sortants")
    e.index.names = s.index.names = ["annee", cle]
    t = pd.concat([e, s], axis=1).fillna(0).astype(int)
    t["solde"] = t.entrants - t.sortants
    return t


def bascule(serie):
    """Première année à partir de laquelle la moyenne mobile sur 5 ans change de signe durablement."""
    m = serie.rolling(5, center=True, min_periods=3).mean()
    sg = np.sign(m)
    for i in range(1, len(sg) - 4):  # au moins 5 ans dans le nouveau signe
        if sg.iloc[i] != sg.iloc[i - 1] and sg.iloc[i] != 0 and (sg.iloc[i:] == sg.iloc[i]).all():
            return int(sg.index[i])
    return None


def main():
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    cfg = config()
    an_min = cfg.get("v1", {}).get("deces_de", 1972)
    seuil = cfg["analyse"]["seuil_diffusion"]
    src = os.path.join(cfg["chemins"]["base"], "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", "V1b_soldes_annuels")
    con = connexion(cfg)
    ch = Chrono("V1b : soldes annuels")
    tous = tuple(DEPS) + tuple(DOM)
    od = con.execute(f"""SELECT annee_deces AS annee, dep_naiss AS o, dep_deces AS d, count(*)::BIGINT n
        FROM read_parquet('{sql_path(src)}')
        WHERE annee_deces BETWEEN {an_min} AND 2025 AND dep_naiss IN {tous} AND dep_deces IN {tous}
        GROUP BY ALL""").df()
    deces = od.groupby(["annee", "d"]).n.sum()                  # tous les décès survenus dans le département
    reg_de = {d: r for r, ds in REGIONS for d in ds} | {d: "Outre-mer" for d in DOM}
    # départements
    t_dep = soldes(od[od.o != od.d], "dep")
    t_dep["deces"] = deces.reindex(t_dep.index).fillna(0).astype(int).values
    # régions (les échanges internes à la région ne comptent plus)
    od_r = od.assign(o=od.o.map(reg_de), d=od.d.map(reg_de))
    dec_r = od_r.groupby(["annee", "d"]).n.sum()
    t_reg = soldes(od_r[od_r.o != od_r.d].groupby(["annee", "o", "d"], as_index=False).n.sum(), "region")
    t_reg["deces"] = dec_r.reindex(t_reg.index).fillna(0).astype(int).values
    for t in (t_dep, t_reg):
        t["pour_100_deces"] = (100 * t.solde / t.deces.where(t.deces > 0)).round(2)
    t_reg.reset_index().to_csv(os.path.join(out, "V1b_regions.csv"), index=False)
    t_dep.reset_index().assign(nom=lambda x: x.dep.map(lambda d: NOMS_DEP.get(d, DOM.get(d, d)))).to_csv(
        os.path.join(out, "V1b_departements.csv"), index=False)

    regions = [r for r, _ in REGIONS] + (["Outre-mer"] if "Outre-mer" in t_reg.index.get_level_values(1) else [])
    annees = sorted(t_reg.index.get_level_values(0).unique())
    print("Bascules (moyenne mobile 5 ans, solde en nombre) :")
    basc = {}
    for r in regions:
        s = t_reg.xs(r, level=1).solde.reindex(annees).fillna(0)
        basc[r] = bascule(s)
        print(f"  {r:28s} {s.iloc[:5].mean():+8,.0f} / an au début, {s.iloc[-5:].mean():+8,.0f} / an à la fin"
              + (f", bascule en {basc[r]}" if basc[r] else ""))

    # 1. petits multiples par région : barres annuelles, orange si le solde est positif
    ncol = 4
    nrow = -(-len(regions) // ncol)
    fig = make_subplots(rows=nrow, cols=ncol, shared_xaxes=True, shared_yaxes=True, vertical_spacing=0.07,
                        horizontal_spacing=0.03, subplot_titles=[r + (f" · bascule {basc[r]}" if basc[r] else "") for r in regions])
    ys_n, ys_p, cols = [], [], []
    for i, r in enumerate(regions):
        s = t_reg.xs(r, level=1).reindex(annees).fillna(0)
        c = [ORANGE if v >= 0 else BLEU for v in s.solde]
        ys_n.append(s.solde.tolist()); ys_p.append(s.pour_100_deces.fillna(0).tolist()); cols.append(c)
        fig.add_trace(go.Bar(x=annees, y=s.pour_100_deces.fillna(0), marker_color=c, marker_line_width=0, showlegend=False,
                             customdata=np.c_[s.entrants, s.sortants, s.solde, s.deces],
                             hovertemplate=f"<b>{r}</b> : %{{x}}<br>solde %{{customdata[2]:+,.0f}} (%{{y:+.1f}} pour 100 décès)"
                                           "<br>entrants %{customdata[0]:,.0f}, sortants %{customdata[1]:,.0f}<extra></extra>"),
                      row=i // ncol + 1, col=i % ncol + 1)
    fig.update_xaxes(showgrid=False, tickvals=[1975, 1990, 2005, 2020])
    fig.update_yaxes(zeroline=True, zerolinecolor="#999", zerolinewidth=1, gridcolor="#eee")
    fig.update_annotations(font=dict(size=12, color=TXT))
    boutons = [dict(label="pour 100 décès du territoire", method="restyle", args=[{"y": ys_p}]),
               dict(label="en nombre de décès", method="restyle", args=[{"y": ys_n}])]
    haut = 230 * nrow + 170
    fig.update_layout(template="simple_white", height=haut, separators=", ", bargap=0.1,
                      font=dict(family="system-ui, sans-serif", size=12, color=TXT), margin=dict(l=50, r=20, t=170, b=40),
                      title=dict(text="Solde de chaque région, année de décès par année<br><sup style='color:#666'>"
                                      "Morts dans la région nés ailleurs en France, moins natifs de la région morts ailleurs en France. "
                                      "Orange : la région reçoit ; bleu : elle perd.</sup>", y=1 - 15 / haut, yanchor="top"),
                      updatemenus=[dict(type="buttons", direction="right", x=0, xanchor="left", y=1.0 + 45 / (haut - 210),
                                        yanchor="bottom", buttons=boutons, bgcolor="#f4f4f4")])

    # 2. carte de chaleur départements × années (moyenne mobile 3 ans), rangés par région
    lignes = [d for _, ds in REGIONS for d in ds] + list(DOM)
    piv = (t_dep.solde.unstack("dep").reindex(index=annees, columns=lignes).fillna(0)
           .rolling(3, center=True, min_periods=1).sum())
    den = (t_dep.deces.unstack("dep").reindex(index=annees, columns=lignes).fillna(0)
           .rolling(3, center=True, min_periods=1).sum())
    z = (100 * piv / den.where(den >= 3 * seuil)).T
    lab = [f"{d} {NOMS_DEP.get(d, DOM.get(d, d))}" for d in lignes]
    hov = [[f"<b>{lab[i]}</b> : {a}<br>solde {piv.iloc[j, i]:+,.0f} sur 3 ans ({z.iloc[i, j]:+.1f} pour 100 décès)".replace(",", " ")
            if z.iloc[i, j] == z.iloc[i, j] else f"{lab[i]} : {a}<br>trop peu de décès" for j, a in enumerate(annees)]
           for i in range(len(lignes))]
    lim = float(np.nanpercentile(np.abs(z.values), 97)) if np.isfinite(z.values).any() else 10
    f2 = go.Figure(go.Heatmap(z=z.values, x=annees, y=lab, text=hov, hovertemplate="%{text}<extra></extra>",
                              colorscale=DIVERGENTE, zmid=0, zmin=-lim, zmax=lim, xgap=0, ygap=0.5,
                              colorbar=dict(title=dict(text="solde pour<br>100 décès", side="right"), thickness=12, len=0.3, x=1.16, y=0.98, yanchor="top")))
    i0 = 0
    for r, ds in REGIONS + [("Outre-mer", tuple(DOM))]:
        if i0:
            f2.add_hline(y=i0 - 0.5, line=dict(color="rgba(0,0,0,0.35)", width=0.8))
        f2.add_annotation(x=1.0, xref="paper", xanchor="left", y=i0 + (len(ds) - 1) / 2, text=r, showarrow=False,
                          font=dict(size=10, color=TXT2))
        i0 += len(ds)
    f2.update_layout(template="simple_white", height=1500, separators=", ",
                     font=dict(family="system-ui, sans-serif", size=12, color=TXT), margin=dict(l=170, r=200, t=90, b=40),
                     title=dict(text="Chaque département, année par année<br><sup style='color:#666'>Solde pour 100 décès survenus dans "
                                     "le département, moyenne mobile sur 3 ans. Rangés par région.</sup>"),
                     yaxis=dict(autorange="reversed", tickfont=dict(size=8), showgrid=False),
                     xaxis=dict(side="top", showgrid=False))

    idf = basc.get("Île-de-France")
    html = ["<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>V1b : Soldes annuels</title>",
            "<style>body{font-family:system-ui,sans-serif;max-width:1150px;margin:24px auto;padding:0 16px;color:#191919}"
            "p{color:#444;line-height:1.5}</style></head><body>",
            "<h1>Qui gagne, qui perd ses morts ?</h1>",
            "<p>Pour chaque territoire et chaque année de décès : les morts survenus sur place de personnes nées ailleurs en France, "
            "moins les natifs du territoire morts ailleurs en France. Un solde positif (orange) veut dire qu'on y vient mourir ; "
            "négatif (bleu), que ses enfants sont partis mourir ailleurs. "
            + (f"L'Île-de-France bascule en <b>{idf}</b>. " if idf else "")
            + "L'année de décès mélange les générations : en 1975 meurent surtout les gens nés vers 1890-1900 (exode rural vers Paris), "
            "en 2020 ceux nés vers 1930-1945 (retraite à l'Ouest et au Sud). La bascule dit donc autant « quelle génération meurt » que "
            "« quelle époque ». Les échanges entre départements d'une même région ne comptent pas dans le solde régional ; "
            "au niveau départemental, l'effet maternité (naître à Paris, mourir en banlieue) gonfle les soldes de l'Île-de-France. "
            "1972 est une année incomplète.</p>",
            fig.to_html(full_html=False, include_plotlyjs=True, config={"displaylogo": False}),
            f2.to_html(full_html=False, include_plotlyjs=False, config={"displaylogo": False}),
            "<p style='font-size:12px;color:#666'>Source : INSEE, fichier des personnes décédées 1972-2025 ; COG 2026. "
            "Données : V1b_regions.csv, V1b_departements.csv.</p></body></html>"]
    dest = os.path.join(out, "V1b_soldes_annuels.html")
    with open(dest, "w", encoding="utf-8") as f:
        f.write("\n".join(html))
    print(f"-> {dest} ({os.path.getsize(dest) // 1024:,} Ko)")
    ch.fin()


if __name__ == "__main__":
    main()
