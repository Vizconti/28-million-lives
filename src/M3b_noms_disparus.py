#!/usr/bin/env python3
"""M3b. La liste rouge des noms de famille : noms éteints, noms en voie d'extinction, et leur dernier porteur.

Le fichier des décès ne voit que les morts : un nom absent des décès récents peut très bien être porté
par des vivants. Il faut donc un dénominateur : le fichier des noms de l'INSEE (naissances en France par nom
et par décennie, 1891-2000, noms donnés au moins 30 fois ; data/ref/noms2008nat_txt.zip, téléchargé par 00).
Classement inspiré de la liste rouge des espèces (UICN), selon la dernière décennie de naissance :

  EX Éteint               aucune naissance après 1920 (le plus jeune porteur aurait 105 ans), ou « petit nom » :
                          absent du fichier des noms (moins de 30 naissances 1891-2000), au moins `porteurs_min`
                          porteurs décédés depuis 1970, tous nés avant 1921 (s'il y avait eu des porteurs plus jeunes,
                          la plupart seraient morts aujourd'hui). Seul critère quand le fichier des noms manque.
  CR En danger critique   dernières naissances entre 1921 et 1970 : plus aucune naissance depuis 30 ans au moins en 2000
  EN En danger            dernières naissances en 1971-1980
  VU Vulnérable           dernières naissances en 1981-1990 (aucune en 1991-2000)
  NT En déclin            encore des naissances en 1991-2000, mais moins de `declin` (10 %) de la meilleure décennie

Le fichier des noms s'arrête en 2000 : un nom « vulnérable » a pu renaître depuis. Les porteurs vivants sont estimés
« au plus » : naissances 1891-2000 moins décès retrouvés depuis 1970 (les morts d'avant 1970 et de l'étranger manquent).
Dernier porteur = dernier décès du nom dans le fichier (1970-2025) : prénom, année et lieu de naissance, mois, année
et lieu du décès, âge.

Limites : un nom peut survivre sous une autre orthographe (erreurs de saisie, francisation) ou à l'étranger ;
le nom est le nom de naissance (le nom d'usage des femmes mariées n'est pas en cause).

  py -3.12 src/M3b_noms_disparus.py
Sorties : sorties/M3b_noms_disparus/M3b_noms_disparus.html, M3b_noms_disparus.csv
"""
import importlib
import json
import os
import re
import sys
import zipfile

import numpy as np
import pandas as pd

