#!/usr/bin/env python3
"""M5. Où fallait-il naître pour vivre vieux ? Espérance de vie à 70 ans par lieu de naissance.

Idée : le fichier commence en 1970, mais toute personne qui a atteint 70 ans après 1970 y figure à sa mort.
Pour une génération presque éteinte, l'âge moyen au décès des personnes mortes à 70 ans ou plus donne
directement l'espérance de vie à 70 ans (e70) de cette génération, sans connaître les naissances
(méthode des générations éteintes). Avec la commune de naissance, on l'a pour chaque lieu de naissance.

Choix (config.toml, [m5]) :
  - générations nées de `nes_de` (1903 : 70 ans en 1973, fichier fiable) à `nes_a` (1920 : 105 ans en 2025,
    les survivants sont une poignée ; au-delà, les vivants manquants font baisser la moyenne) ;
  - âge exact au décès (dates complètes ; sinon âge révolu + 0,5) ; mort à `age_min` ans ou plus, moins de 115 ;
  - nés en France (métropole et DOM), sexe connu ; décès en France ou à l'étranger, tels qu'ils sont dans le fichier.
  - Standardisation : chaque personne est comparée à la moyenne nationale de sa génération et de son sexe.
    L'écart moyen d'un lieu ne dépend donc ni de sa part de femmes ni de son mélange de générations.
    e70 affichée = e70 nationale + écart du lieu.
  - Petits effectifs : lissage bayésien empirique emboîté (département -> bassin de vie -> commune) :
    un lieu de n natifs garde la part τ² / (τ² + σ²/n) de son écart à l'échelon du dessus.
    τ² (vraie dispersion entre lieux) et σ² (dispersion des âges au décès) sont estimés sur les données.

Limites : les natifs morts à l'étranger ne sont couverts que s'ils ont été transcrits (consulats) ;
un département d'émigration (Pyrénées, Alsace, Corse, Bretagne vers le Canada...) perd des natifs dont
on ne sait rien. Lieu de naissance = domicile des parents à cette époque (naissance à la maison), pas
encore la maternité (V5) : c'est un atout de ces générations.

  py -3.12 src/M5_longevite.py
  py -3.12 src/M5_longevite.py --nes-de 1905 --nes-a 1918
Sorties : sorties/M5_longevite/M5_longevite.html, M5_departements.csv, M5_bv.csv, M5_communes.csv,
          M5_generations.csv, M5_regions_ages.csv
"""
import argparse
import importlib
import json
import os
import sys

import numpy as np
import pandas as pd

from commun import config, chemin, connexion, sql_path, exiger, Chrono

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
V1 = importlib.import_module("V1_matrice_flux")
NOMS = dict(V1.NOMS_DEP, **V1.NOMS_DOM)
TXT, TXT2, BLEU, ORANGE = V1.TXT, V1.TXT2, V1.BLEU, V1.ORANGE
REG = dict(V1.REG, **{d: "Outre-mer" for d in V1.NOMS_DOM})
REGIONS = [r for r, _ in V1.REGIONS] + ["Outre-mer"]
# divergente inversée : bleu = on vit plus vieux, orange = moins vieux
DIV = [(round(1 - p, 2), c) for p, c in reversed(V1.DIVERGENTE)]
SEXES = {0: "Ensemble", 1: "Hommes", 2: "Femmes"}

DEFAUTS = dict(nes_de=1903, nes_a=1920, age_min=70, commune_min=300, recherche_min=50, top=25, simplification=0.004)


def nb(v):
    return f"{int(round(v)):,}".replace(",", " ")


def fr(v, d=1, signe=False):
    return (f"{v:+.{d}f}" if signe else f"{v:.{d}f}").replace(".", ",").replace("-", "−")


# ---------------------------------------------------------------- calculs
def extraire(con, src, m):
    """Une ligne par commune de naissance × sexe : n, somme des âges, somme et somme des carrés des écarts
    à la moyenne nationale (génération × sexe). Plus les références nationales et les distributions d'âge."""
    con.execute(f"""CREATE OR REPLACE TEMP TABLE m5 AS
        SELECT com_naiss AS com, bv_naiss AS bv, dep_naiss AS dep, sexe::TINYINT AS sexe, annee_naiss AS an,
               (com_deces LIKE '99%') AS deces_etranger,
               CASE WHEN date_naiss IS NOT NULL AND date_deces IS NOT NULL
                    THEN date_diff('day', date_naiss, date_deces) / 365.25
                    ELSE age_deces + 0.5 END AS age
        FROM read_parquet('{sql_path(src)}')
        WHERE NOT coalesce(ne_etranger, true) AND com_naiss IS NOT NULL AND dep_naiss IS NOT NULL
          AND sexe IN (1, 2) AND annee_naiss BETWEEN {m['nes_de']} AND {m['nes_a']}
          AND age_deces BETWEEN {m['age_min']} AND 114""")
    con.execute(f"DELETE FROM m5 WHERE age < {m['age_min']} OR age >= 115")
    ref = con.execute("""SELECT an, sexe, count(*) AS n, avg(age) AS moy FROM m5 GROUP BY ALL ORDER BY ALL""").df()
    con.register("_ref", ref)
    com = con.execute("""SELECT com, any_value(bv) AS bv, any_value(dep) AS dep, m.sexe, count(*) AS n,
            sum(age) AS s_age, sum(age - r.moy) AS s_ec, sum((age - r.moy) ^ 2) AS ss_ec,
            count(*) FILTER (WHERE deces_etranger) AS n_etr
        FROM m5 m JOIN _ref r USING (an, sexe) GROUP BY com, m.sexe""").df()
    ages = con.execute("""SELECT dep, sexe, least(floor(age), 109)::INT AS age, count(*) AS n FROM m5 GROUP BY ALL""").df()
    return ref, com, ages


