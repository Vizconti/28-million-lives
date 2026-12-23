#!/usr/bin/env python3
"""M3. Patronymes : d'où viennent les noms, et comment ils se dispersent.

Le fichier des décès donne le nom de naissance (les femmes y figurent sous leur nom de jeune fille),
avec la commune de naissance et celle du décès : chaque nom a donc une géographie, génération par génération.

  Berceau d'un nom = département de naissance le plus fréquent de ses porteurs nés avant 1915
  (`[m3] generations`, première tranche), s'il y en a au moins `berceau_min`.
  Nom « localisé » = au moins `localise_min` (40 %) de ces porteurs anciens nés dans le berceau.

La page M3_patronymes.html contient :
  1) « Tape ton nom » : quatre cartes par département (naissances avant 1915, 1915-1944, après 1945, décès),
     en fréquence (porteurs pour 10 000 personnes de la même génération) ou en nombre, et une fiche
     (berceau, part née dans le berceau et distance berceau -> décès par génération).
     Noms d'au moins `noms_min` porteurs décédés ; cases de moins de `seuil_diffusion` masquées.
  2) Le grand brassage : pour les noms localisés, part des porteurs nés (et morts) dans le département berceau
     et distance médiane berceau -> lieu de décès, par décennie de naissance et région du berceau.
     Pour éviter un biais (le berceau est par construction le département le plus fréquent), le berceau est
     calculé sur une moitié des porteurs (tirage fixe par hash de l'identifiant) et mesuré sur l'autre.
  3) Nuage des noms localisés : part née dans le berceau avant 1915 contre après 1945 (qui reste, qui part).
  4) Tableaux : les noms les plus régionaux de chaque région, les plus casaniers, les plus dispersés.

  py -3.12 src/M3_patronymes.py
  py -3.12 src/M3_patronymes.py --noms-min 500        # page plus légère
Sorties : sorties/M3_patronymes/M3_patronymes.html, M3_noms.csv, M3_brassage.csv ;
          data/base/dep_contours.geojson (fond des départements, fabriqué une fois depuis communes-100m.geojson)
"""
import argparse
import importlib
import json
import os
import sys

import pandas as pd

from commun import config, chemin, connexion, sql_path, exiger, Chrono

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
V1 = importlib.import_module("V1_matrice_flux")
REG = dict(V1.REG)
NOMS = dict(V1.NOMS_DEP, **V1.NOMS_DOM)
TXT, TXT2 = V1.TXT, V1.TXT2
NORM = "trim(regexp_replace(strip_accents(upper(coalesce({x}, ''))), '\\s+', ' ', 'g'))"
# couleurs des régions (lignes et nuage) : 13 régions + outre-mer, teintes distinctes
COUL_REG = {
    "Île-de-France": "#5b5b5b", "Hauts-de-France": "#8c6bb1", "Normandie": "#3c8dbc", "Bretagne": "#1b4f9c",
    "Pays de la Loire": "#41ab5d", "Centre-Val de Loire": "#a6a637", "Grand Est": "#d62f6f",
    "Bourgogne-Franche-Comté": "#b07aa1", "Nouvelle-Aquitaine": "#2bb0a8", "Auvergne-Rhône-Alpes": "#e6862c",
    "Occitanie": "#c4473a", "Provence-Alpes-Côte d'Azur": "#f2b134", "Corse": "#7a3e12", "Outre-mer": "#17becf",
}


def nb(v):
    return f"{int(round(v)):,}".replace(",", " ")


def pc(v, d=0):
    return "–" if v != v or v is None else f"{100 * v:.{d}f} %".replace(".", ",")


def params(cfg):
    m = dict(cfg.get("m3", {}))
    m.setdefault("deces_de", 1972)
    m.setdefault("generations", [[1850, 1914], [1915, 1944], [1945, 2025]])
    m.setdefault("berceau_min", 30)
    m.setdefault("localise_min", 0.4)
    m.setdefault("noms_min", 300)
    m.setdefault("simplification", 0.01)
    return m


def region(dep):
    return "Outre-mer" if str(dep).startswith("97") else REG.get(dep, "?")


def lib_gen(g, k, n):
    a, b = g
    return f"nés avant {b + 1}" if k == 0 else (f"nés en {a} et après" if k == n - 1 else f"nés {a}-{b}")


