#!/usr/bin/env python3
"""V2. Les grandes routes, animées : des points voyagent du département de naissance au
département de décès, décennie de décès par décennie (1970 -> 2020).

Chaque paire de départements distants de plus de `distance_min_km` garde son solde
(nés en A morts en B, moins l'inverse), ramené à un nombre de décès par an. Le débit de points
est proportionnel à ce solde ; quand le solde change de signe d'une décennie à l'autre, les points
repartent dans l'autre sens. Couleurs : bleu = vers l'Île-de-France, orange = depuis l'Île-de-France,
vert = de province à province. Pour rester lisible : échelle des régions par défaut (départements au choix),
filtre Île-de-France ↔ province / province ↔ province, seuls les N plus gros soldes du moment sont tracés
(ruban + flèche + points). Clic sur un cercle : seulement ses flux. Page autonome, s'ouvre sans connexion.

  py -3.12 src/V2_flux_anime.py          (après V1_matrice_flux, qui fabrique od_dep.parquet)
Sortie : sorties/V2_flux_anime/V2_flux_anime.html + V2_flux_decennies.csv
"""
import json
import os

import pandas as pd

from commun import config, chemin, connexion, sql_path, exiger, Chrono
from V1_matrice_flux import IDF, DEPS, NOMS_DEP, REGIONS, centres_dep, dist_km


def contours(path, tol=0.01):
    """Contours des bassins de vie, très simplifiés : fond de carte dessiné dans un canvas."""
    if not os.path.exists(path):
        return []
    from shapely.geometry import shape
    anneaux = []
    for f in json.load(open(path, encoding="utf-8"))["features"]:
        try:
            g = shape(f["geometry"]).simplify(tol, preserve_topology=False)
        except Exception:
            continue
        for p in getattr(g, "geoms", [g]):
            if p.geom_type == "Polygon" and not p.is_empty and p.area > tol * tol:
                anneaux.append([[round(x, 3), round(y, 3)] for x, y in p.exterior.coords])
    return anneaux


def niveau(od, centres, dmin, kmax, decs, nb_ans, nomf, code_idf):
    """Soldes signés par paire (a < b) et par décennie, en décès / an ; nœuds avec leur gain net."""
    noeuds = sorted(set(od.o) | set(od.d), key=lambda c: (c != code_idf, str(c)))
    noeuds = [c for c in noeuds if c in centres.index]
    ix = {c: i for i, c in enumerate(noeuds)}
    paires = {}
    for o, d, dec, n in od[["o", "d", "decen", "n"]].itertuples(index=False):
        if o in ix and d in ix:
            a, b = (o, d) if o < d else (d, o)
            paires.setdefault((a, b), {}).setdefault(dec, [0, 0])[0 if o == a else 1] += n
    lignes = []
    for (a, b), parde in paires.items():
        km = dist_km(centres.loc[a], centres.loc[b])
        if km < dmin:
            continue
        for dec in decs:
            ab, ba = parde.get(dec, [0, 0])
            lignes.append((a, b, dec, ab, ba, (ab - ba) / nb_ans[dec], km))
    t = pd.DataFrame(lignes, columns=["a", "b", "decennie", "a_vers_b", "b_vers_a", "solde_par_an", "km"])
    gains = {c: [0.0] * len(decs) for c in noeuds}
    for r in t.itertuples():
        k = decs.index(r.decennie)
        gains[r.b][k] += r.solde_par_an
        gains[r.a][k] -= r.solde_par_an
    garde = set(t.assign(x=t.solde_par_an.abs()).groupby(["a", "b"]).x.max().sort_values(ascending=False).head(kmax).index)
    out = {"noeuds": [{"c": str(c), "n": nomf(c), "idf": c == code_idf, "lon": round(float(centres.loc[c].lon), 3),
                       "lat": round(float(centres.loc[c].lat), 3), "g": [round(x, 1) for x in gains[c]]} for c in noeuds],
           "paires": []}
    for (a, b), g in t.groupby(["a", "b"]):
        if (a, b) not in garde:
            continue
        g = g.set_index("decennie").reindex(decs)
        out["paires"].append({"a": ix[a], "b": ix[b], "v": [round(float(x), 2) for x in g.solde_par_an.fillna(0)]})
    return out, lignes