def regrouper(com, cle):
    """Agrège la table commune × sexe à l'échelon `cle`, sexes séparés (1, 2) et ensemble (0)."""
    g = com.groupby([cle, "sexe"], as_index=False)[["n", "s_age", "s_ec", "ss_ec", "n_etr"]].sum()
    tot = g.groupby(cle, as_index=False)[["n", "s_age", "s_ec", "ss_ec", "n_etr"]].sum().assign(sexe=0)
    g = pd.concat([g, tot], ignore_index=True)
    g["ec"] = g.s_ec / g.n
    return g


def sigma2(g):
    """Variance des âges au décès à l'intérieur des lieux (regroupée)."""
    return float((g.ss_ec - g.s_ec ** 2 / g.n).sum() / max(g.n.sum() - len(g), 1))


def lisser(g, parent, s2):
    """Bayes empirique : rapproche l'écart brut `ec` de `parent` (écart lissé de l'échelon du dessus)
    d'autant plus que n est petit. Renvoie (écart lissé, poids gardé, tau²)."""
    d = g.ec - parent
    tau2 = max(float((g.n * d ** 2).sum() - len(g) * s2) / g.n.sum(), 1e-4)
    w = tau2 / (tau2 + s2 / g.n)
    return parent + w * d, w, tau2


def calculer(com):
    """Écarts bruts et lissés par département, bassin de vie, commune (et sexe)."""
    com = com.copy()
    com["bv"] = com.bv.fillna("_" + com.dep)      # commune sans bassin de vie : bassin fictif par département
    # bassin de vie -> département le plus représenté parmi ses natifs
    bv_dep = com[com.sexe > 0].groupby(["bv", "dep"]).n.sum().reset_index().sort_values("n").drop_duplicates("bv", keep="last")
    bv_dep = dict(zip(bv_dep.bv, bv_dep.dep))
    dep, bv, cm = regrouper(com, "dep"), regrouper(com, "bv"), regrouper(com, "com")
    cm["bv"] = cm.com.map(com.drop_duplicates("com").set_index("com").bv)
    cm["dep"] = cm.com.map(com.drop_duplicates("com").set_index("com").dep)
    bv["dep"] = bv.bv.map(bv_dep)
    infos = {}
    for s in (0, 1, 2):
        D, B, C = (t[t.sexe == s] for t in (dep, bv, cm))
        s2 = sigma2(C)
        l_dep, w_dep, t_dep = lisser(D, 0.0, s2)
        dep.loc[D.index, "ec_l"], dep.loc[D.index, "poids"] = l_dep, w_dep
        par = B.dep.map(dict(zip(D.dep, l_dep))).fillna(0)
        l_bv, w_bv, t_bv = lisser(B, par, s2)
        bv.loc[B.index, "ec_l"], bv.loc[B.index, "poids"] = l_bv, w_bv
        par = C.bv.map(dict(zip(B.bv, l_bv))).fillna(0)
        l_c, w_c, t_c = lisser(C, par, s2)
        cm.loc[C.index, "ec_l"], cm.loc[C.index, "poids"] = l_c, w_c
        infos[s] = dict(sigma=s2 ** 0.5, tau_dep=t_dep ** 0.5, tau_bv=t_bv ** 0.5, tau_com=t_c ** 0.5)
    for t in (dep, bv, cm):
        t["ic95"] = 1.96 * np.sqrt(np.maximum(t.ss_ec / t.n - t.ec ** 2, 0) / t.n)
        t["pct_etr"] = 100 * t.n_etr / t.n
    return dep, bv, cm, infos