# ---------------------------------------------------------------- fond des départements
def fond_dep(cfg, tol):
    base, ref = cfg["chemins"]["base"], cfg["chemins"]["ref"]
    dest = os.path.join(base, "dep_contours.geojson")
    if not os.path.exists(dest):
        from shapely.geometry import shape, mapping
        from shapely.ops import unary_union
        src = os.path.join(ref, "communes-100m.geojson")
        exiger(src, "src/00_telechargement.py")
        ch = Chrono("Fond des départements (une fois)")
        geoms = {}
        for f in json.load(open(src, encoding="utf-8")).get("features", []):
            code = str((f.get("properties") or {}).get("code") or f.get("id") or "")
            if len(code) != 5:
                continue
            dep = code[:3] if code.startswith("97") else code[:2]
            try:
                geoms.setdefault(dep, []).append(shape(f["geometry"]).buffer(0))
            except Exception:
                pass
        fc = {"type": "FeatureCollection", "features": []}
        for dep, gs in sorted(geoms.items()):
            u = unary_union(gs).simplify(0.002, preserve_topology=True)
            fc["features"].append({"type": "Feature", "id": dep, "properties": {"bv": dep, "lib_bv": NOMS.get(dep, dep)},
                                   "geometry": mapping(u)})
        json.dump(fc, open(dest, "w", encoding="utf-8"))
        print(f"-> {dest} ({len(fc['features'])} départements)")
        ch.fin()
    return V1.fond_bv(dest, tol)   # mêmes encarts outre-mer que V1


# ---------------------------------------------------------------- calculs
def preparer(con, cfg, m):
    base = cfg["chemins"]["base"]
    src = os.path.join(base, "deces_n.parquet")
    pas = os.path.join(base, "passage_cog.csv")
    exiger(src, "src/20_normalisation.py")
    exiger(pas, "src/20_normalisation.py")
    con.execute("""CREATE OR REPLACE MACRO km(a, b, c, d) AS
        2 * 6371 * asin(sqrt(pow(sin(radians(c - a) / 2), 2) + cos(radians(a)) * cos(radians(c)) * pow(sin(radians(d - b) / 2), 2)))""")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE geo AS
        SELECT code_2026 AS code, avg(TRY_CAST(lat AS DOUBLE)) lat, avg(TRY_CAST(lon AS DOUBLE)) lon
        FROM read_csv('{sql_path(pas)}', all_varchar=true) WHERE TRY_CAST(lat AS DOUBLE) IS NOT NULL GROUP BY 1""")
    gens = m["generations"]
    case_gen = "CASE " + " ".join(f"WHEN d.annee_naiss BETWEEN {a} AND {b} THEN {k}" for k, (a, b) in enumerate(gens)) + " END"
    ch = Chrono("Porteurs : nom, génération, lieux")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE p AS
        SELECT {NORM.format(x='d.nom')} AS nom, d.annee_naiss::SMALLINT AS an, ({case_gen})::TINYINT AS gen,
               CASE WHEN d.dep_naiss <> '99' THEN d.dep_naiss END AS dn,
               CASE WHEN d.dep_deces <> '99' THEN d.dep_deces END AS dd,
               (hash(d.id) % 2)::TINYINT AS moitie,
               gn.lat::FLOAT AS la_n, gn.lon::FLOAT AS lo_n, gd.lat::FLOAT AS la_d, gd.lon::FLOAT AS lo_d
        FROM read_parquet('{sql_path(src)}') d
        LEFT JOIN geo gn ON gn.code = d.com_naiss LEFT JOIN geo gd ON gd.code = d.com_deces
        WHERE d.annee_deces >= {m['deces_de']} AND d.annee_naiss BETWEEN {gens[0][0]} AND {gens[-1][1]}
          AND length({NORM.format(x='d.nom')}) > 1""")
    r = con.execute("SELECT count(*), count(DISTINCT nom) FROM p").fetchone()
    print(f"{r[0]:,} porteurs, {r[1]:,} noms distincts")
    ch.fin()
    return r


def berceaux(con, m, filtre, table):
    """Berceau = département de naissance modal des porteurs de la 1re génération (filtre = moitié éventuelle)."""
    con.execute(f"""CREATE OR REPLACE TEMP TABLE {table} AS
        WITH c AS (SELECT nom, dn, count(*) n FROM p WHERE gen = 0 AND dn IS NOT NULL {filtre} GROUP BY 1, 2),
        t AS (SELECT *, sum(n) OVER (PARTITION BY nom) tot,
                     row_number() OVER (PARTITION BY nom ORDER BY n DESC, dn) rg FROM c),
        b AS (SELECT nom, dn AS berceau, n AS n_berceau, tot AS n_anciens, n / tot AS part_anciens
              FROM t WHERE rg = 1 AND tot >= {m['berceau_min']})
        SELECT b.*, avg(p.la_n) AS la_b, avg(p.lo_n) AS lo_b
        FROM b JOIN p ON p.nom = b.nom AND p.dn = b.berceau AND p.gen = 0 {filtre.replace('moitie', 'p.moitie')}
        GROUP BY ALL""")
    return con.execute(f"SELECT count(*), count(*) FILTER (WHERE part_anciens >= {m['localise_min']}) FROM {table}").fetchone()


