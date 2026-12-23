#!/usr/bin/env python3
"""V6. Le dernier voyage : distribution des distances naissance -> décès.

Trois vues :
  1) la distribution globale en 6 tranches lisibles. « Même commune » est empilée
     (orange) dans la barre « < 10 km » avec ceux morts à moins de 10 km hors commune (bleu) ;
  2) la même distribution par cohorte de naissance (barres 100 % empilées) ;
  3) le tableau des repères (parts cumulées, médiane, moyenne, centiles).

Champ : décédés en France à distance calculable (centroïde naissance et décès connus),
nés en France, décédés après 1972 (socle fiable). Fonctionne hors ligne.

  py -3.12 src/V6_distances.py
Sortie : sorties/V6_distances/V6_distances.html + V6_global.csv + V6_distances.csv
"""
import os

from commun import config, chemin, connexion, sql_path, exiger, Chrono

# (code, libellé, borne basse exclue, borne haute incluse) ; « meme » = distance 0
TRANCHES = [
    ("meme", "Même commune",              None, 0),
    ("lt10", "< 10 km (hors commune)",    0,    10),
    ("10_30", "10-30 km",                 10,   30),
    ("30_100", "30-100 km",               30,   100),
    ("100_400", "100-400 km",             100,  400),
    ("gt400", "> 400 km",                 400,  None),
]
# ce que la tranche représente grosso modo (sous-titre des barres)
SENS = {"lt10": "même bassin de vie", "10_30": "même aire d'attraction",
        "30_100": "départements voisins", "100_400": "même grande région",
        "gt400": "longue distance"}
ORDRE = [t[0] for t in TRANCHES]
LIB = {t[0]: t[1] for t in TRANCHES}

COHORTES = [(1890, 1909, "1890-1909 (survivants)"),
            (1910, 1929, "1910-1929"),
            (1930, 1949, "1930-1949"),
            (1950, 1969, "1950-1969"),
            (1970, 1989, "1970-1989 (morts jeunes)")]


def _case_tranche():
    return """CASE WHEN distance_km = 0 THEN 'meme'
                WHEN distance_km <= 10 THEN 'lt10'
                WHEN distance_km <= 30 THEN '10_30'
                WHEN distance_km <= 100 THEN '30_100'
                WHEN distance_km <= 400 THEN '100_400'
                ELSE 'gt400' END"""


def main():
    import pandas as pd
    cfg = config()
    src = os.path.join(cfg["chemins"]["base"], "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", "V6_distances")
    con = connexion(cfg)
    ch = Chrono("V6 : distances naissance → décès")

    # champ commun : nés et morts en France, distance calculable, décédés 1972+
    con.execute(f"""CREATE OR REPLACE TEMP VIEW d AS
        SELECT distance_km, annee_naiss, sexe, {_case_tranche()} AS tranche
        FROM read_parquet('{sql_path(src)}')
        WHERE distance_km IS NOT NULL AND NOT coalesce(ne_etranger, true)
          AND com_deces IS NOT NULL AND com_deces NOT LIKE '99%'
          AND annee_deces >= 1972""")
    n = con.execute("SELECT count(*) FROM d").fetchone()[0]
    print(f"Champ : {n:,} décès avec distance calculée")
    if not n:
        raise SystemExit("Champ vide : vérifie deces_n.parquet (distance_km).")

    # repères
    cles = ["tot", "meme", "le10", "le30", "le100", "le400",
            "p10", "p25", "mediane", "p75", "p90", "moyenne"]
    rep = dict(zip(cles, con.execute("""SELECT
        count(*),
        count(*) FILTER (WHERE distance_km = 0),
        count(*) FILTER (WHERE distance_km <= 10),
        count(*) FILTER (WHERE distance_km <= 30),
        count(*) FILTER (WHERE distance_km <= 100),
        count(*) FILTER (WHERE distance_km <= 400),
        quantile_cont(distance_km, 0.10), quantile_cont(distance_km, 0.25),
        median(distance_km),
        quantile_cont(distance_km, 0.75), quantile_cont(distance_km, 0.90),
        avg(distance_km) FROM d""").fetchone()))
    print("\nRepères :")
    for k in cles:
        v = rep[k]
        suff = f"  ({100 * v / rep['tot']:.1f} %)" if k in ("meme", "le10", "le30", "le100", "le400") else ""
        print(f"  {k}: {v:,.1f}{suff}")

    # distribution globale
    g = con.execute("SELECT tranche, count(*) n FROM d GROUP BY 1").df()
    glob = pd.DataFrame({"tranche": ORDRE}).merge(g, how="left", on="tranche").fillna({"n": 0})
    glob["n"] = glob.n.astype("int64")
    glob["libelle"] = glob.tranche.map(LIB)
    glob["pct"] = (100 * glob.n / n).round(2)
    glob.to_csv(os.path.join(out, "V6_global.csv"), index=False)

    # par cohorte
    cas = " ".join(f"WHEN annee_naiss BETWEEN {lo} AND {hi} THEN '{nom}'" for lo, hi, nom in COHORTES)
    c = con.execute(f"""SELECT CASE {cas} END AS cohorte, tranche, count(*) n
        FROM d WHERE annee_naiss BETWEEN {COHORTES[0][0]} AND {COHORTES[-1][1]}
        GROUP BY ALL""").df()
    grille = pd.MultiIndex.from_product([[x[2] for x in COHORTES], ORDRE], names=["cohorte", "tranche"]).to_frame(index=False)
    coh = grille.merge(c, how="left", on=["cohorte", "tranche"]).fillna({"n": 0})
    coh["n"] = coh.n.astype("int64")
    coh["total_cohorte"] = coh.groupby("cohorte").n.transform("sum")
    coh["pct"] = (100 * coh.n / coh.total_cohorte.where(coh.total_cohorte > 0)).round(2).fillna(0)
    coh["libelle"] = coh.tranche.map(LIB)
    coh = coh[coh.total_cohorte > 0]
    coh.to_csv(os.path.join(out, "V6_distances.csv"), index=False)

    graphe(glob, coh, rep, n, os.path.join(out, "V6_distances.html"))
    ch.fin()