# ---------------------------------------------------------------- figures
def carte(fc_bv, fc_dep, bv, dep, e70, seuil):
    """Deux couches (bassins de vie, départements) ; le menu de la page change de couche et de sexe."""
    import plotly.graph_objects as go
    donnees = {}
    fig = go.Figure()
    for k, (fc, t, cle) in enumerate(((fc_bv, bv, "bv"), (fc_dep, dep, "dep"))):
        if fc is None:
            continue
        ids = [f["id"] for f in fc["features"]]
        libs = {f["id"]: (f["properties"].get("lib_bv") or f["id"]) for f in fc["features"]}
        if cle == "dep":
            libs = {i: f"{NOMS.get(i, i)} ({i})" for i in ids}
        par_s = {}
        for s in (0, 1, 2):
            x = t[t.sexe == s].set_index(cle).reindex(ids)
            ok = x.n >= seuil
            z = [round(float(v), 3) if o and v == v else None for v, o in zip(x.ec_l, ok)]
            txt = [(f"<b>{libs[i]}</b> · {SEXES[s].lower()}<br>espérance de vie à 70 ans : <b>{fr(e70[s] + r.ec_l)} ans</b>"
                    f" ({fr(r.ec_l, 1, True)} an{'s' if abs(r.ec_l) >= 2 else ''})<br>brut {fr(e70[s] + r.ec)} ± {fr(r.ic95)}"
                    f" · {nb(r.n)} natifs morts à 70 ans ou plus")
                   if o and r.n == r.n else f"<b>{libs[i]}</b><br>effectif trop faible"
                   for i, r, o in zip(ids, x.itertuples(), ok)]
            par_s[s] = {"z": z, "text": txt}
        donnees[cle] = par_s
        v = np.array([z for z in par_s[0]["z"] if z is not None])
        lim = float(np.nanpercentile(np.abs(v), 97)) if len(v) else 1
        fig.add_trace(go.Choropleth(
            geojson=fc, locations=ids, z=par_s[0]["z"], text=par_s[0]["text"], visible=(len(fig.data) == 0),
            zmid=0, zmin=-lim, zmax=lim, colorscale=DIV, hovertemplate="%{text}<extra></extra>",
            marker_line_width=0.15 if cle == "bv" else 0.5, marker_line_color="rgba(255,255,255,0.8)",
            colorbar=dict(title=dict(text="écart à la<br>moyenne (ans)", side="right"), thickness=12, len=0.7, x=0.97,
                          tickformat="+.1f")))
        for kk in fc.get("encarts", []) if k == 0 else []:
            nom, _, (cx, cy), h = V1.ENCARTS[kk]
            fig.add_trace(go.Scattergeo(lon=[cx], lat=[cy - h / 2 - 0.12], text=[nom], mode="text", hoverinfo="skip",
                                        textfont=dict(size=10, color=TXT2), showlegend=False))
    fig.update_geos(projection_type="mercator", visible=False, lataxis_range=[41.2, 51.3], lonaxis_range=V1.LON_CARTE)
    fig.update_layout(template="simple_white", separators=", ", height=700, font=dict(family="system-ui, sans-serif", size=13, color=TXT),
                      margin=dict(l=0, r=0, t=10, b=0))
    return fig, donnees


def fig_generations(ref, m):
    import plotly.graph_objects as go
    fig = go.Figure()
    for s, c in ((2, ORANGE), (1, BLEU)):
        r = ref[ref.sexe == s]
        fig.add_trace(go.Scatter(x=r.an, y=r.moy - m["age_min"], name=SEXES[s], mode="lines+markers", line=dict(color=c, width=2.5),
                                 customdata=r.n, hovertemplate="génération %{x}<br>e70 = %{y:.2f} ans<br>%{customdata:,} décès<extra>" + SEXES[s] + "</extra>"))
    fig.update_layout(template="simple_white", height=360, separators=", ", font=dict(family="system-ui, sans-serif", size=12, color=TXT),
                      margin=dict(l=60, r=20, t=20, b=40), legend=dict(orientation="h", x=0, y=1.08),
                      yaxis=dict(title=f"années vécues après {m['age_min']} ans", gridcolor="#eee"),
                      xaxis=dict(title="année de naissance", dtick=2))
    return fig


def fig_regions(dep, e70):
    """Haltères hommes / femmes par région, triées par e70 (ensemble)."""
    import plotly.graph_objects as go
    d = dep[dep.sexe > 0].assign(region=lambda x: x.dep.map(REG)).dropna(subset=["region"])
    r = d.groupby(["region", "sexe"]).agg(n=("n", "sum"), s=("s_ec", "sum")).reset_index()
    r["e70"] = r.s / r.n + r.sexe.map(e70)
    w = r.pivot(index="region", columns="sexe", values="e70")
    tot = d.groupby("region").agg(n=("n", "sum"), s=("s_ec", "sum"))
    w["ens"] = tot.s / tot.n + e70[0]
    w = w.sort_values("ens")
    fig = go.Figure()
    for reg, row in w.iterrows():
        fig.add_trace(go.Scatter(x=[row[1], row[2]], y=[reg, reg], mode="lines", line=dict(color="#ccc", width=3),
                                 hoverinfo="skip", showlegend=False))
    for s, c in ((1, BLEU), (2, ORANGE)):
        fig.add_trace(go.Scatter(x=w[s], y=w.index, mode="markers", name=SEXES[s], marker=dict(color=c, size=11),
                                 hovertemplate="%{y}<br>" + SEXES[s].lower() + " : %{x:.2f} ans<extra></extra>"))
    fig.add_trace(go.Scatter(x=w.ens, y=w.index, mode="markers", name="Ensemble", marker=dict(color=TXT, size=7, symbol="line-ns-open", line_width=2),
                             hovertemplate="%{y}<br>ensemble : %{x:.2f} ans<extra></extra>"))
    fig.update_layout(template="simple_white", height=520, separators=", ", font=dict(family="system-ui, sans-serif", size=12, color=TXT),
                      margin=dict(l=190, r=20, t=30, b=40), legend=dict(orientation="h", x=0, y=1.06),
                      xaxis=dict(title="espérance de vie à 70 ans (années)", gridcolor="#eee"))
    return fig, w