def brassage(con, m):
    """Courbes par décennie de naissance et région du berceau (berceau sur la moitié 0, mesure sur la moitié 1)."""
    con.register("_reg", pd.DataFrame({"dep": list(REG) + ["971", "972", "973", "974", "976"],
                                       "region": list(REG.values()) + ["Outre-mer"] * 5}))
    q = f"""SELECT {{grp}} AS region, (p.an // 10 * 10)::INTEGER AS decennie, count(*) AS n,
               avg((p.dn = b.berceau)::INT) FILTER (WHERE p.dn IS NOT NULL) AS part_nes,
               avg((p.dd = b.berceau)::INT) FILTER (WHERE p.dd IS NOT NULL) AS part_morts,
               median(km(b.la_b, b.lo_b, p.la_n, p.lo_n)) AS km_naiss,
               median(km(b.la_b, b.lo_b, p.la_d, p.lo_d)) AS km_deces,
               count(DISTINCT p.nom) AS noms
        FROM p JOIN bc_moitie b ON b.nom = p.nom JOIN _reg r ON r.dep = b.berceau
        WHERE p.moitie = 1 AND b.part_anciens >= {m['localise_min']}
        GROUP BY ALL"""
    d = pd.concat([con.execute(q.format(grp="r.region")).df(), con.execute(q.format(grp="'Tous les noms localisés'")).df()])
    return d.sort_values(["region", "decennie"])


def stats_noms(con, m):
    """Une ligne par nom d'au moins noms_min porteurs : berceau (tous porteurs) et mesures par génération."""
    ng = len(m["generations"])
    gcols = ", ".join(
        f"count(*) FILTER (WHERE p.gen = {k} AND p.dn IS NOT NULL) AS n{k}, "
        f"avg((p.dn = b.berceau)::INT) FILTER (WHERE p.gen = {k} AND p.dn IS NOT NULL) AS nes{k}, "
        f"avg((p.dd = b.berceau)::INT) FILTER (WHERE p.gen = {k} AND p.dd IS NOT NULL) AS morts{k}, "
        f"median(km(b.la_b, b.lo_b, p.la_d, p.lo_d)) FILTER (WHERE p.gen = {k}) AS km{k}" for k in range(ng))
    return con.execute(f"""
        WITH t AS (SELECT nom, count(*) AS porteurs FROM p GROUP BY 1 HAVING count(*) >= {m['noms_min']})
        SELECT t.nom, t.porteurs, b.berceau, b.n_anciens, b.part_anciens, {gcols}
        FROM t LEFT JOIN bc_tous b ON b.nom = t.nom LEFT JOIN p ON p.nom = t.nom
        GROUP BY ALL ORDER BY t.porteurs DESC""").df()


def couches(con, m, seuil, deps):
    """Comptes par nom × département pour les cartes (naissances par génération, puis décès), cases >= seuil."""
    ng = len(m["generations"])
    idx = {d: i for i, d in enumerate(deps)}
    con.register("_deps", pd.DataFrame({"dep": deps, "i": range(len(deps))}))
    sel = " UNION ALL ".join([f"SELECT nom, {k} AS c, dn AS dep FROM p WHERE gen = {k} AND dn IS NOT NULL" for k in range(ng)]
                             + [f"SELECT nom, {ng} AS c, dd AS dep FROM p WHERE dd IS NOT NULL"])
    con.execute(f"CREATE OR REPLACE TEMP VIEW _couches AS {sel}")
    tot = con.execute("SELECT c, dep, count(*) n FROM _couches GROUP BY ALL").df()
    totaux = [[0] * len(deps) for _ in range(ng + 1)]
    for r in tot.itertuples():
        if r.dep in idx:
            totaux[r.c][idx[r.dep]] = int(r.n)
    cases = con.execute(f"""SELECT x.nom, x.c, d.i, count(*)::INTEGER n FROM _couches x
        JOIN (SELECT nom FROM p GROUP BY 1 HAVING count(*) >= {m['noms_min']}) t ON t.nom = x.nom
        JOIN _deps d ON d.dep = x.dep GROUP BY ALL HAVING count(*) >= {seuil}""").df()
    return totaux, cases