def main():
    cfg = config()
    v1, v2 = cfg.get("v1", {}), cfg.get("v2", {})
    dmin = v2.get("distance_min_km", v1.get("distance_min_km", 150))
    kmax = v2.get("flux_max", 150)
    base = cfg["chemins"]["base"]
    src = os.path.join(base, "deces_n.parquet")
    od_p = os.path.join(base, "od_dep.parquet")
    exiger(od_p, "src/V1_matrice_flux.py")
    out = chemin(cfg, "sorties", "V2_flux_anime")
    con = connexion(cfg)
    ch = Chrono("V2 : flux animés")
    con.execute(f"CREATE OR REPLACE VIEW od_dep AS SELECT * FROM read_parquet('{sql_path(od_p)}')")
    centres = centres_dep(con, base)

    # années réellement couvertes par décennie (1972-1979, ..., 2020-2025) : pour passer en décès / an
    ans = con.execute(f"""SELECT annee_deces // 10 * 10 AS decennie, count(DISTINCT annee_deces), avg(DISTINCT annee_deces)
        FROM read_parquet('{sql_path(src)}') WHERE annee_deces >= {v1.get('deces_de', 1972)} GROUP BY 1 ORDER BY 1""").fetchall()
    decs = [int(d) for d, _, _ in ans]
    nb_ans = {int(d): int(n) for d, n, _ in ans}
    milieux = [float(m) for _, _, m in ans]

    noeud = "CASE WHEN {c} IN " + str(IDF) + " THEN 'IDF' ELSE {c} END"
    od = con.execute(f"""SELECT {noeud.format(c='dep_naiss')} o, {noeud.format(c='dep_deces')} d, decennie_deces AS decen, sum(n)::BIGINT n
        FROM od_dep WHERE dep_naiss IN {tuple(DEPS)} AND dep_deces IN {tuple(DEPS)} GROUP BY ALL""").df()
    od = od[(od.o != od.d) & od.decen.isin(decs)]
    nom_dep = lambda c: "Île-de-France" if c == "IDF" else NOMS_DEP.get(c, c)

    # échelle des régions : nœud = région (l'Île-de-France en est une), centre = moyenne des départements
    reg_de = {("IDF" if d in IDF else d): r for r, ds in REGIONS for d in ds}
    od_r = od.assign(o=od.o.map(reg_de), d=od.d.map(reg_de))
    od_r = od_r[od_r.o != od_r.d].groupby(["o", "d", "decen"], as_index=False).n.sum()
    c_reg = pd.DataFrame({r: centres.loc[[x for x in set(("IDF" if d in IDF else d) for d in ds) if x in centres.index]][["lat", "lon"]].mean()
                          for r, ds in REGIONS}).T
    c_dep = centres.loc[[c for c in set(od.o) | set(od.d) if c in centres.index]]

    lignes = []
    niveaux = {}
    for niv, o_, cen, dm, nomf, km_ in (("reg", od_r, c_reg, 0, lambda c: c, v2.get("flux_max_regions", 78)),
                                        ("dep", od, c_dep, dmin, nom_dep, kmax)):
        niveaux[niv], l_ = niveau(o_, cen, dm, km_, decs, nb_ans, nomf, "Île-de-France" if niv == "reg" else "IDF")
        lignes += [(niv,) + x for x in l_]
    t = pd.DataFrame(lignes, columns=["echelle", "a", "b", "decennie", "a_vers_b", "b_vers_a", "solde_par_an", "km"])
    t.round(2).to_csv(os.path.join(out, "V2_flux_decennies.csv"), index=False)
    data = {"niveaux": niveaux, "decs": decs, "milieux": milieux, "nb_ans": [nb_ans[d] for d in decs],
            "fond": contours(os.path.join(base, "bv_contours.geojson")),
            "dmin": dmin, "sec": v2.get("secondes_par_decennie", 6)}
    for niv in ("reg", "dep"):
        print(f"{niv} : {len(niveaux[niv]['paires'])} paires, {len(niveaux[niv]['noeuds'])} nœuds")
    s = t[t.echelle == "dep"]
    for dec in decs:
        x = s[s.decennie == dec]
        vers = x[x.b == "IDF"].solde_par_an.sum() - x[x.a == "IDF"].solde_par_an.sum()
        print(f"  {dec}s : solde net vers l'Île-de-France (départements à plus de {dmin} km) {vers:+,.0f} décès / an")
    dest = os.path.join(out, "V2_flux_anime.html")
    with open(dest, "w", encoding="utf-8") as f:
        f.write(PAGE.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False, separators=(",", ":"))))
    print(f"-> {dest} ({os.path.getsize(dest) // 1024:,} Ko)")
    ch.fin()