def fig_distributions(ages):
    """Petits multiples : âges au décès (70+) par région de naissance, la France en gris derrière."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    a = ages.assign(region=ages.dep.map(REG)).dropna(subset=["region"])
    nat = a.groupby("age").n.sum()
    nat = 100 * nat / nat.sum()
    regs = [r for r in REGIONS if r in set(a.region)]
    ncol = 4
    nrow = -(-len(regs) // ncol)
    fig = make_subplots(rows=nrow, cols=ncol, shared_xaxes=True, shared_yaxes=True, vertical_spacing=0.08, horizontal_spacing=0.03,
                        subplot_titles=regs)
    rows = []
    for i, reg in enumerate(regs):
        x = a[a.region == reg].groupby("age").n.sum()
        moy = float(np.dot(x.index.to_numpy(dtype=float) + 0.5, x.to_numpy(dtype=float)) / float(x.sum()))
        p = 100 * x / x.sum()
        rows += [dict(region=reg, age=int(k), n=int(x[k]), pct=round(float(p[k]), 3)) for k in x.index]
        rr, cc = i // ncol + 1, i % ncol + 1
        fig.add_trace(go.Scatter(x=nat.index, y=nat.values, mode="lines", line=dict(color="#bbb", width=1.5), fill="tozeroy",
                                 fillcolor="rgba(0,0,0,0.05)", hovertemplate="France, %{x} ans : %{y:.2f} %<extra></extra>", showlegend=False), rr, cc)
        fig.add_trace(go.Scatter(x=p.index, y=p.values, mode="lines", line=dict(color=BLEU, width=2),
                                 hovertemplate=reg + ", %{x} ans : %{y:.2f} %<extra></extra>", showlegend=False), rr, cc)
        fig.add_annotation(x=0.98, y=0.95, xref=f"x{'' if i == 0 else i + 1} domain", yref=f"y{'' if i == 0 else i + 1} domain",
                           text=f"âge moyen {fr(moy)}", showarrow=False, xanchor="right", font=dict(size=10, color=TXT2))
    fig.update_xaxes(range=[70, 108], tickvals=[70, 80, 90, 100], showgrid=False)
    ymax = max([float(nat.max())] + [r["pct"] for r in rows]) * 1.08
    fig.update_yaxes(gridcolor="#eee", ticksuffix=" %", range=[0, ymax])
    fig.update_annotations(font=dict(size=12, color=TXT))
    fig.update_layout(template="simple_white", height=200 * nrow + 60, separators=", ",
                      font=dict(family="system-ui, sans-serif", size=11, color=TXT), margin=dict(l=50, r=20, t=40, b=30))
    return fig, pd.DataFrame(rows)


def fig_departements(dep, e70, seuil):
    import plotly.graph_objects as go
    d = dep[(dep.sexe == 0) & (dep.n >= seuil)].copy()
    d["lib"] = d.dep.map(lambda x: f"{NOMS.get(x, x)} ({x})")
    d = d.sort_values("ec_l")
    d["coul"] = np.where(d.ec_l >= 0, BLEU, ORANGE)
    fig = go.Figure(go.Bar(x=d.ec_l, y=d.lib, orientation="h", marker_color=d.coul, marker_line_width=0,
                           error_x=dict(type="data", array=d.ic95, color="rgba(0,0,0,0.35)", thickness=1, width=0),
                           customdata=np.c_[d.ec_l + e70[0], d.n, d.ic95],
                           hovertemplate="<b>%{y}</b><br>e70 %{customdata[0]:.2f} ans (%{x:+.2f})<br>± %{customdata[2]:.2f} · "
                                         "%{customdata[1]:,} natifs<extra></extra>"))
    fig.update_layout(template="simple_white", height=14 * len(d) + 80, separators=", ", bargap=0.25,
                      font=dict(family="system-ui, sans-serif", size=11, color=TXT), margin=dict(l=200, r=20, t=30, b=40),
                      xaxis=dict(title="écart à la moyenne nationale (années), avec intervalle à 95 %", side="top", gridcolor="#eee",
                                 zeroline=True, zerolinecolor="#999"),
                      yaxis=dict(tickfont=dict(size=9)))
    return fig


def tableau(df, cols, titres):
    h = "<table><tr>" + "".join(f"<th>{t}</th>" for t in titres) + "</tr>"
    for r in df.itertuples():
        h += "<tr>" + "".join(f"<td>{getattr(r, c)}</td>" for c in cols) + "</tr>"
    return h + "</table>"


SCRIPT_CARTE = r"""
(function(){const gd=window.gdM5,sn=document.getElementById('m5-niveau'),ss=document.getElementById('m5-sexe');
 function maj(){const niv=sn.value,s=ss.value,k=niv==='bv'?0:M5.trace_dep;
  const vis=gd.data.map((t,i)=>i===k||(niv==='bv'&&t.type==='scattergeo'));
  const d=M5.carte[niv][s];Plotly.restyle(gd,{visible:vis});Plotly.restyle(gd,{z:[d.z],text:[d.text]},[k]);}
 sn.onchange=maj;ss.onchange=maj;})();