# ---------------------------------------------------------------- figures
def fig_courbes(br, col, titre, ytitre, pourcent, seuil):
    import plotly.graph_objects as go
    fig = go.Figure()
    for reg, d in br.groupby("region", sort=False):
        d = d[d.n >= 20 * seuil]
        if len(d) < 3:
            continue
        tous = reg.startswith("Tous")
        y = d[col] * (100 if pourcent else 1)
        fig.add_trace(go.Scatter(
            x=d.decennie, y=y, name=reg, mode="lines+markers",
            line=dict(color="#191919" if tous else COUL_REG.get(reg, "#999"), width=4 if tous else 1.8,
                      dash="solid"), marker=dict(size=5),
            customdata=list(zip(d.n.map(nb), d.noms.map(nb), d.decennie.map(lambda a: f"{a}-{a + 9}"))),
            hovertemplate=f"<b>{reg}</b><br>nés en %{{customdata[2]}} : %{{y:.0f}}{' %' if pourcent else ' km'}"
                          "<br>%{customdata[0]} porteurs, %{customdata[1]} noms<extra></extra>"))
    fig.add_vrect(x0=1940, x1=1985, fillcolor="#eee", opacity=0.5, line_width=0, layer="below",
                  annotation_text="nés après 1945 : seuls ceux morts avant 2025 (souvent jeunes)",
                  annotation_position="top left", annotation_font_size=11, annotation_font_color=TXT2)
    fig.update_layout(template="simple_white", height=460, separators=", ", title=dict(text=titre, x=0.01, font=dict(size=15)),
                      font=dict(family="system-ui, sans-serif", size=13, color=TXT), hovermode="closest",
                      xaxis=dict(title="décennie de naissance", dtick=10),
                      yaxis=dict(title=ytitre, rangemode="tozero", ticksuffix=" %" if pourcent else ""),
                      legend=dict(font=dict(size=11)), margin=dict(l=60, r=10, t=50, b=50))
    return fig


def fig_nuage(st, m, labels):
    import plotly.graph_objects as go
    ng = len(m["generations"]) - 1
    d = st[(st.part_anciens >= m["localise_min"]) & (st.n0 >= 40) & (st[f"n{ng}"] >= 40)].copy()
    d["region"] = d.berceau.map(region)
    x0 = max(0, 100 * m["localise_min"] - 5)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=[x0, 100], y=[x0, 100], mode="lines", line=dict(color="#bbb", dash="dot", width=1),
                             hoverinfo="skip", showlegend=False))
    for reg, g in d.groupby("region"):
        fig.add_trace(go.Scatter(
            x=100 * g.nes0, y=100 * g[f"nes{ng}"], mode="markers", name=reg,
            marker=dict(size=(g.porteurs ** 0.5 / 4).clip(4, 22), color=COUL_REG.get(reg, "#999"), opacity=0.65,
                        line=dict(width=0.5, color="white")),
            text=g.nom, customdata=list(zip(g.berceau.map(lambda x: f"{NOMS.get(x, x)} ({x})"), g.porteurs.map(nb))),
            hovertemplate="<b>%{text}</b> : berceau %{customdata[0]}<br>"
                          f"{labels[0]} : %{{x:.0f}} % dans le berceau<br>{labels[ng]} : %{{y:.0f}} %"
                          "<br>%{customdata[1]} porteurs<extra></extra>"))
    # quelques noms écrits : les plus gros de chaque région
    lab = d.sort_values("porteurs", ascending=False).groupby("region").head(2)
    fig.add_trace(go.Scatter(x=100 * lab.nes0, y=100 * lab[f"nes{ng}"], text=lab.nom, mode="text", textposition="top center",
                             textfont=dict(size=10, color=TXT2), hoverinfo="skip", showlegend=False))
    fig.update_layout(template="simple_white", height=620, separators=", ",
                      title=dict(text=f"Qui reste, qui part : {nb(len(d))} noms localisés", x=0.01, font=dict(size=15)),
                      font=dict(family="system-ui, sans-serif", size=13, color=TXT),
                      xaxis=dict(title=f"{labels[0]} : % nés dans le département berceau (au moins {pc(m['localise_min'])} par définition)",
                                 range=[x0, 100], ticksuffix=" %"),
                      yaxis=dict(title=f"{labels[ng]} : % nés dans le berceau", range=[0, 100], ticksuffix=" %"),
                      legend=dict(font=dict(size=11)), margin=dict(l=60, r=10, t=50, b=50))
    return fig, d


def tableau(df, cols, titres):
    h = "<table><tr>" + "".join(f"<th>{t}</th>" for t in titres) + "</tr>"
    for r in df.itertuples():
        h += "<tr>" + "".join(f"<td>{getattr(r, c)}</td>" for c in cols) + "</tr>"
    return h + "</table>"