def graphe(glob, coh, rep, n, path):
    import plotly.graph_objects as go
    BLEU, ORANGE, TXT, TXT2 = "#257de0", "#f47230", "#191919", "#666"
    lay = dict(template="simple_white", separators=", ", font=dict(family="system-ui, sans-serif", size=13, color=TXT),
               margin=dict(l=60, r=30, t=80, b=60))

    def nb(v):
        return f"{v:,}".replace(",", " ")

    def pc(v, d=1):
        return f"{v:.{d}f} %".replace(".", ",")

    # 1. Distribution globale : 5 barres, la première empile même commune + < 10 km hors commune
    g = glob.set_index("tranche")
    def lx(lib, k):
        return f"{lib}<br><span style='font-size:11px;color:{TXT2}'>{SENS[k]}</span>"
    x = [lx("< 10 km", "lt10")] + [lx(LIB[k], k) for k in ORDRE[2:]]
    y_bleu = [g.loc["lt10", "pct"]] + [g.loc[k, "pct"] for k in ORDRE[2:]]
    n_bleu = [g.loc["lt10", "n"]] + [g.loc[k, "n"] for k in ORDRE[2:]]
    nom_bleu = ["< 10 km hors commune"] + [LIB[k] for k in ORDRE[2:]]
    total_lt10 = g.loc["meme", "pct"] + g.loc["lt10", "pct"]
    f1 = go.Figure()
    f1.add_trace(go.Bar(
        x=[x[0]], y=[g.loc["meme", "pct"]], name="Même commune (sédentaires)", marker_color=ORANGE,
        marker_line_width=0, customdata=[[nb(int(g.loc["meme", "n"]))]],
        hovertemplate="Même commune<br>%{customdata[0]} décès<br>%{y:.1f} %<extra></extra>"))
    f1.add_trace(go.Bar(
        x=x, y=y_bleu, name="Hors commune de naissance", marker_color=BLEU, marker_line_width=0,
        customdata=[[nom_bleu[i], nb(int(n_bleu[i]))] for i in range(len(x))],
        hovertemplate="%{customdata[0]}<br>%{customdata[1]} décès<br>%{y:.1f} %<extra></extra>",
        text=[pc(total_lt10)] + [pc(v) for v in y_bleu[1:]],
        textposition="outside", cliponaxis=False))
    f1.add_annotation(x=x[0], y=g.loc["meme", "pct"] / 2, text=f"<b>{pc(g.loc['meme', 'pct'])}</b><br>même<br>commune",
                      showarrow=False, font=dict(color="white", size=12))
    f1.update_layout(**lay, height=460, barmode="stack", bargap=0.25,
        title=dict(text=f"Distance entre lieu de naissance et lieu de décès<br>"
                        f"<sup style='color:{TXT2}'>{nb(n)} décès (nés en France, morts en France, 1972-2025). "
                        f"En orange, ceux qui meurent dans leur commune de naissance.</sup>"),
        xaxis=dict(title="Distance à vol d'oiseau entre centroïdes communaux"),
        yaxis=dict(title="Part des décès (%)", ticksuffix=" %", gridcolor="#eeeeee", showgrid=True,
                   range=[0, max(total_lt10, max(y_bleu)) * 1.12]),
        legend=dict(x=0.98, xanchor="right", y=0.98, yanchor="top", traceorder="normal",
                    bgcolor="rgba(255,255,255,0.85)"))

    # 2. Par cohorte : barres horizontales 100 % empilées, 6 tranches
    couleurs = {"meme": ORANGE, "lt10": "#bcd6f5", "10_30": "#7fb1ec",
                "30_100": "#257de0", "100_400": "#1a5aa6", "gt400": "#0f3a6e"}
    cohortes_ord = [c for _, _, c in COHORTES if c in set(coh.cohorte)]
    etiq = {c: f"{c}<br><span style='font-size:11px;color:{TXT2}'>{nb(int(coh[coh.cohorte == c].total_cohorte.iloc[0]))} décès</span>"
            for c in cohortes_ord}
    f2 = go.Figure()
    for k in ORDRE:
        s = coh[coh.tranche == k].set_index("cohorte").reindex(cohortes_ord)
        f2.add_trace(go.Bar(
            y=[etiq[c] for c in cohortes_ord], x=s.pct, orientation="h", name=LIB[k],
            marker_color=couleurs[k], marker_line_width=0,
            text=[pc(v, 0) if v >= 4 else "" for v in s.pct], textposition="inside", insidetextanchor="middle",
            textfont=dict(color="white" if k not in ("lt10", "10_30") else TXT, size=11),
            customdata=[nb(int(v)) for v in s.n],
            hovertemplate=f"<b>%{{y}}</b><br>{LIB[k]}<br>%{{customdata}} décès<br>%{{x:.1f}} %<extra></extra>"))
    f2.update_layout(**lay, height=420, barmode="stack", bargap=0.3,
        title=dict(text="L'horizon s'élargit avec les cohortes<br>"
                        f"<sup style='color:{TXT2}'>Répartition des décès de chaque cohorte de naissance par tranche de distance.</sup>"),
        xaxis=dict(range=[0, 100], ticksuffix=" %", showgrid=False),
        yaxis=dict(autorange="reversed"),
        legend=dict(orientation="h", x=0, y=-0.12, traceorder="normal"))

    # Tableau des repères
    def lp(lib, k):
        return (f"<tr><td>{lib}</td><td style='text-align:right'>{nb(rep[k])}</td>"
                f"<td style='text-align:right;padding-left:20px'>{pc(100 * rep[k] / rep['tot'])}</td></tr>")

    def lk(lib, k):
        return f"<tr><td>{lib}</td><td style='text-align:right'>{rep[k]:.0f} km</td><td></td></tr>"

    tab = ("<table style='border-collapse:collapse;margin:16px 0'>"
           "<tr><th style='text-align:left;padding:6px 16px 6px 0'>Repère</th><th style='text-align:right'>Valeur</th>"
           "<th style='text-align:right;padding-left:20px'>Part</th></tr>"
           f"<tr><td>Décès du champ</td><td style='text-align:right'>{nb(rep['tot'])}</td><td></td></tr>"
           + lp("Mort dans la commune de naissance", "meme")
           + lp("Mort à 10 km ou moins (commune comprise)", "le10")
           + lp("Mort à 30 km ou moins", "le30")
           + lp("Mort à 100 km ou moins", "le100")
           + lp("Mort à 400 km ou moins", "le400")
           + lk("10e centile", "p10") + lk("1er quartile", "p25") + lk("Distance médiane", "mediane")
           + lk("3e quartile", "p75") + lk("90e centile", "p90") + lk("Distance moyenne", "moyenne")
           + "</table>")

    html = ["<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>V6 : Le dernier voyage</title>",
            "<style>body{font-family:system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#191919}"
            "p{color:#444;line-height:1.5}th,td{font-size:13px;padding:4px 8px}table{border-top:1px solid #ddd;border-bottom:1px solid #ddd}</style></head><body>",
            "<h1>Le dernier voyage</h1>",
            "<p>Distance à vol d'oiseau entre la commune de naissance et la commune de décès, pour les personnes nées "
            "en France, mortes en France, et dont les deux centroïdes communaux sont connus. La période part de 1972 "
            "parce que la couverture 1970-1971 est incomplète. La barre « &lt; 10 km » sépare en orange ceux qui "
            "meurent dans leur commune de naissance (les sédentaires) de ceux qui ont bougé de quelques kilomètres. Les libellés sous les barres (bassin de vie, aire d'attraction…) sont des ordres de grandeur, pas des zonages calculés.</p>", tab,
            f1.to_html(full_html=False, include_plotlyjs=True),
            f2.to_html(full_html=False, include_plotlyjs=False),
            "<p style='font-size:12px;color:#666'>Source : INSEE, fichier des personnes décédées 1970-2025 ; "
            "centroïdes geo.api.gouv.fr. Données dans V6_global.csv et V6_distances.csv.</p>",
            "</body></html>"]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(html))
    print(f"\n-> {path}")


if __name__ == "__main__":
    main()