"""
# la recherche ne dépend pas de la carte (qui a besoin d'internet pour le fond plotly)
SCRIPT_RECHERCHE = r"""
(function(){const inp=document.getElementById('m5-cherche'),out=document.getElementById('m5-res');
 const sans=s=>s.normalize('NFD').replace(/[̀-ͯ]/g,'').toLowerCase();
 const f=(v,d=1,sg=false)=>(sg&&v>=0?'+':'')+v.toFixed(d).replace('.',',').replace('-','−');
 inp.oninput=function(){const q=sans(inp.value.trim());if(q.length<2){out.innerHTML='';return}
  const r=M5.communes.filter(c=>sans(c[1]).startsWith(q)||c[0]===q).slice(0,15);
  if(!r.length){out.innerHTML='<p>Aucune commune (au moins '+M5.recherche_min+' natifs morts à 70 ans ou plus).</p>';return}
  let h='<table><tr><th>Commune</th><th>Dép.</th><th>Natifs</th><th>e70 brute</th><th>e70 lissée</th><th>Hommes</th><th>Femmes</th><th>Rang</th></tr>';
  for(const c of r){h+='<tr><td>'+c[1]+'</td><td>'+c[2]+'</td><td>'+c[3].toLocaleString('fr-FR')+'</td><td>'+f(M5.e70[0]+c[4])+' ± '+f(c[5])+
   '</td><td><b>'+f(M5.e70[0]+c[6])+'</b> ('+f(c[6],1,true)+')</td><td>'+(c[7]===null?'–':f(M5.e70[1]+c[7]))+'</td><td>'+(c[8]===null?'–':f(M5.e70[2]+c[8]))+
   '</td><td>'+c[9]+' / '+M5.communes.length+'</td></tr>'}
  out.innerHTML=h+'</table>'};
})();
"""


# ---------------------------------------------------------------- page
def main():
    cfg = config()
    m = dict(DEFAUTS, **cfg.get("m5", {}))
    ap = argparse.ArgumentParser()
    ap.add_argument("--nes-de", type=int, default=m["nes_de"])
    ap.add_argument("--nes-a", type=int, default=m["nes_a"])
    a = ap.parse_args()
    m["nes_de"], m["nes_a"] = a.nes_de, a.nes_a
    seuil = cfg["analyse"]["seuil_diffusion"]
    base = cfg["chemins"]["base"]
    src = os.path.join(base, "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", "M5_longevite")
    con = connexion(cfg)

    ch = Chrono(f"M5 : longévité par lieu de naissance (nés {m['nes_de']}-{m['nes_a']}, morts à {m['age_min']} ans ou plus)")
    ref, com, ages = extraire(con, src, m)
    N = int(ref.n.sum())
    e70 = {s: float((ref[ref.sexe == s].moy * ref[ref.sexe == s].n).sum() / ref[ref.sexe == s].n.sum()) - m["age_min"] for s in (1, 2)}
    e70[0] = float((ref.moy * ref.n).sum() / N) - m["age_min"]
    print(f"{N:,} personnes ; e70 nationale : ensemble {e70[0]:.2f}, hommes {e70[1]:.2f}, femmes {e70[2]:.2f}")
    dep, bv, cm, infos = calculer(com)
    for s, i in infos.items():
        print(f"  {SEXES[s]:9s} σ = {i['sigma']:.2f} ans ; dispersion réelle τ : départements {i['tau_dep']:.2f}, "
              f"bassins de vie (autour du dép.) {i['tau_bv']:.2f}, communes (autour du BV) {i['tau_com']:.2f}")
    ref.assign(e70=ref.moy - m["age_min"]).round(3).to_csv(os.path.join(out, "M5_generations.csv"), index=False)
    # contrôle de la censure : la dernière génération ne doit pas décrocher
    for s in (1, 2):
        r = ref[ref.sexe == s].set_index("an").moy
        if len(r) >= 6 and r.iloc[-1] < r.iloc[-6:-1].mean() - 0.3:
            print(f"!! {SEXES[s]} : la génération {r.index[-1]} décroche ({r.iloc[-1] - m['age_min']:.2f} contre "
                  f"{r.iloc[-6:-1].mean() - m['age_min']:.2f}) : des vivants manquent, baisser --nes-a")

    pas = os.path.join(base, "passage_cog.csv")
    libs = {}
    if os.path.exists(pas):
        p = pd.read_csv(pas, dtype=str).dropna(subset=["code_2026", "libelle"])
        libs = dict(zip(p.code_2026, p.libelle))
        lib_bv = dict(zip(p.bv, p.lib_bv))
    else:
        lib_bv = {}
    # CSV (effectifs >= seuil de diffusion)
    def large(t, cle):
        w = t.pivot(index=cle, columns="sexe", values=["n", "ec", "ec_l", "ic95"])
        w.columns = [f"{c}_{ {0: 'ens', 1: 'h', 2: 'f'}[s]}" for c, s in w.columns]
        w = w.reset_index()
        for s, k in ((0, "ens"), (1, "h"), (2, "f")):
            w[f"e70_{k}"] = (e70[s] + w[f"ec_{k}"]).round(3)
            w[f"e70_lisse_{k}"] = (e70[s] + w[f"ec_l_{k}"]).round(3)
        return w[w.n_ens >= seuil].round(3)
    d_csv = large(dep, "dep").assign(nom=lambda x: x.dep.map(NOMS))
    d_csv = d_csv.merge(dep[dep.sexe == 0][["dep", "pct_etr"]].round(2), on="dep").sort_values("e70_lisse_ens", ascending=False)
    d_csv.to_csv(os.path.join(out, "M5_departements.csv"), index=False)
    large(bv, "bv").assign(lib_bv=lambda x: x.bv.map(lib_bv)).sort_values("e70_lisse_ens", ascending=False).to_csv(
        os.path.join(out, "M5_bv.csv"), index=False)
    c_csv = large(cm, "com").assign(libelle=lambda x: x.com.map(libs), dep=lambda x: x.com.map(cm.drop_duplicates("com").set_index("com").dep))
    c_csv.sort_values("e70_lisse_ens", ascending=False).to_csv(os.path.join(out, "M5_communes.csv"), index=False)
    print(f"{len(d_csv)} départements, {len(c_csv):,} communes (>= {seuil} natifs) -> {out}")
    ch.fin()

    ch = Chrono("M5 : page")
    import plotly.io as pio  # noqa
    tol = m["simplification"]
    fc_bv = fc_dep = None
    p_bv = os.path.join(base, "bv_contours.geojson")
    if os.path.exists(p_bv):
        fc_bv = V1.fond_bv(p_bv, tol)
    else:
        print("bv_contours.geojson absent (lance src/51_fond_bv.py) : carte par bassin de vie ignorée")
    try:
        M3 = importlib.import_module("M3_patronymes")
        fc_dep = M3.fond_dep(cfg, tol)
    except SystemExit as e:
        print(f"Fond des départements indisponible ({e}) : carte départementale ignorée")
    if fc_bv is not None:
        for f in fc_bv["features"]:
            f["properties"]["lib_bv"] = lib_bv.get(f["id"]) or f["properties"].get("lib_bv")
    fig_c = donnees_c = None
    if fc_bv is not None or fc_dep is not None:
        fig_c, donnees_c = carte(fc_bv, fc_dep, bv, dep, e70, seuil)
    f_gen = fig_generations(ref, m)
    f_reg, w_reg = fig_regions(dep, e70)
    f_dist, dist = fig_distributions(ages)
    dist.to_csv(os.path.join(out, "M5_regions_ages.csv"), index=False)
    f_dep = fig_departements(dep, e70, seuil)

    # classement des communes (effectif suffisant, valeur lissée)
    c0 = cm[cm.sexe == 0].copy()
    c0["lib"] = c0.com.map(lambda c: libs.get(c, c))
    c0["dep_lib"] = c0.dep.map(lambda d: NOMS.get(d, d))
    grandes = c0[c0.n >= m["commune_min"]].sort_values("ec_l", ascending=False)
    for t in (grandes,):
        t["e70_"] = (e70[0] + t.ec_l).map(lambda v: f"<b>{fr(v)}</b>")
        t["brut_"] = [f"{fr(e70[0] + e)} ± {fr(i)}" for e, i in zip(t.ec, t.ic95)]
        t["n_"] = t.n.map(nb)
        t["ec_"] = t.ec_l.map(lambda v: fr(v, 2, True))
    cols, tit = ["lib", "dep_lib", "n_", "e70_", "ec_", "brut_"], ["Commune", "Département", "Natifs (70+)", "e70 lissée", "écart", "e70 brute ± IC 95 %"]
    top = tableau(grandes.head(m["top"]), cols, tit)
    bas = tableau(grandes.tail(m["top"]).iloc[::-1], cols, tit)
    # recherche : communes d'au moins recherche_min natifs
    rmin = max(m["recherche_min"], seuil)
    rech = c0[c0.n >= rmin].sort_values("ec_l", ascending=False).reset_index(drop=True)
    sx = {s: cm[(cm.sexe == s) & (cm.n >= seuil)].set_index("com").ec_l for s in (1, 2)}
    communes = [[r.com, r.lib, r.dep, int(r.n), round(r.ec, 2), round(r.ic95, 2), round(r.ec_l, 2),
                 None if r.com not in sx[1].index else round(float(sx[1][r.com]), 2),
                 None if r.com not in sx[2].index else round(float(sx[2][r.com]), 2), i + 1] for i, r in enumerate(rech.itertuples())]

    i0 = infos[0]
    meilleure, pire = w_reg.index[-1], w_reg.index[0]
    ecart_reg = w_reg.ens.iloc[-1] - w_reg.ens.iloc[0]
    d0 = dep[(dep.sexe == 0) & (dep.n >= seuil)].sort_values("ec_l")
    css = ("body{font-family:system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#191919}"
           "p,li{color:#444;line-height:1.55}h2{margin-top:52px}table{border-collapse:collapse;margin:12px 0;font-size:13px}"
           "th,td{padding:4px 10px;text-align:left;border-bottom:1px solid #eee}th{color:#666;font-weight:600}"
           ".cols{display:flex;gap:32px;flex-wrap:wrap}.cols>div{flex:1;min-width:440px}"
           "select,input{font:inherit;font-size:14px;padding:6px 8px}.note{font-size:13px;color:#666}"
           ".chiffre{font-size:28px;font-weight:700;color:#191919}")
    html = ["<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>M5 : Où fallait-il naître pour vivre vieux ?</title>",
            f"<style>{css}</style></head><body>",
            "<h1>Où fallait-il naître pour vivre vieux ?</h1>",
            f"<p>Le fichier des décès commence en 1970. Mais tous ceux qui ont fêté leurs {m['age_min']} ans après 1970 y sont, "
            f"puisqu'ils sont morts depuis. Pour les générations nées entre <b>{m['nes_de']}</b> et <b>{m['nes_a']}</b>, presque "
            f"toutes éteintes aujourd'hui, l'âge moyen au décès de ceux qui ont passé {m['age_min']} ans donne donc l'<b>espérance "
            f"de vie à {m['age_min']} ans</b> de chaque lieu de naissance, sans avoir besoin de compter les naissances.</p>",
            f"<p><span class='chiffre'>{nb(N)}</span> personnes nées en France entre {m['nes_de']} et {m['nes_a']} et mortes à "
            f"{m['age_min']} ans ou plus. À {m['age_min']} ans, il leur restait en moyenne <b>{fr(e70[0], 2)} ans</b> à vivre : "
            f"{fr(e70[1], 2)} pour les hommes, {fr(e70[2], 2)} pour les femmes. Entre la région de naissance la plus favorisée "
            f"({meilleure}) et la moins favorisée ({pire}), l'écart est de <b>{fr(ecart_reg, 2)} an{'s' if ecart_reg >= 2 else ''}</b> ; "
            f"entre départements, de {d0.iloc[0].dep} {NOMS.get(d0.iloc[0].dep, '')} ({fr(e70[0] + d0.iloc[0].ec_l)} ans) "
            f"à {d0.iloc[-1].dep} {NOMS.get(d0.iloc[-1].dep, '')} ({fr(e70[0] + d0.iloc[-1].ec_l)} ans).</p>"]
    plotly_inclus = False

    def fh(f, post=None, div_id=None):
        nonlocal plotly_inclus
        s = f.to_html(full_html=False, include_plotlyjs=not plotly_inclus, config={"displaylogo": False}, post_script=post, div_id=div_id)
        plotly_inclus = True
        return s

    if fig_c is not None:
        niveaux = (["<option value='bv'>par bassin de vie</option>"] if fc_bv is not None else []) + \
                  (["<option value='dep'>par département</option>"] if fc_dep is not None else [])
        trace_dep = 1 + len(fc_bv.get("encarts", [])) if fc_bv is not None else 0
        dj = json.dumps({"carte": {k: {str(s): v for s, v in d.items()} for k, d in donnees_c.items()},
                         "trace_dep": trace_dep, "communes": communes, "e70": [e70[0], e70[1], e70[2]],
                         "recherche_min": rmin}, ensure_ascii=False, separators=(",", ":"))
        post = V1.BLOQUE_DEZOOM + "window.gdM5=document.getElementById('{plot_id}');" + SCRIPT_CARTE
        html += [f"<script>const M5={dj};</script>", "<h2>1. La carte</h2>",
                 f"<p>Écart de l'espérance de vie à {m['age_min']} ans des natifs de chaque territoire à la moyenne nationale, "
                 "à génération et sexe égaux. <b>Bleu : on y vivait plus vieux</b> ; orange : moins vieux. Les petits territoires "
                 "sont ramenés vers leur département (ou leur bassin de vie pour les communes) d'autant plus qu'ils ont peu de "
                 f"natifs : la valeur brute et son intervalle de confiance sont dans l'infobulle. Les cases de moins de {seuil} natifs sont masquées.</p>",
                 "<p><select id='m5-niveau'>" + "".join(niveaux) + "</select> <select id='m5-sexe'><option value='0'>ensemble</option>"
                 "<option value='1'>hommes</option><option value='2'>femmes</option></select></p>",
                 fh(fig_c, post)]
    else:
        dj = None
    html += ["<h2>2. Par région de naissance</h2>",
             f"<p>Espérance de vie à {m['age_min']} ans des natifs de chaque région, hommes et femmes (trait noir : ensemble, "
             "standardisé). L'écart entre les sexes, environ "
             f"{fr(e70[2] - e70[1])} ans, est bien plus grand que l'écart entre régions.</p>", fh(f_reg),
             f"<p>Distribution des âges au décès (à partir de {m['age_min']} ans) des natifs de chaque région, la France en gris. "
             "Une courbe décalée vers la droite : des natifs qui meurent plus tard.</p>", fh(f_dist),
             "<h2>3. Le classement des départements</h2>",
             f"<p>Écart lissé à la moyenne nationale (ensemble, standardisé) et intervalle de confiance à 95 % de la valeur brute. "
             f"Dispersion estimée de la « vraie » longévité entre départements : {fr(i0['tau_dep'], 2)} an ; entre bassins de vie d'un "
             f"même département : {fr(i0['tau_bv'], 2)} ; entre communes d'un même bassin : {fr(i0['tau_com'], 2)}. "
             f"À titre de comparaison, l'âge au décès varie de {fr(i0['sigma'], 1)} ans (écart type) d'une personne à l'autre.</p>",
             fh(f_dep),
             "<h2>4. Les communes</h2>",
             f"<p>Communes d'au moins {nb(m['commune_min'])} natifs morts à {m['age_min']} ans ou plus, valeur lissée "
             f"(une commune de cette liste garde en médiane {fr(100 * float(grandes.poids.median()), 0)} % de son écart brut au bassin de vie, "
             "une grande ville presque tout).</p>",
             f"<div class='cols'><div><h3>Où l'on vivait le plus vieux</h3>{top}</div><div><h3>Où l'on vivait le moins vieux</h3>{bas}</div></div>"]
    if dj is not None:
        html += [f"<h3>Tape ta commune de naissance</h3><p><input id='m5-cherche' placeholder='ex. Rodez' size='32' autocomplete='off'> "
                 f"<span class='note'>{nb(len(communes))} communes d'au moins {rmin} natifs</span></p><div id='m5-res'></div>",
                 f"<script>{SCRIPT_RECHERCHE}</script>"]
    html += ["<h2>5. Méthode et limites</h2><ul>",
             f"<li><b>Générations éteintes.</b> Nés {m['nes_de']}-{m['nes_a']} : ils ont eu {m['age_min']} ans entre "
             f"{m['nes_de'] + m['age_min']} et {m['nes_a'] + m['age_min']}, quand le fichier est complet (1970-1972 sont incomplets, "
             f"d'où le départ en {m['nes_de']}). En 2025, la génération {m['nes_a']} a {2025 - m['nes_a']} ans : ses survivants, "
             "absents du fichier, sont trop peu nombreux pour peser. Le graphique ci-dessous sert de contrôle : si la dernière "
             "génération décrochait, c'est qu'il manquerait des vivants.</li>",
             "<li><b>Standardisation.</b> Chaque personne est comparée à la moyenne de sa génération et de son sexe ; l'écart d'un "
             "territoire ne dépend donc pas de sa part de femmes ni de l'âge de ses natifs.</li>",
             "<li><b>Petits effectifs.</b> Lissage bayésien empirique emboîté : département → bassin de vie → commune. "
             "Un territoire de n natifs garde la part τ² / (τ² + σ²/n) de son écart à l'échelon du dessus.</li>",
             "<li><b>Morts à l'étranger.</b> Seuls les décès transcrits à l'état civil français y sont. Les natifs partis pour de bon "
             f"(émigration, retraite au Portugal ou en Espagne) manquent : en moyenne {fr(100 * dep[dep.sexe == 0].n_etr.sum() / max(N, 1), 2)} % "
             "des personnes retenues sont mortes à l'étranger (colonne pct_etr de M5_departements.csv). Si les émigrés vivent plus ou moins "
             "vieux que ceux restés, l'e70 du lieu en est biaisée.</li>",
             "<li><b>Lieu de naissance, pas lieu de vie.</b> Pour ces générations, on naît encore à la maison : la commune de naissance "
             "est celle des parents. Mais la longévité mesurée cumule l'enfance sur place et toute la vie d'adulte, souvent ailleurs "
             "(V1). La carte dit « où il valait mieux naître », pas « où il fait bon vieillir ».</li>",
             "<li><b>Paris, Lyon, Marseille</b> par arrondissement de naissance.</li></ul>",
             f"<p>Espérance de vie à {m['age_min']} ans par génération (France entière) :</p>", fh(f_gen),
             "<p class='note'>Source : INSEE, fichier des personnes décédées 1970-2025 ; COG 2026 ; bassins de vie 2022. "
             "Données : M5_departements.csv, M5_bv.csv, M5_communes.csv, M5_generations.csv, M5_regions_ages.csv.</p></body></html>"]
    dest = os.path.join(out, "M5_longevite.html")
    with open(dest, "w", encoding="utf-8") as f:
        f.write("\n".join(html))
    print(f"-> {dest} ({os.path.getsize(dest) // 1024:,} Ko)")
    ch.fin()


if __name__ == "__main__":
    main()