# ---------------------------------------------------------------- page « tape ton nom »
SCRIPT = r"""
const P=/*DATA*/null;
(function(){
 const NG=P.gens.length, NC=NG+1, idx={};P.noms.forEach((r,i)=>idx[r[0]]=i);
 const nb=v=>Math.round(v).toLocaleString('fr-FR'), pc=v=>v==null?'–':Math.round(100*v)+' %';
 const km=v=>v==null?'–':(v<10?v.toFixed(0):Math.round(v/5)*5)+' km';
 const norm=s=>s.normalize('NFD').replace(/\p{M}/gu,'').toUpperCase().replace(/['’-]/g,' ').replace(/\s+/g,' ').trim();
 const inp=document.getElementById('nom'),sug=document.getElementById('sugg'),fiche=document.getElementById('fiche'),mes=document.getElementById('mesure');
 const gd=document.getElementById('cartes');
 const titres=P.gens.map(g=>'Naissances, '+g).concat(['Décès '+P.deces_de+'-2025']);
 const geos={};const W=1/NC;
 for(let c=0;c<NC;c++){geos['geo'+(c?c+1:'')]={domain:{x:[c*W+0.004,(c+1)*W-0.004],y:[0,0.93]},projection:{type:'mercator'},visible:false,
   lataxis:{range:P.lat},lonaxis:{range:P.lon},bgcolor:'rgba(0,0,0,0)'}}
 function montrer(nom){
  const k=idx[nom];if(k===undefined){fiche.innerHTML='<b>'+nom+'</b> : absent de la page (moins de '+nb(P.noms_min)+' porteurs décédés depuis '+P.deces_de+', ou orthographe différente).';return}
  const r=P.noms[k],[_,tot,bi,pa,na]=r,G=r[5],L=r[6],freq=mes.value==='f';
  // fiche
  let h='<b style="font-size:18px">'+nom+'</b> · '+nb(tot)+' porteurs décédés entre '+P.deces_de+' et 2025 (nom de naissance, hommes et femmes)<br>';
  if(bi<0)h+='Trop peu de porteurs nés avant '+P.b+' pour situer un berceau.';
  else{const lb=P.libs[bi];
   h+=(pa>=P.loc?'Berceau : <b>'+lb+'</b> : '+pc(pa)+' des '+nb(na)+' porteurs nés avant '+P.b+' y sont nés.':
      'Nom déjà dispersé avant '+P.b+' : département le plus fréquent '+lb+' avec seulement '+pc(pa)+' des naissances.');
   h+='<br>Nés dans ce département : '+G.map((g,i)=>'<b>'+pc(g[1])+'</b> <span class=m>('+P.gens[i]+')</span>').join(' → ');
   h+='<br>Distance médiane de ce département au lieu de décès : '+G.map((g,i)=>'<b>'+km(g[3])+'</b>').join(' → ');}
  fiche.innerHTML=h;
  // cartes
  const val=[];let vmax=0,vmin=Infinity;
  for(let c=0;c<NC;c++){const z=new Array(P.deps.length).fill(null),txt=P.libs.map(l=>'<b>'+l+'</b><br>moins de '+P.seuil+' porteurs');
   const a=L[c];for(let j=0;j<a.length;j+=2){const i=a[j],n=a[j+1],t=P.tot[c][i];const f=t>0?1e4*n/t:0;
    z[i]=freq?f:n;txt[i]='<b>'+P.libs[i]+'</b><br>'+nb(n)+' porteurs<br>'+f.toLocaleString('fr-FR',{maximumFractionDigits:1})+' pour 10 000 '+(c<NG?'naissances':'décès')+' du département';
    if(z[i]>0){vmax=Math.max(vmax,z[i]);vmin=Math.min(vmin,z[i])}}
   val.push([z,txt])}
  const zmax=Math.log10(Math.max(vmax,1e-6)),zmin=Math.max(Math.log10(Math.max(vmin,1e-6)),zmax-3);
  const ticks=[0.01,0.03,0.1,0.3,1,3,10,30,100,300,1000,3000,10000,30000,100000].filter(t=>Math.log10(t)>=zmin-1e-9&&Math.log10(t)<=zmax+1e-9);
  const traces=[],ann=[];
  for(let c=0;c<NC;c++){const [z,txt]=val[c];
   // fond : tous les départements en gris clair, avec leurs limites (les cases masquées restent visibles)
   traces.push({type:'choropleth',geojson:P.geo,locations:P.deps,z:P.deps.map(()=>0),text:val[c][1],hovertemplate:'%{text}<extra></extra>',
     colorscale:[[0,'#efedea'],[1,'#efedea']],showscale:false,geo:'geo'+(c?c+1:''),marker:{line:{width:0.6,color:'#a8a29c'}}});
   traces.push({type:'choropleth',geojson:P.geo,locations:P.deps,z:z.map(v=>v>0?Math.max(Math.log10(v),zmin):null),text:txt,
     hovertemplate:'%{text}<extra></extra>',coloraxis:'coloraxis',geo:'geo'+(c?c+1:''),marker:{line:{width:0.6,color:'#8f8780'}}});
   const n=L[c].reduce((s,v,j)=>s+(j%2?v:0),0);
   ann.push({text:'<b>'+titres[c]+'</b><br><span style="color:#666">'+nb(n)+' porteurs</span>',x:(c+0.5)*W,y:1,xref:'paper',yref:'paper',showarrow:false,font:{size:12}})}
  if(bi>=0)for(let c=0;c<NC;c++)traces.push({type:'scattergeo',lon:[P.cx[bi]],lat:[P.cy[bi]],mode:'markers',geo:'geo'+(c?c+1:''),
     marker:{symbol:'circle-open',size:16,color:'#191919',line:{width:2}},hoverinfo:'skip',showlegend:false});
  Plotly.react(gd,traces,Object.assign({height:380,margin:{l:0,r:0,t:44,b:0},showlegend:false,annotations:ann,
   font:{family:'system-ui, sans-serif',size:12,color:'#191919'},
   coloraxis:{colorscale:P.echelle,cmin:zmin,cmax:zmax,colorbar:{thickness:10,len:0.8,tickvals:ticks.map(Math.log10),
     ticktext:ticks.map(t=>t.toLocaleString('fr-FR')),title:{text:freq?'pour 10 000':'porteurs',side:'right'}}}},geos),
   {displayModeBar:false,scrollZoom:false,responsive:true});
  inp.value=nom;
 }
 function suggerer(){const q=norm(inp.value);sug.innerHTML='';if(q.length<2)return;const out=[];
  for(const r of P.noms){if(r[0].startsWith(q)){out.push(r[0]);if(out.length>=12)break}}
  sug.innerHTML=out.map(n=>'<span class=chip>'+n+'</span>').join(' ')||'<span class=m>aucun nom de la page ne commence par '+q+'</span>'}
 inp.addEventListener('input',suggerer);
 inp.addEventListener('keydown',e=>{if(e.key==='Enter'){montrer(norm(inp.value));sug.innerHTML=''}});
 document.addEventListener('click',e=>{if(e.target.classList.contains('chip')){montrer(e.target.textContent);sug.innerHTML=''}});
 mes.onchange=()=>montrer(norm(inp.value));
 document.getElementById('hasard').onclick=()=>{const l=P.localises;montrer(P.noms[l[Math.floor(Math.random()*l.length)]][0])};
 document.getElementById('exemples').innerHTML=P.exemples.map(n=>'<span class=chip>'+n+'</span>').join(' ');
 montrer(P.exemples[0]);
})();
"""