PAGE = r"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>V2 : Les grandes routes, animées</title>
<style>
:root{--txt:#191919;--txt2:#666;--fond:#fbfaf8;--terre:#efece7;--trait:#ffffff;--bleu:#257de0;--orange:#f47230;--vert:#2a9d8f}
@media (prefers-color-scheme:dark){:root{--txt:#eee;--txt2:#aaa;--fond:#15171a;--terre:#23262b;--trait:#15171a}}
body{margin:0;font-family:system-ui,sans-serif;background:var(--fond);color:var(--txt)}
#entete{max-width:1200px;margin:0 auto;padding:18px 20px 0}
h1{font-size:22px;margin:0 0 4px}p{color:var(--txt2);margin:4px 0 8px;line-height:1.45;font-size:14px}
.barre{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:6px 0;font-size:14px}
button,select{font:inherit;font-size:14px;padding:5px 10px;border:1px solid #bbb;border-radius:6px;background:transparent;color:var(--txt);cursor:pointer}
select option{color:#191919}
input[type=range]{width:300px}
#annee{font-size:28px;font-weight:700;font-variant-numeric:tabular-nums;min-width:230px}
#scene{position:relative;max-width:1200px;margin:0 auto}
canvas{position:absolute;left:0;top:0}
#legende{position:absolute;right:16px;top:12px;font-size:13px;line-height:1.7;background:color-mix(in srgb,var(--fond) 85%,transparent);padding:8px 12px;border-radius:8px}
.pt{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px;vertical-align:-1px}
#bulle{position:absolute;pointer-events:none;background:var(--fond);border:1px solid #ccc;border-radius:6px;padding:8px 10px;font-size:12.5px;line-height:1.5;display:none;max-width:330px;box-shadow:0 2px 8px rgba(0,0,0,.12)}
#pied{max-width:1200px;margin:0 auto;padding:6px 20px 20px;font-size:12px;color:var(--txt2)}
</style></head><body>
<div id="entete">
<h1>Les grandes routes de la vie, de la naissance à la mort</h1>
<p>Les points vont de la région (ou du département) de naissance à celle du décès. Seul le <b>solde</b> voyage (aller moins retour), en décès par an,
et seuls les plus gros courants du moment sont montrés. Quand un solde s'inverse d'une décennie à l'autre, ses points changent de sens.
<b>Clic sur un cercle</b> pour ne garder que ses flux ; clic ailleurs pour tout revoir.</p>
<div class="barre">Échelle <select id="niveau"><option value="reg">régions</option><option value="dep">départements (plus de <span id="dmin"></span> km)</option></select>
 Montrer <select id="filtre"><option value="tous">tous les flux</option><option value="idf">Île-de-France ↔ province</option><option value="prov">province ↔ province</option></select>
 <span id="nflux"></span> <input id="kflux" type="range" min="3" max="60" step="1" value="15" style="width:140px"></div>
<div class="barre"><button id="lecture">⏸ Pause</button><input id="curseur" type="range" step="0.01"><span id="annee"></span><span id="idf" style="font-size:15px;color:var(--txt2)"></span></div>
</div>
<div id="scene"><canvas id="c0"></canvas><canvas id="c1"></canvas><canvas id="c2"></canvas>
<div id="legende"><div><span class="pt" style="background:var(--bleu)"></span>vers l'Île-de-France</div>
<div><span class="pt" style="background:var(--orange)"></span>depuis l'Île-de-France</div>
<div><span class="pt" style="background:var(--vert)"></span>de province à province</div>
<div style="margin-top:6px;color:var(--txt2)">Ruban : épaisseur = solde, flèche = sens<br>Cercle : gain (plein) ou perte (anneau)</div></div>
<div id="bulle"></div></div>
<div id="pied">Source : INSEE, fichier des personnes décédées 1972-2025 ; COG 2026. Île-de-France regroupée. Lieu de décès = commune de l'acte (souvent l'hôpital).
Décennies de décès ; la première commence en 1972, la dernière s'arrête en 2025. Valeurs interpolées entre les milieux de décennie. Données : V2_flux_decennies.csv.</div>
<script>
const D=/*DATA*/null;const M=D.milieux;
document.getElementById('dmin').textContent=D.dmin;
const css=getComputedStyle(document.documentElement),col=k=>css.getPropertyValue(k).trim();
const C={bleu:col('--bleu'),orange:col('--orange'),vert:col('--vert'),terre:col('--terre'),trait:col('--trait'),txt:col('--txt'),txt2:col('--txt2'),fond:col('--fond')};
const RGB={};for(const k of ['bleu','orange','vert']){const h=C[k];RGB[k]=[1,3,5].map(i=>parseInt(h.slice(i,i+2),16)).join(',')}
const scene=document.getElementById('scene'),cv=[0,1,2].map(i=>document.getElementById('c'+i)),cx=cv.map(c=>c.getContext('2d'));
const LON0=-5.3,LON1=9.9,LAT0=41.25,LAT1=51.2,K=Math.cos(46.5*Math.PI/180);
let W,H,s,ox,oy,dpr,N,P,iIDF,DEBIT,vmax,gmax;
const proj=(lon,lat)=>[ox+(lon-LON0)*K*s,oy+(LAT1-lat)*s];
function taille(){dpr=window.devicePixelRatio||1;W=Math.min(1200,innerWidth);H=Math.max(520,Math.round(Math.min(innerHeight-170,W*0.8)));
 scene.style.height=H+'px';for(const c of cv){c.width=W*dpr;c.height=H*dpr;c.style.width=W+'px';c.style.height=H+'px'}
 cx.forEach(c=>c.setTransform(dpr,0,0,dpr,0,0));
 s=Math.min((W-20)/((LON1-LON0)*K),(H-20)/(LAT1-LAT0));ox=(W-(LON1-LON0)*K*s)/2;oy=(H-(LAT1-LAT0)*s)/2;
 for(const nv of Object.values(D.niveaux))for(const n of nv.noeuds)[n.x,n.y]=proj(n.lon,n.lat);fond()}
function fond(){const c=cx[0];c.clearRect(0,0,W,H);c.fillStyle=C.terre;c.strokeStyle=C.trait;c.lineWidth=0.6;
 for(const r of D.fond){c.beginPath();r.forEach((p,i)=>{const[x,y]=proj(p[0],p[1]);i?c.lineTo(x,y):c.moveTo(x,y)});c.closePath();c.fill();c.stroke()}}
function ctrl(a,b){const dx=b.x-a.x,dy=b.y-a.y;return[(a.x+b.x)/2-0.2*dy,(a.y+b.y)/2+0.2*dx]}
function bez(a,b,q,t){const u=1-t;return[u*u*a.x+2*u*t*q[0]+t*t*b.x,u*u*a.y+2*u*t*q[1]+t*t*b.y]}
function interp(arr,t){if(t<=M[0])return arr[0];for(let i=1;i<M.length;i++)if(t<=M[i]){const f=(t-M[i-1])/(M[i]-M[i-1]);return arr[i-1]*(1-f)+arr[i]*f}return arr[arr.length-1]}
const classe=(o,d)=>d===iIDF?'bleu':o===iIDF?'orange':'vert';
let T=M[0],joue=true,sel=-1,parts=[],dernier=performance.now(),actifs=[];
const el=id=>document.getElementById(id);
function choisirNiveau(){const nv=D.niveaux[el('niveau').value];N=nv.noeuds;P=nv.paires;iIDF=N.findIndex(n=>n.idf);sel=-1;parts=[];
 let mt=0;vmax=0;for(let k=0;k<M.length;k++){let t=0;for(const p of P){t+=Math.abs(p.v[k]);vmax=Math.max(vmax,Math.abs(p.v[k]))}mt=Math.max(mt,t)}
 DEBIT=260/mt;gmax=0;for(const n of N)for(const g of n.g)gmax=Math.max(gmax,Math.abs(g));for(const p of P)p.acc=Math.random();
 el('kflux').max=Math.min(P.length,el('niveau').value==='reg'?78:150);el('kflux').value=Math.min(+el('kflux').value,+el('kflux').max);majK();
 cx[1].clearRect(0,0,W,H)}
function majK(){el('nflux').textContent=el('kflux').value+' plus gros flux'}
el('niveau').onchange=choisirNiveau;el('filtre').onchange=()=>{parts=[];cx[1].clearRect(0,0,W,H)};el('kflux').oninput=majK;
const curseur=el('curseur');curseur.min=M[0];curseur.max=M[M.length-1];
const lecture=el('lecture');
lecture.onclick=()=>{joue=!joue;lecture.textContent=joue?'⏸ Pause':'▶ Lecture';if(joue&&T>=M[M.length-1]-0.01)T=M[0]};
curseur.oninput=()=>{T=+curseur.value};
function etiquette(t){let k=0;for(let i=0;i<M.length;i++)if(Math.abs(t-M[i])<Math.abs(t-M[k]))k=i;const d=D.decs[k];return 'décès '+Math.max(d,1972)+'-'+Math.min(d+9,2025)}
function garder(p){const f=el('filtre').value,idf=p.a===iIDF||p.b===iIDF;
 if(f==='idf'&&!idf)return false;if(f==='prov'&&idf)return false;if(sel>=0&&p.a!==sel&&p.b!==sel)return false;return true}
const fmt=v=>Math.round(v).toLocaleString('fr-FR');
function pas(now){let dt=Math.min(0.05,(now-dernier)/1000);dernier=now;
 if(joue){T+=dt*10/D.sec;if(T>=M[M.length-1]){T=M[M.length-1];joue=false;lecture.textContent='▶ Lecture'}curseur.value=T}
 el('annee').textContent=etiquette(T);
 // les K plus gros soldes du moment, après filtre
 actifs=P.filter(garder).map(p=>({p,v:interp(p.v,T)})).sort((a,b)=>Math.abs(b.v)-Math.abs(a.v)).slice(0,+el('kflux').value).filter(a=>Math.abs(a.v)>0.5);
 const kmul=Math.max(1,30/actifs.length);
 for(const a of actifs){const p=a.p,v=a.v;p.acc+=Math.abs(v)*DEBIT*dt*Math.min(kmul,3);
  while(p.acc>=1){p.acc-=1;const io=v>0?p.a:p.b,id=v>0?p.b:p.a,o=N[io],d=N[id],L=Math.hypot(d.x-o.x,d.y-o.y);
   parts.push({o,d,q:ctrl(o,d),t:0,dur:Math.max(1.6,L/130),c:C[classe(io,id)]})}}
 const c=cx[1];c.globalCompositeOperation='destination-out';c.fillStyle='rgba(0,0,0,0.13)';c.fillRect(0,0,W,H);c.globalCompositeOperation='source-over';
 const reste=[];for(const q of parts){q.t+=dt/q.dur;if(q.t>=1)continue;const[x,y]=bez(q.o,q.d,q.q,q.t);c.fillStyle=q.c;c.beginPath();c.arc(x,y,2.2,0,6.283);c.fill();reste.push(q)}parts=reste;
 dessus();requestAnimationFrame(pas)}
function dessus(){const c=cx[2];c.clearRect(0,0,W,H);
 // rubans et flèches
 for(const a of actifs){const io=a.v>0?a.p.a:a.p.b,id=a.v>0?a.p.b:a.p.a,o=N[io],d=N[id],q=ctrl(o,d),k=classe(io,id);
  const w=1+12*Math.sqrt(Math.abs(a.v)/vmax);c.strokeStyle='rgba('+RGB[k]+',0.22)';c.lineWidth=w;c.lineCap='round';
  c.beginPath();c.moveTo(o.x,o.y);c.quadraticCurveTo(q[0],q[1],d.x,d.y);c.stroke();
  const[x1,y1]=bez(o,d,q,0.86),[x2,y2]=bez(o,d,q,0.93),ang=Math.atan2(y2-y1,x2-x1),L=6+w*0.9;
  c.fillStyle='rgba('+RGB[k]+',0.75)';c.beginPath();c.moveTo(x2+Math.cos(ang)*L*0.6,y2+Math.sin(ang)*L*0.6);
  c.lineTo(x2+Math.cos(ang+2.5)*L,y2+Math.sin(ang+2.5)*L);c.lineTo(x2+Math.cos(ang-2.5)*L,y2+Math.sin(ang-2.5)*L);c.closePath();c.fill()}
 const vus=new Set();for(const a of actifs){vus.add(a.p.a);vus.add(a.p.b)}
 const gs=N.map(n=>interp(n.g,T)),ord=[...gs.keys()].sort((i,j)=>Math.abs(gs[j])-Math.abs(gs[i]));
 const reg=el('niveau').value==='reg',top=new Set(reg?ord:ord.slice(0,10));if(sel>=0)top.add(sel);
 for(let i=0;i<N.length;i++){const n=N[i],g=gs[i],r=2.5+(reg?22:16)*Math.sqrt(Math.abs(g)/gmax);n.r=r;
  c.globalAlpha=vus.has(i)||sel===i?1:0.3;c.beginPath();c.arc(n.x,n.y,r,0,6.283);
  if(g>=0){c.fillStyle=C.orange;c.globalAlpha*=0.85;c.fill();c.strokeStyle='#fff';c.lineWidth=1;c.stroke()}
  else{c.strokeStyle=C.bleu;c.lineWidth=2;c.stroke()}}
 const boites=[];c.globalAlpha=1;c.lineWidth=3;c.strokeStyle=C.fond;c.fillStyle=C.txt;
 for(const i of [sel,...ord].filter(i=>i>=0&&top.has(i))){const n=N[i];c.font=(i===sel?'600 ':'')+'12px system-ui';
  const w=c.measureText(n.n).width,x=n.x+n.r+4,y=n.y+4,b=[x,y-11,x+w,y+3];
  if(boites.some(o=>b[0]<o[2]&&b[2]>o[0]&&b[1]<o[3]&&b[3]>o[1]))continue;boites.push(b);c.strokeText(n.n,x,y);c.fillText(n.n,x,y)}
 if(iIDF>=0){const g=gs[iIDF];el('idf').innerHTML='Île-de-France : <b>'+(g>=0?'+':'−')+fmt(Math.abs(g))+'</b> décès / an'+(g>=0?' (reçoit)':' (perd)')}}
function proche(e){const b=scene.getBoundingClientRect(),x=e.clientX-b.left,y=e.clientY-b.top;let k=-1,dm=20;
 N.forEach((n,i)=>{const d=Math.hypot(n.x-x,n.y-y)-n.r;if(d<dm){dm=d;k=i}});return[k,x,y]}
const bulle=el('bulle');
scene.onmousemove=e=>{const[k,x,y]=proche(e);if(k<0){bulle.style.display='none';scene.style.cursor='';return}scene.style.cursor='pointer';
 const n=N[k],g=interp(n.g,T),fl=P.filter(p=>p.a===k||p.b===k).map(p=>{const v=interp(p.v,T);return{o:N[p.a===k?p.b:p.a].n,v:Math.abs(v),entre:(p.b===k)===(v>0)}});
 const ent=fl.filter(f=>f.entre).sort((a,b)=>b.v-a.v).slice(0,4),sor=fl.filter(f=>!f.entre).sort((a,b)=>b.v-a.v).slice(0,4);
 bulle.innerHTML='<b>'+n.n+'</b> : '+etiquette(T)+'<br>solde '+(g>=0?'+':'−')+fmt(Math.abs(g))+' décès / an'+
 (ent.length?'<br><span style="color:'+C.txt2+'">reçoit surtout :</span> '+ent.map(f=>f.o+' (+'+fmt(f.v)+')').join(', '):'')+
 (sor.length?'<br><span style="color:'+C.txt2+'">perd surtout vers :</span> '+sor.map(f=>f.o+' (−'+fmt(f.v)+')').join(', '):'');
 bulle.style.display='block';bulle.style.left=Math.min(x+14,W-340)+'px';bulle.style.top=(y+14)+'px'};
scene.onmouseleave=()=>bulle.style.display='none';
scene.onclick=e=>{const[k]=proche(e);sel=(k===sel)?-1:k;parts=parts.filter(q=>sel<0||q.o===N[sel]||q.d===N[sel])};
addEventListener('resize',()=>{taille();parts=[]});
taille();choisirNiveau();requestAnimationFrame(pas);
</script></body></html>"""


if __name__ == "__main__":
    main()