from commun import config, chemin, connexion, sql_path, exiger, Chrono

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
V1 = importlib.import_module("V1_matrice_flux")
NOMS_DEP = dict(V1.NOMS_DEP, **V1.NOMS_DOM)
TXT, TXT2 = V1.TXT, V1.TXT2
# clé de comparaison : lettres seules. L'HOMME, L HOMME et LHOMME (ou LE GALL et LEGALL) sont le même nom : le fichier des noms
# écrit l'apostrophe en espace jusqu'aux années 1980 puis autrement, ce qui fabriquait de faux noms « vulnérables ».
NORM = "regexp_replace(strip_accents(upper(coalesce({x}, ''))), '[^A-Z]', '', 'g')"
ZIP_NOMS = "noms2008nat_txt.zip"
URL_NOMS = "https://www.insee.fr/fr/statistiques/fichier/3536630/noms2008nat_txt.zip"
PAGE_NOMS = "https://www.insee.fr/fr/statistiques/3536630"
MOIS = ["", "janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
# catégories de la liste rouge : code, libellé, couleur (UICN, jaune assombri pour rester lisible), définition
CATS = [
    ("EX", "Éteint", "#1a1a1a", "plus aucune naissance après 1920, ou petit nom dont tous les porteurs sont nés avant 1921"),
    ("CR", "En danger critique", "#d81e05", "dernière naissance entre 1921 et 1970"),
    ("EN", "En danger", "#fc7f3f", "dernière naissance en 1971-1980"),
    ("VU", "Vulnérable", "#d9b500", "dernière naissance en 1981-1990, aucune en 1991-2000"),
    ("NT", "En déclin", "#9fbf1f", "encore né en 1991-2000, mais dix fois moins qu'à sa meilleure décennie"),
]


def pc_(a, b):
    return f"{100 * a / b:.1f} %".replace(".", ",") if b else "–"


def nb(v):
    return f"{int(round(v)):,}".replace(",", " ")


def params(cfg):
    m = dict(cfg.get("m3b", {}))
    m.setdefault("porteurs_min", 5)
    m.setdefault("declin", 0.1)
    m.setdefault("table_max", 1000)
    m.setdefault("fiches", 12)
    return m


def categorie(derniere, b2000, maxi, declin):
    if derniere and derniere + 9 <= 1920:
        return "EX"
    if derniere and derniere + 9 <= 1970:
        return "CR"
    if derniere and derniere + 9 <= 1980:
        return "EN"
    if derniere and derniere + 9 <= 1990:
        return "VU"
    if b2000 > 0 and b2000 <= declin * maxi:
        return "NT"
    return None


def fichier_noms(cfg):
    """DataFrame (nom, b1891, b1901, ...) des naissances par décennie, ou None."""
    ref = chemin(cfg, "ref")
    z = os.path.join(ref, ZIP_NOMS)
    if not os.path.exists(z):
        try:
            importlib.import_module("00_telechargement").get(URL_NOMS, z, optionnel=True)
        except Exception as e:
            print(f"  téléchargement impossible ({e})")
    if not os.path.exists(z):
        print(f"Fichier des noms absent : repli sur les décès seuls. Télécharge « Fichier national, txt » sur\n  {PAGE_NOMS}\n"
              f"  ({URL_NOMS})\net pose-le ici : {z}")
        return None
    with zipfile.ZipFile(z) as zf:
        n = [x for x in zf.namelist() if x.lower().endswith((".txt", ".csv"))]
        brut = zf.read(n[0])
    for enc in ("utf-8", "latin-1"):
        try:
            txt = brut.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    tete = txt.split("\n", 1)[0]
    sep = max(["\t", ";", ","], key=tete.count)
    import io
    df = pd.read_csv(io.StringIO(txt), sep=sep, dtype=str, keep_default_na=False)
    ans = {}
    for c in df.columns:
        mt = re.search(r"(1[89]\d\d|20\d\d)\D+(1[89]\d\d|20\d\d)", c)
        if mt:
            ans[c] = int(mt.group(1))
    cnom = [c for c in df.columns if c not in ans][0]
    if not ans:
        sys.exit(f"Colonnes de décennies introuvables dans {n[0]} : {list(df.columns)}")
    out = pd.DataFrame({"nom_insee": df[cnom].str.strip()})
    for c, a in sorted(ans.items(), key=lambda x: x[1]):
        out[f"b{a}"] = pd.to_numeric(df[c].str.replace(" ", ""), errors="coerce").fillna(0).astype(int)
    out = out[~out.nom_insee.str.upper().str.startswith("AUTRES")]
    # variantes d'écriture regroupées (apostrophe, espace, tiret) ; on affiche la plus fréquente
    import unicodedata
    out["cle"] = [re.sub(r"[^A-Z]", "", unicodedata.normalize("NFD", str(n)).upper()) for n in out.nom_insee]
    bc = [c for c in out.columns if c.startswith("b")]
    out["tot"] = out[bc].sum(axis=1)
    out = out.sort_values("tot", ascending=False)
    n0 = len(out)
    g = out.groupby("cle", sort=False)
    fus = g[bc].sum()
    fus["nom_insee"] = g.nom_insee.first()
    fus["variantes"] = g.nom_insee.agg(lambda v: " / ".join(list(v)[:4]) if len(v) > 1 else "")
    out = fus.reset_index(drop=True)[["nom_insee", "variantes"] + bc]
    print(f"  {n0 - len(out):,} variantes d'écriture regroupées (apostrophe, espace, tiret : L'HOMME = L HOMME = LHOMME)")
    print(f"Fichier des noms : {len(out):,} noms, décennies {min(ans.values())}-{max(ans.values()) + 9} "
          f"({sum(out[[c for c in out.columns if c.startswith('b')]].sum()):,} naissances) : colonne nom « {cnom} »")
    return out


def main():
    cfg = config()
    m = params(cfg)
    base = cfg["chemins"]["base"]
    src = os.path.join(base, "deces_n.parquet")
    pas = os.path.join(base, "passage_cog.csv")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", "M3b_noms_disparus")
    con = connexion(cfg)
    fn = fichier_noms(cfg)

    ch = Chrono("Porteurs dans le fichier des décès")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE lib AS SELECT DISTINCT code_2026 AS code, first(libelle) AS libelle
        FROM read_csv('{sql_path(pas)}', all_varchar=true) GROUP BY 1""")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE p AS
        SELECT {NORM.format(x='d.nom')} AS nom, d.nom AS nom_brut, d.prenom1, d.sexe, d.annee_naiss, d.annee_deces, d.mois_deces,
               d.date_deces, d.age_deces, d.id, d.dep_naiss, d.dep_deces,
               coalesce(ln.libelle, nullif(trim(d.lib_naiss_hist), ''), nullif(trim(d.pays_naiss), '')) AS lieu_naiss,
               coalesce(ld.libelle, d.com_deces) AS lieu_deces
        FROM read_parquet('{sql_path(src)}') d
        LEFT JOIN lib ln ON ln.code = d.com_naiss LEFT JOIN lib ld ON ld.code = d.com_deces
        WHERE length({NORM.format(x='d.nom')}) > 1""")
    ch.fin()

    petits = f"""SELECT nom, mode(nom_brut) AS nom_insee, NULL::INTEGER AS naiss, (max(annee_naiss) // 10 * 10)::INTEGER AS derniere_decennie,
                   'EX' AS cat, true AS petit
            FROM p WHERE nom NOT IN (SELECT nom FROM noms_insee) GROUP BY 1
            HAVING count(*) >= {m['porteurs_min']} AND max(annee_naiss) <= 1920"""
    if fn is not None:
        bcols = [c for c in fn.columns if c.startswith("b")]
        bdec = [int(c[1:]) for c in bcols]
        mat = fn[bcols].to_numpy()
        nz = mat > 0
        fn["naiss"] = mat.sum(axis=1)
        fn["derniere_decennie"] = np.where(nz.any(axis=1), np.array(bdec)[nz.shape[1] - 1 - np.argmax(nz[:, ::-1], axis=1)], 0)
        fn["cat"] = [categorie(d, b, mx, m["declin"]) for d, b, mx in zip(fn.derniere_decennie, mat[:, -1], mat.max(axis=1))]
        fn["dec_naiss"] = [[int(v) for v in r] for r in mat]
        dist = fn.groupby("derniere_decennie").size()
        print("Noms du fichier des noms selon la décennie de leur dernière naissance :")
        print("  " + "  ".join(f"{d}-{d + 9} : {n:,}" for d, n in dist.items() if d))
        cand = fn[fn.cat.notna()].copy()
        cand["nom"] = cand.nom_insee
        cand["petit"] = False
        con.register("_tous", pd.DataFrame({"nom": fn.nom_insee}))
        con.execute(f"CREATE OR REPLACE TEMP TABLE noms_insee AS SELECT DISTINCT {NORM.format(x='nom')} AS nom FROM _tous")
        con.register("_cand", cand[["nom", "nom_insee", "naiss", "derniere_decennie", "cat", "petit"]])
        con.execute(f"""CREATE OR REPLACE TEMP TABLE cand AS
            SELECT {NORM.format(x='nom')} AS nom, nom_insee, naiss::INTEGER AS naiss, derniere_decennie::INTEGER AS derniere_decennie,
                   cat, petit FROM _cand
            UNION ALL {petits}""")
        mode = "fichier des noms"
    else:
        bdec = []
        con.execute("CREATE OR REPLACE TEMP TABLE noms_insee AS SELECT ''::VARCHAR AS nom")
        con.execute(f"CREATE OR REPLACE TEMP TABLE cand AS {petits}")
        cand = None
        mode = "décès seuls"

    ch = Chrono("Derniers porteurs")
    res = con.execute(f"""
        WITH q AS (SELECT p.*, row_number() OVER (PARTITION BY p.nom ORDER BY p.date_deces DESC NULLS LAST, p.annee_deces DESC, p.id DESC) rg
                   FROM p JOIN cand c ON c.nom = p.nom),
        agg AS (SELECT q.nom, count(*) AS morts, min(annee_naiss) AS ne_min, max(annee_naiss) AS ne_max,
                       count(*) FILTER (WHERE annee_naiss >= 1891) AS morts_1891,
                       mode(dep_naiss) AS dep_berceau, max(annee_deces) AS dernier_deces
                FROM q GROUP BY 1),
        der AS (SELECT nom, list(struct_pack(prenom := prenom1, sexe := sexe, an_n := annee_naiss, lieu_n := lieu_naiss,
                                             dep_n := dep_naiss, an_d := annee_deces, mois_d := mois_deces,
                                             lieu_d := lieu_deces, dep_d := dep_deces, age := age_deces) ORDER BY rg) AS derniers
                FROM q WHERE rg <= 3 GROUP BY 1)
        SELECT c.*, coalesce(a.morts, 0) AS morts, a.ne_min, a.ne_max, coalesce(a.morts_1891, 0) AS morts_1891,
               a.dep_berceau, a.dernier_deces, d.derniers
        FROM cand c LEFT JOIN agg a ON a.nom = c.nom LEFT JOIN der d ON d.nom = c.nom""").df()
    ch.fin()
    if cand is not None:
        res = res.merge(cand[["nom_insee", "dec_naiss", "variantes"]], on="nom_insee", how="left")
    else:
        res["dec_naiss"] = None
    res["variantes"] = res.get("variantes", pd.Series(index=res.index, dtype=object)).fillna("")
    naiss = pd.to_numeric(res.naiss, errors="coerce")
    res["vivants_max"] = (naiss - res.morts_1891).clip(lower=0).where(res.cat != "EX", 0)
    # un éteint n'a d'intérêt que si on connaît son dernier porteur
    res = res[(res.cat != "EX") | (res.morts > 0)].copy()
    rang = {c[0]: i for i, c in enumerate(CATS)}
    res["rg"] = res.cat.map(rang)
    res["tri"] = naiss.reindex(res.index).fillna(res.morts)
    res = res.sort_values(["rg", "tri"], ascending=[True, False])
    tab = pd.DataFrame({"noms": res.groupby("cat").size(), "dont petits noms": res[res.petit.astype(bool)].groupby("cat").size(),
                        "naissances 1891-2000": res.groupby("cat").naiss.sum(), "vivants au plus": res.groupby("cat").vivants_max.sum()}
                       ).reindex([c[0] for c in CATS]).fillna(0).astype(int)
    print("Liste rouge des noms :")
    print(tab.to_string())
    res[["nom_insee", "cat", "petit", "naiss", "derniere_decennie", "morts", "morts_1891", "vivants_max", "ne_min", "ne_max",
         "dep_berceau", "dernier_deces"]].to_csv(os.path.join(out, "M3b_noms_disparus.csv"), index=False)
    for c in [x[0] for x in CATS]:
        print(f"{c} :", ", ".join(res[res.cat == c].nom_insee.head(8)))

    # --- page
    def lieu(l, d):
        if not isinstance(l, str) or not l:
            return "lieu inconnu"
        l = l.title() if l.isupper() else l
        return f"{l} ({d})" if isinstance(d, str) and d and d != "99" else l

    def perso(x):
        f = x["sexe"] == 2
        md = x.get("mois_d")
        mois = MOIS[int(md)] + " " if md is not None and not pd.isna(md) and 0 < int(md) <= 12 else ""
        age = x.get("age")
        age = None if age is None or pd.isna(age) else int(age)
        return (f"<b>{(x['prenom'] or '').title()}</b>, né{'e' if f else ''} en {x['an_n']} à {lieu(x['lieu_n'], x['dep_n'])}, "
                f"mort{'e' if f else ''} en {mois}{x['an_d']} à {lieu(x['lieu_d'], x['dep_d'])}" + (f", à {age} ans" if age is not None else ""))

    def brut(x):  # dernier porteur, champs bruts (le site les met en phrase dans chaque langue)
        def v(k):
            y = x.get(k)
            if y is None or (not isinstance(y, str) and pd.isna(y)):
                return None
            return y if isinstance(y, str) else int(y)
        lieu_n, lieu_d = v("lieu_n"), v("lieu_d")
        return {"p": (v("prenom") or "").title(), "s": v("sexe"), "an": v("an_n"),
                "ln": lieu_n.title() if isinstance(lieu_n, str) and lieu_n.isupper() else lieu_n, "dn": v("dep_n"),
                "ad": v("an_d"), "md": v("mois_d"),
                "ld": lieu_d.title() if isinstance(lieu_d, str) and lieu_d.isupper() else lieu_d, "dd": v("dep_d"), "age": v("age")}

    def entier(v):
        return None if v is None or (not hasattr(v, "__len__") and pd.isna(v)) else int(v)

    lignes = []
    for r in res.groupby("cat", sort=False).head(m["table_max"]).itertuples(index=False):
        ders = list(r.derniers) if hasattr(r.derniers, "__len__") else []
        dec = list(r.dec_naiss) if hasattr(r.dec_naiss, "__len__") and not isinstance(r.dec_naiss, str) else []
        lignes.append({"n": r.nom_insee, "c": r.cat, "p": bool(r.petit), "b": entier(r.naiss), "dd": int(r.derniere_decennie),
                       "m": int(r.morts), "v": entier(r.vivants_max),
                       "dep": r.dep_berceau if isinstance(r.dep_berceau, str) else "", "an": entier(r.dernier_deces),
                       "dec": [int(v) for v in dec], "der": [perso(x) for x in ders], "var": r.variantes,
                       "dr": [brut(x) for x in ders]})

    import plotly.graph_objects as go
    lay = dict(template="simple_white", separators=", ", font=dict(family="system-ui, sans-serif", size=13, color=TXT))
    # 1. la liste rouge : nombre de noms par catégorie
    cats = [c for c in CATS if tab.loc[c[0], "noms"] > 0]
    fig_l = go.Figure(go.Bar(
        y=[f"<b>{c[1]}</b> ({c[0]})" for c in cats], x=[tab.loc[c[0], "noms"] for c in cats], orientation="h",
        marker_color=[c[2] for c in cats], text=[nb(tab.loc[c[0], "noms"]) for c in cats], textposition="outside",
        customdata=[[c[3], nb(tab.loc[c[0], "vivants au plus"]), nb(tab.loc[c[0], "dont petits noms"])] for c in cats],
        hovertemplate="<b>%{y}</b> : %{x} noms<br>%{customdata[0]}<br>porteurs vivants : au plus %{customdata[1]}<extra></extra>"))
    fig_l.update_layout(height=80 + 52 * len(cats), title=dict(text="La liste rouge des noms de famille", x=0.01, font=dict(size=15)),
                        yaxis=dict(autorange="reversed"), xaxis=dict(title="noms"),
                        margin=dict(l=190, r=40, t=50, b=40), **lay)
    data = {"l": lignes, "decs": bdec, "fiches": m["fiches"], "noms": NOMS_DEP,
            "cats": [{"c": c[0], "l": c[1], "col": c[2], "d": c[3]} for c in cats]}
    with open(os.path.join(out, "M3b_site.json"), "w", encoding="utf-8") as fsite:  # repris par S_site.py
        json.dump({"l": lignes, "tab": {c: {k: int(v) for k, v in tab.loc[c].items()} for c in tab.index}},
                  fsite, ensure_ascii=False, separators=(",", ":"))
    css = ("body{font-family:system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#191919}"
           "p,li{color:#444;line-height:1.5}h2{margin-top:44px}table{border-collapse:collapse;font-size:13px;width:100%}"
           "th,td{padding:4px 8px;text-align:left;border-bottom:1px solid #eee}th{color:#666;font-weight:600}"
           "tr.l:hover{background:#f6f1ec;cursor:pointer}.m{color:#888;font-size:12px}"
           ".fiches{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:14px}"
           ".f{border:1px solid #e6e1dc;border-left-width:5px;border-radius:8px;padding:12px 14px;background:#fcfaf8}"
           ".f h3{margin:0 0 4px;font-size:18px;letter-spacing:.5px}.f .d{margin-top:6px;font-size:14px;line-height:1.45}"
           ".f .p{color:#777;font-size:12.5px;margin-top:4px}.badge{display:inline-block;color:#fff;font-size:11px;font-weight:700;"
           "padding:1px 6px;border-radius:3px;margin-right:6px}"
           ".sp{display:flex;gap:2px;align-items:flex-end;height:28px;margin:6px 0}.sp i{display:block;width:12px}"
           ".onglets button{margin:0 6px 6px 0;border:1px solid #ddd;background:#fafafa;border-radius:14px;padding:4px 12px;cursor:pointer}"
           ".onglets button.on{color:#fff}"
           "input,select,button{font:inherit;font-size:15px;padding:6px 9px}input{min-width:260px}#det{margin:12px 0}")
    js = r"""
const D=/*DATA*/null;
(function(){
 const nb=v=>v==null?'–':Math.round(v).toLocaleString('fr-FR'),C={};D.cats.forEach(c=>C[c.c]=c);
 const ages=dd=>(2025-dd-9)+' à '+(2025-dd)+' ans';
 function spark(r){if(!r.dec.length)return '';const mx=Math.max(...r.dec,1);
  return '<div class=sp>'+r.dec.map((v,i)=>'<i style="background:'+C[r.c].col+';height:'+(v?Math.max(2,28*v/mx):0)+'px" title="'+D.decs[i]+'-'+(D.decs[i]+9)+' : '+v+' naissances"></i>').join('')+'</div>'}
 function fiche(r){const c=C[r.c];
  let h='<div class=f style="border-left-color:'+c.col+'"><h3><span class=badge style="background:'+c.col+'">'+c.c+'</span>'+r.n+'</h3><div class=m>'+c.l+
   (r.p?' · petit nom':'')+(r.var?' · écrit '+r.var:'')+(r.dep?' · berceau '+(D.noms[r.dep]||r.dep)+' ('+r.dep+')':'')+'</div>';
  if(r.b!=null){h+=spark(r)+'<div class=m>'+nb(r.b)+' naissances en France de 1891 à 2000';
   if(r.c==='NT'){const mx=Math.max(...r.dec),i=r.dec.indexOf(mx);h+=' : '+nb(mx)+' en '+D.decs[i]+'-'+(D.decs[i]+9)+', plus que '+nb(r.dec[r.dec.length-1])+' en 1991-2000'}
   else h+=', la dernière en '+r.dd+'-'+(r.dd+9);
   h+=' ; '+nb(r.m)+' porteurs morts depuis 1970';
   if(r.c!=='EX'&&r.c!=='NT')h+=' ; <b>au plus '+nb(r.v)+' encore en vie</b>, les plus jeunes ont '+ages(r.dd);
   h+='</div>'}
  else h+='<div class=m>moins de 30 naissances en France de 1891 à 2000 ; '+nb(r.m)+' porteurs morts depuis 1970, tous nés avant '+(r.dd+10)+'</div>';
  if(r.der.length){h+='<div class=d>'+(r.c==='EX'?'Le dernier porteur connu':'Le dernier décès connu')+' : '+r.der[0]+'.</div>';
   if(r.der.length>1)h+='<div class=p>Avant : '+r.der.slice(1).join(' ; ')+'.</div>'}
  return h+'</div>'}
 const ong=document.getElementById('onglets'),fi=document.getElementById('fiches'),def=document.getElementById('def');
 function voir(c){[...ong.children].forEach(b=>{const on=b.dataset.c===c;b.className=on?'on':'';b.style.background=on?C[b.dataset.c].col:''});
  def.innerHTML='<b>'+C[c].l+'</b> : '+C[c].d+'. Les plus portés :';
  fi.innerHTML=D.l.filter(r=>r.c===c).slice(0,D.fiches).map(fiche).join('')}
 ong.innerHTML=D.cats.map(c=>'<button data-c="'+c.c+'">'+c.c+' · '+c.l+'</button>').join('');
 ong.onclick=e=>{if(e.target.dataset.c)voir(e.target.dataset.c)};
 voir(C.CR?'CR':D.cats[0].c);
 const tb=document.getElementById('tab'),inp=document.getElementById('filtre'),st=document.getElementById('statut'),det=document.getElementById('det');
 st.innerHTML='<option value="">toutes les catégories</option>'+D.cats.map(c=>'<option value="'+c.c+'">'+c.l+'</option>').join('');
 function rendre(){const q=inp.value.normalize('NFD').replace(/\p{M}/gu,'').toUpperCase().trim(),s=st.value;
  const F=D.l.filter(r=>(!q||r.n.includes(q))&&(!s||r.c===s)),L=F.slice(0,200);
  tb.innerHTML='<tr><th>Nom</th><th>Catégorie</th><th>Naissances 1891-2000</th><th>Dernière naissance</th><th>Morts depuis 1970</th><th>Vivants au plus</th><th>Berceau</th></tr>'+
   L.map(r=>'<tr class=l data-n="'+r.n+'"><td><b>'+r.n+'</b></td><td><span class=badge style="background:'+C[r.c].col+'">'+r.c+'</span>'+C[r.c].l+'</td><td>'+(r.b==null?'< 30':nb(r.b))+
    '</td><td>'+r.dd+'-'+(r.dd+9)+'</td><td>'+nb(r.m)+'</td><td>'+(r.c==='EX'?'0':nb(r.v))+'</td><td>'+(D.noms[r.dep]||r.dep)+'</td></tr>').join('');
  document.getElementById('compte').textContent=F.length.toLocaleString('fr-FR')+' noms'+(F.length>200?' (200 premiers affichés)':'')}
 inp.oninput=rendre;st.onchange=rendre;rendre();
 tb.onclick=e=>{const tr=e.target.closest('tr.l');if(!tr)return;det.innerHTML=fiche(D.l.find(x=>x.n===tr.dataset.n));det.scrollIntoView({behavior:'smooth',block:'nearest'})};
 document.getElementById('hasard').onclick=()=>{const s=st.value,E=D.l.filter(r=>!s||r.c===s);det.innerHTML=fiche(E[Math.floor(Math.random()*E.length)])};
})();"""
    n = lambda c: nb(tab.loc[c, "noms"])
    # points de comparaison : combien de noms en circulation
    n_deces = con.execute("SELECT count(DISTINCT nom) FROM p").fetchone()[0]
    n_deces30 = con.execute("SELECT count(*) FROM (SELECT nom FROM p WHERE annee_deces >= 2000 GROUP BY 1)").fetchone()[0]
    if fn is not None:
        n_fichier, n_vivants = len(fn), int((fn[bcols[-1]] > 0).sum())
        print(f"Points de comparaison : {n_fichier:,} noms dans le fichier des noms (au moins 30 naissances 1891-2000), "
              f"dont {n_vivants:,} encore donnés en {bdec[-1]}-{bdec[-1] + 9} ; {n_deces:,} noms distincts dans le fichier des décès "
              f"({n_deces30:,} portés par au moins un mort depuis 2000)")
        compar = (f"<p>Pour comparer : le fichier des noms compte <b>{nb(n_fichier)}</b> noms donnés au moins 30 fois entre 1891 et 2000 "
                  f"(variantes d'écriture regroupées), dont <b>{nb(n_vivants)}</b> encore donnés à au moins un enfant en "
                  f"{bdec[-1]}-{bdec[-1] + 9}. En comptant les noms rares, le fichier des décès en contient <b>{nb(n_deces)}</b> "
                  f"différents depuis 1970, dont {nb(n_deces30)} portés par au moins un mort depuis 2000. La liste rouge concerne donc "
                  f"{pc_(sum(tab.loc[c, 'noms'] for c in ('CR', 'EN', 'VU')), n_fichier)} des noms du fichier des noms ; les noms "
                  f"éteints, surtout des petits noms, se comparent plutôt au million de noms rares.</p>")
    else:
        compar = (f"<p>Pour comparer : le fichier des décès contient <b>{nb(n_deces)}</b> noms différents depuis 1970, dont "
                  f"{nb(n_deces30)} portés par au moins un mort depuis 2000.</p>")
    if mode == "fichier des noms":
        tete = (f"<p>Comme pour les espèces, une liste rouge. Le fichier des noms de l'INSEE compte les naissances de chaque nom, "
                f"décennie par décennie, de 1891 à 2000 ; le fichier des décès dit qui est mort depuis 1970, où et quand. "
                f"<b>{n('EX')}</b> noms sont éteints et ont un dernier porteur connu. <b>{n('CR')}</b> sont en danger critique "
                f"(plus aucune naissance depuis 1970 au moins), <b>{n('EN')}</b> en danger, <b>{n('VU')}</b> vulnérables, "
                f"<b>{n('NT')}</b> en déclin.</p>")
        methode = ("<p><b>Comment lire.</b> Le fichier des noms ne garde que les noms donnés au moins 30 fois ; ceux-là ne s'éteignent "
                   "presque jamais (30 naissances laissent presque toujours une descendance). Les noms éteints sont donc surtout des "
                   f"<b>petits noms</b>, absents de ce fichier : au moins {m['porteurs_min']} porteurs morts depuis 1970, tous nés avant "
                   "1921, aucun plus jeune. Pour les noms menacés, la catégorie dépend de la dernière décennie où un enfant a reçu le nom : "
                   "après trente ans sans naissance, il faudrait qu'un porteur devenu quinquagénaire ait un enfant. Les porteurs vivants sont "
                   "comptés « au plus » (naissances moins décès retrouvés : ceux morts avant 1970 ou à l'étranger manquent). Le fichier des "
                   "noms s'arrête en 2000 : un nom vulnérable a pu renaître depuis.</p>")
    else:
        tete = f"<p><b>{n('EX')}</b> noms probablement éteints ont un dernier porteur dans le fichier des décès depuis 1970.</p>"
        methode = (f"<p><b>Mode dégradé, sans le fichier des noms de l'INSEE</b> : seuls les noms éteints sont repérés, ceux d'au moins "
                   f"{m['porteurs_min']} porteurs décédés depuis 1970, tous nés avant 1921. Sans le nombre de naissances, on ne peut pas "
                   "classer les noms menacés.</p>")
    fh = lambda f: f.to_html(full_html=False, include_plotlyjs=False, config={"displaylogo": False})
    import plotly.offline
    html = ["<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>M3b : Liste rouge des noms</title>",
            f"<style>{css}</style><script>{plotly.offline.get_plotlyjs()}</script></head><body>",
            "<h1>La liste rouge des noms de famille</h1>", tete, compar, fh(fig_l) if len(cats) > 1 else "", methode,
            "<h2>Les fiches</h2><div class=onglets id=onglets></div><p id=def></p><div class=fiches id=fiches></div>",
            "<h2>Chercher un nom</h2><p><input id=filtre placeholder='Filtrer (ex. : LE, ER, KER…)'> <select id=statut></select> "
            "<button id=hasard>Un nom au hasard</button> <span class=m id=compte></span></p><div id=det></div><table id=tab></table>",
            f"<p class=m>Tableau : les {nb(m['table_max'])} noms les plus portés de chaque catégorie. Liste complète dans M3b_noms_disparus.csv.</p>",
            "<p style='font-size:12px;color:#666;margin-top:30px'>Sources : INSEE, fichier des personnes décédées 1970-2025 ; fichier des noms "
            "(naissances 1891-2000). Limites : orthographes voisines (un nom peut survivre sous une variante, ou avoir été mal saisi), "
            "porteurs nés ou morts à l'étranger, fichier des décès incomplet avant 1973. Données nominatives publiques : prénom usuel, "
            "années et communes seulement.</p>",
            "<script>" + js.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False, separators=(",", ":"))) + "</script></body></html>"]
    dest = os.path.join(out, "M3b_noms_disparus.html")
    with open(dest, "w", encoding="utf-8") as f:
        f.write("\n".join(html))
    print(f"-> {dest} ({os.path.getsize(dest) // 1024:,} Ko, {len(lignes):,} noms)")


if __name__ == "__main__":
    main()