def main():
    cfg = config()
    m = params(cfg)
    ap = argparse.ArgumentParser()
    ap.add_argument("--noms-min", type=int, default=m["noms_min"], help="porteurs minimum pour figurer dans « tape ton nom »")
    a = ap.parse_args()
    m["noms_min"] = a.noms_min
    seuil = cfg["analyse"]["seuil_diffusion"]
    gens = m["generations"]
    ng = len(gens)
    labels = [lib_gen(g, k, ng) for k, g in enumerate(gens)]
    out = chemin(cfg, "sorties", "M3_patronymes")
    con = connexion(cfg)

    fc = fond_dep(cfg, m["simplification"])
    deps = [f["id"] for f in fc["features"]]
    from shapely.geometry import shape
    centres = [shape(f["geometry"]).representative_point() for f in fc["features"]]

    porteurs, nnoms = preparer(con, cfg, m)
    ch = Chrono("Berceaux")
    r_tous = berceaux(con, m, "", "bc_tous")
    r_moit = berceaux(con, m, "AND moitie = 0", "bc_moitie")
    print(f"Noms avec berceau (>= {m['berceau_min']} porteurs nés avant {gens[0][1] + 1}) : {r_tous[0]:,}, "
          f"dont localisés (>= {pc(m['localise_min'])} dans un département) : {r_tous[1]:,}")
    print(f"  (demi-échantillon pour les courbes : {r_moit[0]:,} noms, {r_moit[1]:,} localisés)")
    ch.fin()

    ch = Chrono("Le grand brassage, par décennie de naissance")
    br = brassage(con, m)
    br.round(4).to_csv(os.path.join(out, "M3_brassage.csv"), index=False)
    t = br[br.region.str.startswith("Tous")].set_index("decennie")
    print(t[["n", "noms", "part_nes", "part_morts", "km_naiss", "km_deces"]].round(3).to_string())
    ch.fin()

    ch = Chrono("Statistiques par nom")
    st = stats_noms(con, m)
    st.round(4).to_csv(os.path.join(out, "M3_noms.csv"), index=False)
    print(f"{len(st):,} noms d'au moins {m['noms_min']} porteurs")
    totaux, cases = couches(con, m, seuil, deps)
    ch.fin()

    # --- données de la page
    idx = {d: i for i, d in enumerate(deps)}
    lay = {nom: [[] for _ in range(ng + 1)] for nom in st.nom}
    for r in cases.sort_values(["nom", "c", "n"], ascending=[True, True, False]).itertuples(index=False):
        lay[r.nom][r.c] += [int(r.i), int(r.n)]

    def f(v, d=3):
        return None if v != v or v is None else round(float(v), d)

    noms = []
    for r in st.sort_values("nom").itertuples(index=False):
        bi = idx.get(r.berceau, -1) if isinstance(r.berceau, str) else -1
        G = [[int(getattr(r, f"n{k}")), f(getattr(r, f"nes{k}")), f(getattr(r, f"morts{k}")), f(getattr(r, f"km{k}"), 0)]
             for k in range(ng)]
        noms.append([r.nom, int(r.porteurs), bi, f(r.part_anciens) if bi >= 0 else None,
                     int(r.n_anciens) if bi >= 0 else 0, G, lay[r.nom]])
    loc = st[(st.part_anciens >= m["localise_min"])]
    pos = {n[0]: i for i, n in enumerate(noms)}
    loc_reg = loc.assign(region=loc.berceau.map(region)).sort_values("porteurs", ascending=False)
    exemples = list(loc_reg.groupby("region").head(1).sort_values("porteurs", ascending=False).nom.head(10))
    if not exemples:
        exemples = list(st.nom.head(5))
    data = {"gens": labels, "deces_de": m["deces_de"], "b": gens[0][1] + 1, "loc": m["localise_min"], "noms_min": m["noms_min"],
            "seuil": seuil, "deps": deps, "libs": [f"{NOMS.get(d, d)} ({d})" for d in deps], "geo": fc,
            "cx": [round(p.x, 3) for p in centres], "cy": [round(p.y, 3) for p in centres],
            "lat": [41.2, 51.3], "lon": V1.LON_CARTE, "tot": totaux, "echelle": V1.SEQ_ORANGE,
            "noms": noms, "localises": [pos[n] for n in loc.nom if n in pos], "exemples": exemples}
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    print(f"Données « tape ton nom » : {len(noms):,} noms, {len(js) // 1024:,} Ko")
    with open(os.path.join(out, "M3_site.json"), "w", encoding="utf-8") as fsite:  # repris par S_site.py
        fsite.write(js)

    # --- figures fixes
    fig_n = fig_courbes(br, "part_nes", "Part des porteurs nés dans le département berceau de leur nom",
                        "% nés dans le berceau", True, seuil)
    fig_m = fig_courbes(br, "part_morts", "Part des porteurs morts dans le département berceau de leur nom",
                        "% morts dans le berceau", True, seuil)
    fig_k = fig_courbes(br, "km_deces", "Distance médiane du berceau au lieu de décès", "km", False, seuil)
    fig_s, nuage = fig_nuage(st, m, labels)

    # --- tableaux
    def lib(d):
        return f"{NOMS.get(d, d)} ({d})"
    reg_top = (loc[loc.n_anciens >= 100].assign(region=lambda x: x.berceau.map(region))
               .sort_values("part_anciens", ascending=False).groupby("region").head(5))
    reg_top = reg_top.assign(b=reg_top.berceau.map(lib), p=reg_top.part_anciens.map(pc), n=reg_top.porteurs.map(nb))
    reg_top = reg_top.sort_values(["region", "part_anciens"], ascending=[True, False])
    tab_reg = ""
    for reg, g in reg_top.groupby("region"):
        tab_reg += f"<div><b>{reg}</b>" + tableau(g, ["nom", "b", "p", "n"], ["Nom", "Berceau", f"Nés au berceau ({labels[0]})", "Porteurs"]) + "</div>"
    ngx = ng - 1
    nu = nuage.assign(b=nuage.berceau.map(lib), p0=nuage.nes0.map(pc), p2=nuage[f"nes{ngx}"].map(pc), n=nuage.porteurs.map(nb),
                      ecart=nuage[f"nes{ngx}"] - nuage.nes0)
    casaniers = nu.sort_values(f"nes{ngx}", ascending=False).head(15)
    partis = nu.sort_values("ecart").head(15)
    cols, tit = ["nom", "b", "p0", "p2", "n"], ["Nom", "Berceau", labels[0], labels[ngx], "Porteurs"]

    css = ("body{font-family:system-ui,sans-serif;max-width:1200px;margin:24px auto;padding:0 16px;color:#191919}"
           "p,li{color:#444;line-height:1.5}h2{margin-top:48px}table{border-collapse:collapse;margin:8px 0 20px;font-size:13px}"
           "th,td{padding:3px 10px;text-align:left;border-bottom:1px solid #eee}th{color:#666;font-weight:600}"
           ".cols{display:flex;gap:28px;flex-wrap:wrap}.m{color:#888;font-size:12px}"
           ".chip{display:inline-block;padding:2px 9px;margin:2px;border:1px solid #ddd;border-radius:12px;cursor:pointer;font-size:13px;background:#fafafa}"
           ".chip:hover{background:#f6dcc7}#fiche{margin:12px 0;line-height:1.7}"
           "input,select,button{font:inherit;font-size:15px;padding:6px 9px}")
    import plotly.offline
    html = ["<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>M3 : Patronymes</title>",
            f"<style>{css}</style><script>{plotly.offline.get_plotlyjs()}</script></head><body>",
            "<h1>Patronymes : d'où viennent les noms, où ils finissent</h1>",
            f"<p>{nb(porteurs)} personnes décédées entre {m['deces_de']} et 2025, {nb(nnoms)} noms de famille. Le fichier donne "
            "le <b>nom de naissance</b> : les femmes y figurent sous leur nom de jeune fille, ce qui double l'effectif utile. "
            f"Chaque nom a un <b>berceau</b> : le département où sont nés le plus de ses porteurs nés avant {gens[0][1] + 1}. "
            f"{nb(r_tous[0])} noms ont assez de porteurs anciens pour en avoir un ; pour {nb(r_tous[1])} d'entre eux, au moins "
            f"{pc(m['localise_min'])} de ces porteurs anciens y sont nés : ce sont des noms <b>localisés</b>.</p>",
            "<h2>1. Tape ton nom</h2>",
            f"<p>Où naissaient les porteurs du nom, génération par génération, et où ils sont morts. En fréquence : porteurs pour "
            f"10 000 naissances (ou décès) du département dans la même génération, ce qui neutralise la taille des départements. "
            f"Noms d'au moins {nb(m['noms_min'])} porteurs décédés ; départements de moins de {seuil} porteurs en gris. "
            "Le cercle marque le berceau.</p>",
            "<p><input id='nom' placeholder='Nom de famille' autocomplete='off' style='min-width:260px'> "
            "<select id='mesure'><option value='f'>fréquence (pour 10 000)</option><option value='n'>nombre</option></select> "
            "<button id='hasard'>Un nom localisé au hasard</button></p><div id='sugg'></div>"
            "<p class='m'>Exemples (le plus porté de chaque région) : <span id='exemples'></span></p>",
            "<div id='fiche'></div><div id='cartes'></div>",
            "<script>" + SCRIPT.replace("/*DATA*/null", js) + "</script>"]

    def fh(fig):
        return fig.to_html(full_html=False, include_plotlyjs=False, config={"displaylogo": False})
    tous = br[br.region.str.startswith("Tous")].set_index("decennie")
    phrase = ""
    try:
        a0, a1 = tous.loc[1890] if 1890 in tous.index else tous.iloc[0], tous.loc[1940] if 1940 in tous.index else tous.iloc[-1]
        phrase = (f"Pour les noms localisés, {pc(a0.part_nes)} des porteurs nés dans les années {int(a0.name)} sont nés dans le berceau "
                  f"du nom, contre {pc(a1.part_nes)} pour ceux nés dans les années {int(a1.name)} ; la distance médiane entre le berceau et "
                  f"le lieu de décès passe de {a0.km_deces:.0f} à {a1.km_deces:.0f} km. ")
    except Exception:
        pass
    html += ["<h2>2. Le grand brassage</h2>",
             f"<p>{phrase}Une ligne par région du berceau (cliquer la légende pour isoler). Pour ne pas favoriser le berceau, il est "
             "déterminé sur une moitié des porteurs (tirée au hasard une fois pour toutes) et mesuré sur l'autre moitié. "
             "Les générations nées après 1945 ne sont représentées que par leurs morts précoces : leur lieu de naissance reste "
             "comparable (la maternité), leur lieu de décès beaucoup moins.</p>",
             fh(fig_n), fh(fig_m), fh(fig_k),
             "<h2>3. Qui reste, qui part</h2>",
             f"<p>Chaque point est un nom localisé (au moins 40 porteurs dans chaque génération). Sur la diagonale, le nom est aussi "
             f"ancré au berceau qu'avant 1915 ; en dessous, il s'est dispersé. La taille du point suit le nombre de porteurs.</p>",
             fh(fig_s),
             "<div class='cols'><div><b>Les plus casaniers</b> (part née au berceau, " + labels[ngx] + ")" + tableau(casaniers, cols, tit) +
             "</div><div><b>Les plus dispersés</b> (plus forte baisse)" + tableau(partis, cols, tit) + "</div></div>",
             "<h2>4. Les noms les plus régionaux</h2>",
             f"<p>Dans chaque région, les cinq noms dont les porteurs nés avant {gens[0][1] + 1} sont le plus concentrés dans un même "
             "département (au moins 100 porteurs anciens).</p>",
             f"<div class='cols'>{tab_reg}</div>",
             "<p style='font-size:12px;color:#666'>Source : INSEE, fichier des personnes décédées 1970-2025 ; COG 2026 ; contours etalab. "
             "Noms comparés après passage en majuscules sans accents ; les variantes d'orthographe (LE GALL / LEGALL) restent des noms "
             "distincts. Lieu de décès = commune de l'acte (souvent l'hôpital). Données : M3_noms.csv, M3_brassage.csv.</p></body></html>"]
    dest = os.path.join(out, "M3_patronymes.html")
    with open(dest, "w", encoding="utf-8") as fh_:
        fh_.write("\n".join(html))
    print(f"-> {dest} ({os.path.getsize(dest) // 1024:,} Ko)")


if __name__ == "__main__":
    main()
