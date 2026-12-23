#!/usr/bin/env python3
"""S. Le site de publication : UN SEUL fichier HTML, bilingue FR/EN, qui regroupe les modules retenus.

Lit ce que les modules ont déjà produit et l'assemble avec le gabarit de src/site/
(gabarit.html, site.css, site.js, i18n.js, d3, polices). Tout est embarqué : la page s'ouvre
sans connexion et se met en ligne telle quelle.

  0  le fichier          deces_n.parquet (compteur, mur de points, chiffres clés)
  1  d'une région à l'autre  carte des diasporas (calculée ici, comme dans V1, mise en cache) ; V1b_regions.csv
  2  naître et mourir    V5_*_par_annee.csv ; V12_jours.csv ; V15b_ratio_lisse.csv + V15b_synthese_tranches.csv ;
                         M5_departements.csv + M5_communes.csv (longévité, métropole seulement)
  3  ton nom             M3_site.json (écrit par M3_patronymes.py) ; M3b_site.json (M3b_noms_disparus.py) ;
                         M4_ecarts.csv (encart jumeaux)
  4  ton prénom          M2_prenoms.csv

Un module absent n'empêche rien : sa place affiche la commande à lancer.
Toutes les séries démarrent en `[site] an_min` (1972 : 1970 et 1971 sont incomplètes dans le fichier).

  py -3.12 src/S_site.py
  py -3.12 src/S_site.py --recalcul      # refait la carte des diasporas (sinon reprise du cache)
Sorties : sorties/site/28_millions_de_vies.html (la page seule)
          docs/ (la page en index.html, les icônes et l'image de partage : ce que GitHub Pages publie)

Textes : src/site/i18n.js (une clé = une phrase en français et en anglais). Style : src/site/site.css.
"""
import argparse
import base64
import datetime as dt
import json
import os
import re
import shutil
import sys

import pandas as pd

from commun import RACINE, config, chemin, connexion, sql_path, exiger, Chrono

ICI = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(ICI, "site")
DEFAUTS = {"an_min": 1972,           # première année de décès affichée partout
           "simplification": 0.005,  # contours des bassins de vie et départements (degrés)
           "noms_min": 1000,         # « tape ton nom » : porteurs minimum (plus bas = page plus lourde)
           "noms_max": 8000,         # ... et au plus ce nombre de noms (les plus portés)
           "liste_rouge_max": 300,   # noms par catégorie dans la liste rouge
           "publication": "docs",    # dossier prêt à publier (GitHub Pages : branche main, dossier /docs)
           "url": "https://vizconti.github.io/28-million-lives/",   # adresse publique, avec / final
           "v5_effectif": 3000}      # tirage de V5 (--effectif)


def lire(nom, mode="r"):
    with open(os.path.join(SITE, nom), mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        return f.read()


def sortie(cfg, module, fichier):
    p = os.path.join(cfg["chemins"]["sorties"], module, fichier)
    if not os.path.exists(p):
        print(f"  ({module}/{fichier} absent : section laissée vide ; lance src/{module}.py)")
        return None
    return p


def csv_sortie(cfg, module, fichier):
    p = sortie(cfg, module, fichier)
    return None if p is None else pd.read_csv(p, dtype={"dep": str})


def joli(s):
    """JEAN-PIERRE -> Jean-Pierre, LE GALL -> Le Gall."""
    return "-".join(" ".join(m.capitalize() for m in p.split(" ")) for p in str(s or "").split("-"))


ACCENTS = {w.upper().translate(str.maketrans("ÉÈÊËÀÂÄÎÏÔÖÛÜÙÇ", "EEEEAAAIIOOUUUC")): w for w in """
André Andrée Aimé Aimée Amédée Anaïs Benoît Célestin Céline Cécile Cédric Chloé Clément Clémence Désiré Désirée Dominique
Édith Édouard Élie Élisabeth Éliane Élise Émile Émilie Émilienne Éric Ernestine Étienne Eugène Eugénie Félix Fernande Françoise
François Frédéric Frédérique Gérard Gérald Géraldine Gisèle Gaëlle Grégoire Grégory Hélène Henriette Hervé Honoré Inès Irène
Jérôme Jérémy Joël Joëlle Josée Josèphe Léa Léo Léon Léone Léonie Léonce Lucienne Léontine Ludovic Madeleine Mélanie Mégane
Michèle Mylène Noël Noëlle Noémie Océane Odette Pélagie Prosper Raphaël Raphaëlle Régine Régis Rémi Rémy René Renée Sébastien
Séverine Stéphane Stéphanie Sylvère Thérèse Théo Théodore Valérie Valère Véronique Zoé Jérémie Ghislaine Aurélie Aurélien
Anaëlle Maëlle Maël Loïc Gaël Noé Joséphine Mélissa Laëtitia Cléo Agnès Béatrice Bérénice Danièle Ginette Héloïse Irénée Léandre
""".split()}


def prenom_joli(s):
    """Fichier sans accents : RENE -> René, JEAN -> Jean."""
    s = str(s or "")
    return ACCENTS.get(s.upper(), joli(s))


def creux(valeurs, seuil):
    """Liste dense -> [écart d'indice, valeur, ...] pour les valeurs >= seuil (le reste est masqué)."""
    out, prec = [], -1
    for i, v in enumerate(valeurs):
        if v and v >= seuil:
            out += [i - prec, int(v)]
            prec = i
    return out


def encoder_geo(fc, q=1000):
    """Contours -> entiers (1/q degré) en écarts successifs : 3 à 5 fois plus léger que du GeoJSON."""
    def polys(g):
        return [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"] if g["type"] == "MultiPolygon" else []
    xs = [p[0] for f in fc["features"] for po in polys(f["geometry"]) for r in po for p in r]
    ys = [p[1] for f in fc["features"] for po in polys(f["geometry"]) for r in po for p in r]
    x0, y0 = min(xs), min(ys)
    feats = []
    for f in fc["features"]:
        pf = []
        for po in polys(f["geometry"]):
            rr = []
            for r in po:
                pts = []
                for x, y in r:
                    p = (round((x - x0) * q), round((y - y0) * q))
                    if not pts or p != pts[-1]:
                        pts.append(p)
                if len(pts) < 4:
                    continue
                flat, px, py = [], 0, 0
                for x, y in pts:
                    flat += [x - px, y - py]
                    px, py = x, y
                rr.append(flat)
            if rr:
                pf.append(rr)
        feats.append([str(f["id"]), pf])
    return {"q": q, "x0": round(x0, 4), "y0": round(y0, 4), "f": feats}


# ---------------------------------------------------------------- 0. intro
def donnees_intro(cfg, con, an_min):
    src = os.path.join(cfg["chemins"]["base"], "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    q = f"read_parquet('{sql_path(src)}') WHERE annee_deces BETWEEN {an_min} AND 2025"
    par_an = con.execute(f"SELECT annee_deces, count(*) FROM {q} GROUP BY 1 ORDER BY 1").fetchall()
    total, communes, pays, etr = con.execute(f"""SELECT count(*),
        count(DISTINCT CASE WHEN NOT ne_etranger THEN com_naiss END),
        count(DISTINCT CASE WHEN ne_etranger THEN com_naiss END),
        avg(CASE WHEN ne_etranger THEN 1.0 ELSE 0.0 END) FROM {q}""").fetchone()
    top = lambda col, cond: con.execute(f"SELECT {col} FROM {q} AND {cond} AND {col} IS NOT NULL AND {col} <> '' "
                                        f"GROUP BY 1 ORDER BY count(*) DESC LIMIT 1").fetchone()[0]
    unite = 10 ** max(0, len(str(int(total))) - 5)  # 1 000 pour 28 M : ~28 000 points
    print(f"  {total:,} décès {an_min}-{par_an[-1][0]}")
    return dict(total=int(total), an_min=int(par_an[0][0]), an_max=int(par_an[-1][0]),
                par_an=[[int(a), int(n)] for a, n in par_an], unite=unite,
                communes=int(communes), pays=int(pays), part_etranger=round(float(etr), 4),
                prenom_h=prenom_joli(top("prenom1", "sexe = 1")), prenom_f=prenom_joli(top("prenom1", "sexe = 2")), nom=joli(top("nom", "TRUE")))


# ---------------------------------------------------------------- 1. diasporas (V1)
GROUPES_EN = {"Bretagne": "Brittany", "Normandie": "Normandy", "Corse": "Corsica", "Île-de-France": "Paris region",
              "Algérie française (nés avant 1963)": "French Algeria (born before 1963)",
              "Algérie (nés à partir de 1963)": "Algeria (born 1963 or later)", "Maroc": "Morocco", "Tunisie": "Tunisia",
              "Italie": "Italy", "Espagne": "Spain", "Portugal": "Portugal", "Pologne": "Poland", "Belgique": "Belgium",
              "Allemagne": "Germany", "Suisse": "Switzerland", "Royaume-Uni": "United Kingdom", "Turquie": "Turkey",
              "Viêt Nam, Laos, Cambodge": "Vietnam, Laos, Cambodia", "Afrique subsaharienne (15 pays)": "Sub-Saharan Africa (15 countries)",
              "Tous les nés à l'étranger": "All born abroad", "Paris intra-muros": "Paris (city proper)",
              "Massif central": "Massif Central"}


def donnees_v1(cfg, con, s, recalcul):
    """Carte des diasporas : décès par bassin de vie de décès, pour chaque origine du menu. Mise en cache."""
    base = cfg["chemins"]["base"]
    src = os.path.join(base, "deces_n.parquet")
    fond = os.path.join(base, "bv_contours.geojson")
    if not os.path.exists(fond):
        print("  (bv_contours.geojson absent : carte des diasporas laissée vide ; lance src/51_fond_bv.py)")
        return None
    cache = os.path.join(cfg["chemins"]["sorties"], "site", "cache_diasporas.json")
    cle = f"{os.path.getmtime(src):.0f}-{os.path.getmtime(fond):.0f}-{s['an_min']}-{s['simplification']}-{cfg['analyse']['seuil_diffusion']}-v2"
    if not recalcul and os.path.exists(cache):
        c = json.load(open(cache, encoding="utf-8"))
        if c.get("cle") == cle:
            print("  carte des diasporas : reprise du cache (--recalcul pour la refaire)")
            return c["v1"]
    import V1_matrice_flux as V1
    print("  carte des diasporas : calcul (quelques minutes)…")
    v1 = dict(cfg.get("v1", {}))
    v1["deces_de"] = s["an_min"]
    v1.setdefault("solde_nes_avant", 1940)
    v1.setdefault("diasporas", {})
    _, dia, groupes, pardep, seuil = V1.cartes_bv(con, src, cfg, v1)
    fc = V1.fond_bv(fond, s["simplification"])
    ids = [f["id"] for f in fc["features"]]
    libs = [f["properties"].get("lib_bv") or f["id"] for f in fc["features"]]
    d = dia.set_index("bv").reindex(ids)
    pdp = pardep.reindex(ids).fillna(0)

    def col(deps):
        deps = [x for x in deps if x in pdp.columns]
        return pdp[deps].sum(axis=1).astype(int).tolist() if deps else [0] * len(ids)

    menu = []
    for r, ds in V1.REGIONS:
        menu.append(dict(c="reg", fr=r, en=GROUPES_EN.get(r, r), v=col(ds)))
    for dep in sorted(V1.DEPS):
        menu.append(dict(c="dep", fr=f"{V1.NOMS_DEP[dep]} ({dep})", en=f"{V1.NOMS_DEP[dep]} ({dep})", v=col([dep])))
    doms = [c for c in pdp.columns if str(c).startswith("97")]
    menu.append(dict(c="dom", fr="Tous les DOM", en="All overseas départements", v=col(doms)))
    menu.append(dict(c="dom", fr="Antilles", en="French Caribbean", v=col(["971", "972"])))
    for c, nm in V1.NOMS_DOM.items():
        menu.append(dict(c="dom", fr=nm, en=nm, v=col([c])))
    for i, g in enumerate(groupes):
        cat, lib = g.split(" · ", 1) if " · " in g else ("Autre", g)
        menu.append(dict(c={"Algérie": "alg", "Pays": "pays"}.get(cat, "autre"), fr=lib, en=GROUPES_EN.get(lib, lib),
                         v=d[f"g{i}"].fillna(0).astype(int).tolist()))
    for m in menu:
        m["tot"] = int(sum(m["v"]))      # vrai total, avant de masquer les petits effectifs
        m["v"] = creux(m["v"], seuil)
    out = dict(geo=encoder_geo(fc), libs=libs, deces=[int(x) if x >= seuil else 0 for x in d.deces.fillna(0)],
               menu=menu, encarts=[[V1.ENCARTS[k][0]] + list(V1.ENCARTS[k][2]) + [V1.ENCARTS[k][3]] for k in fc.get("encarts", [])],
               cadre=[V1.LON_CARTE, [41.2, 51.3]])
    json.dump({"cle": cle, "v1": out}, open(cache, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    return out


def fond_departements(cfg, s):
    p = os.path.join(cfg["chemins"]["base"], "dep_contours.geojson")
    if not os.path.exists(p):
        print("  (dep_contours.geojson absent : pas de contours de départements ; lance src/M3_patronymes.py)")
        return None
    import V1_matrice_flux as V1
    return encoder_geo(V1.fond_bv(p, s["simplification"]))


# ---------------------------------------------------------------- 1. V1b
OM_DEBUT = 1988


def donnees_v1b(cfg, an_min):
    df = csv_sortie(cfg, "V1b_soldes_annuels", "V1b_regions.csv")
    if df is None:
        return None
    from V1_matrice_flux import REGIONS
    from V1b_soldes_annuels import bascule
    df = df[df.annee >= an_min].copy()
    om = (df.region == "Outre-mer") & (df.annee <= OM_DEBUT)   # couverture des DOM incomplète jusqu'en 1988 inclus
    df.loc[om, ["solde", "entrants", "sortants", "deces", "pour_100_deces"]] = float("nan")
    annees = sorted(int(a) for a in df.annee.unique())
    ordre = [r for r, _ in REGIONS] + (["Outre-mer"] if "Outre-mer" in set(df.region) else [])
    regions = []
    for r in ordre:
        x = df[df.region == r].set_index("annee").reindex(annees)
        if not (x.deces.fillna(0) > 0).any():
            continue
        v = x.dropna(subset=["solde"])
        b = bascule(v.solde)
        m5 = v.solde.rolling(5, center=True, min_periods=3).mean()
        # groupe : signe moyen des 10 premières et des 10 dernières années (en pour 100 décès)
        p = v.pour_100_deces
        debut, fin_ = p.head(10).mean(), p.tail(10).mean()
        if debut >= 0 and fin_ >= 0:
            groupe = "attire"
        elif debut < 0 and fin_ < 0:
            groupe = "perd"
        else:
            groupe = "inverse" if debut > 0 else "bascule"
        if groupe in ("perd", "attire"):
            b = None
        nul = lambda c, f: [None if z != z else f(z) for z in x[c]]
        regions.append(dict(nom=r, solde=nul("solde", int), p100=nul("pour_100_deces", lambda z: round(z, 1)),
                            e=nul("entrants", int), s=nul("sortants", int), bascule=b, groupe=groupe,
                            fin=round(float(v.pour_100_deces.tail(5).mean()), 2)))
    idf = next((r["bascule"] for r in regions if r["nom"] == "Île-de-France"), None)
    return dict(annees=annees, regions=regions, bascule_idf=idf)


# ---------------------------------------------------------------- 2. V5, V12, V15b
def donnees_v5(cfg, s):
    n = csv_sortie(cfg, "V5_maternites", "V5_naissance_par_annee.csv")
    if n is None:
        return None
    n = n.dropna(subset=["communes_tirage"])
    return dict(k=s["v5_effectif"], n=[[int(a), int(v)] for a, v in zip(n.annee_naissance, n.communes_tirage)])


def attendu_robuste(df):
    """Attendu d'un jour = MÉDIANE des décès des mêmes jours (± 3 jours) des deux années d'avant et des deux d'après
    (28 jours). La moyenne de V12 se laissait gonfler par un pic voisin (canicule 2003, Covid 2020) :
    les années d'à côté sortaient en bleu. La médiane ignore ces quelques jours extrêmes."""
    import numpy as np
    s = df.assign(date=pd.to_datetime(df.date)).set_index("date").deces.astype(float)
    voisins = []
    for dy in (-2, -1, 1, 2):
        for dd in range(-3, 4):
            idx = s.index + pd.DateOffset(years=dy) + pd.Timedelta(days=dd)
            voisins.append(s.reindex(idx).to_numpy())
    att = np.nanmedian(np.vstack(voisins), axis=0)
    df = df.copy()
    df["attendu"] = att
    df["ratio"] = (s.to_numpy() / att).round(3)
    return df


def donnees_v12(cfg, an_min):
    df = csv_sortie(cfg, "V12_calendrier", "V12_jours.csv")
    if df is None:
        return None
    df = attendu_robuste(df)
    df = df[df.ratio.notna() & (df.annee >= max(an_min, 1973))]   # 1972 : attendu faussé par 1970-1971 incomplètes
    annees = sorted(int(a) for a in df.annee.unique())
    ratio = [[0] * 366 for _ in annees]
    deces = [[0] * 366 for _ in annees]
    pos = {a: i for i, a in enumerate(annees)}
    for a, j, n, r in zip(df.annee, df.jour, df.deces, df.ratio):
        i = pos[int(a)]
        ratio[i][int(j) - 1] = max(1, int(round(r * 1000)))
        deces[i][int(j) - 1] = int(n)
    return dict(annees=annees, ratio=ratio, deces=deces, episodes=episodes(df))


# épisodes connus : (clé du texte, début, fin, sens). Affichés seulement si le fichier les montre vraiment
# (semaine la plus marquée au moins +12 %, ou au moins -15 % pour une lacune).
EPISODES = [("canicule76", "1976-06-20", "1976-07-20", 1), ("canicule83", "1983-07-05", "1983-08-05", 1),
            ("grippe89", "1989-12-01", "1990-01-31", 1), ("lacune97", "1997-01-01", "1997-12-31", -1),
            ("canicule03", "2003-08-01", "2003-08-25", 1), ("canicule06", "2006-07-10", "2006-07-31", 1),
            ("grippe15", "2015-01-10", "2015-03-10", 1), ("grippe17", "2016-12-15", "2017-02-10", 1),
            ("canicule19", "2019-06-20", "2019-07-31", 1), ("covid20a", "2020-03-10", "2020-05-10", 1),
            ("covid20b", "2020-10-10", "2020-12-31", 1), ("canicule22", "2022-06-10", "2022-08-20", 1),
            ("fin25", "2025-11-01", "2025-12-31", -1)]


def episodes(df):
    s = df.assign(date=pd.to_datetime(df.date)).set_index("date").sort_index()
    w = s.deces.rolling(7, center=True).sum() / s.attendu.rolling(7, center=True).sum()
    out = []
    for cle, d0, d1, sens in EPISODES:
        x = w[d0:d1].dropna()
        if x.empty:
            continue
        j = x.idxmax() if sens > 0 else x.idxmin()
        v = float(x.loc[j])
        if (sens > 0 and v >= 1.12) or (sens < 0 and v <= 0.85):
            out.append([cle, j.strftime("%Y-%m-%d"), round(v, 3)])
    print(f"  calendrier : {len(out)} épisodes annotés ({', '.join(e[0] for e in out)})")
    return out


def donnees_v15(cfg):
    l = csv_sortie(cfg, "V15b_anniversaire_age", "V15b_ratio_lisse.csv")
    t = csv_sortie(cfg, "V15b_anniversaire_age", "V15b_synthese_tranches.csv")
    if l is None or t is None:
        return None
    G = {"Ensemble": "tous", "Hommes": "h", "Femmes": "f"}
    courbes = {G[g]: [[int(r.age), round(r.ratio, 4), round(r.ic95_bas, 4), round(r.ic95_haut, 4)]
                      for r in x.itertuples() if r.ratio == r.ratio] for g, x in l.groupby("groupe") if g in G}
    tranches = {G[g]: [[str(r.tranche), round(r.ratio, 4), round(r.ic95_bas, 4), round(r.ic95_haut, 4)] for r in x.itertuples()]
                for g, x in t.groupby("groupe") if g in G}
    return dict(courbes=courbes, tranches=tranches)


def donnees_m5(cfg):
    """Où fallait-il naître pour vivre vieux : départements et communes de métropole seulement
    (l'outre-mer est écarté : chiffres peu crédibles, couverture du fichier douteuse avant 1988).
    La référence est la moyenne de la métropole, recalculée ici sans l'outre-mer."""
    d = csv_sortie(cfg, "M5_longevite", "M5_departements.csv")
    if d is None:
        return None
    m5 = dict({"nes_de": 1903, "nes_a": 1920, "age_min": 70, "recherche_min": 50}, **cfg.get("m5", {}))
    d = d[~d.dep.str.startswith("97")].copy()
    ks = ("ens", "h", "f")
    # moyenne métropolitaine exacte : e70 brute pondérée par les effectifs
    ref = [round(float((d[f"e70_{k}"] * d[f"n_{k}"]).sum() / d[f"n_{k}"].sum()), 3) for k in ks]
    r2 = lambda v: None if v != v else round(float(v), 2)
    effectifs = lambda r: [0 if v != v else int(v) for v in (r.n_h, r.n_f)]   # hommes, femmes
    deps = [[r.dep, int(r.n_ens)] + [r2(getattr(r, f"e70_lisse_{k}")) for k in ks] + [r2(r.ic95_ens)] + effectifs(r)
            for r in d.itertuples()]
    communes = []
    p = sortie(cfg, "M5_longevite", "M5_communes.csv")
    if p is not None:
        c = pd.read_csv(p, dtype={"com": str, "dep": str})
        c = c[(c.n_ens >= m5["recherche_min"]) & ~c.dep.fillna("97").str.startswith("97")]
        c = c.sort_values("e70_lisse_ens", ascending=False)
        communes = [[str(r.libelle if r.libelle == r.libelle else r.com), r.dep, int(r.n_ens)] +
                    [r2(getattr(r, f"e70_lisse_{k}")) for k in ks] + effectifs(r) for r in c.itertuples()]
    bvs = []
    p = sortie(cfg, "M5_longevite", "M5_bv.csv")
    if p is not None:
        b = pd.read_csv(p, dtype={"bv": str})
        b = b[~b.bv.str.startswith("97") & ~b.bv.str.startswith("_")]   # outre-mer et bassins fictifs écartés
        bvs = [[r.bv, None if r.lib_bv != r.lib_bv else str(r.lib_bv), int(r.n_ens)] +
               [r2(getattr(r, f"e70_lisse_{k}")) for k in ks] + [r2(r.ic95_ens)] + effectifs(r) for r in b.itertuples()]
    print(f"  longévité : {len(deps)} départements et {len(bvs):,} bassins de vie de métropole, {len(communes):,} communes "
          f"(au moins {m5['recherche_min']} natifs) ; e70 métropole {ref[0]:.2f} (H {ref[1]:.2f}, F {ref[2]:.2f})")
    return dict(ref=ref, deps=deps, bvs=bvs, communes=communes, nes=[m5["nes_de"], m5["nes_a"]], age=m5["age_min"],
                min=m5["recherche_min"], rang_min=300)     # pas de rang sous 300 natifs : trop incertain


def fond_bv_metro(cfg, s):
    """Contours des bassins de vie de métropole pour la carte de longévité, quand la carte des diasporas
    (qui les embarque déjà) est absente."""
    p = os.path.join(cfg["chemins"]["base"], "bv_contours.geojson")
    if not os.path.exists(p):
        print("  (bv_contours.geojson absent : carte de longévité par département ; lance src/51_fond_bv.py)")
        return None
    import V1_matrice_flux as V1
    fc = V1.fond_bv(p, s["simplification"])
    fc["features"] = [f for f in fc["features"] if not str(f["id"]).startswith("97")]
    return dict(encoder_geo(fc), libs=[f["properties"].get("lib_bv") or f["id"] for f in fc["features"]])


# ---------------------------------------------------------------- 3. noms (M3, M3b)
def donnees_m3(cfg, s):
    p = sortie(cfg, "M3_patronymes", "M3_site.json")
    if p is None:
        return None
    M = json.load(open(p, encoding="utf-8"))
    noms = [n for n in M["noms"] if n[1] >= s["noms_min"]]
    noms = sorted(sorted(noms, key=lambda n: -n[1])[:s["noms_max"]], key=lambda n: n[0])
    gens = cfg.get("m3", {}).get("generations", [[1850, 1914], [1915, 1944], [1945, 2025]])
    # nom, porteurs, berceau (indice), part des anciens au berceau, [n, % nés au berceau, % morts au berceau, km] par génération, couches
    out = [[n[0], n[1], n[2], n[3], [[g[0], g[1], g[2], g[3]] for g in n[5]], n[6]] for n in noms]
    print(f"  « tape ton nom » : {len(out):,} noms (au moins {s['noms_min']} porteurs)")
    ex = [e for e in M.get("exemples", []) if any(n[0] == e for n in out)][:8]
    return dict(gens=gens, deps=M["deps"], tot=M["tot"], noms=out, loc=M.get("loc", 0.4), noms_min=s["noms_min"],
                exemples=ex or [n[0] for n in sorted(out, key=lambda n: -n[1])[:5]])


def donnees_m3b(cfg, s):
    p = sortie(cfg, "M3b_noms_disparus", "M3b_site.json")
    if p is None:
        return None
    M = json.load(open(p, encoding="utf-8"))
    par_cat = {}
    for r in M["l"]:
        for x in r.get("dr") or []:
            x["p"] = prenom_joli(x.get("p"))
        par_cat.setdefault(r["c"], [])
        if len(par_cat[r["c"]]) < s["liste_rouge_max"]:
            par_cat[r["c"]].append([r["n"], r.get("b"), r["m"], r.get("v"), r.get("dep") or "", r.get("an"),
                                    # une personne n'est citée que pour un nom éteint : rien dans la page pour les noms encore portés
                                    (r.get("dr") or [None])[0] if r["c"] == "EX" else None])
    tab = {c: [v.get("noms", 0), v.get("vivants au plus", 0)] for c, v in M.get("tab", {}).items()}
    return dict(cats=par_cat, tab=tab)


def donnees_m4(cfg):
    """Jumeaux : écart entre les deux décès, jumeaux de même sexe / frère et sœur / deux inconnus tirés au hasard."""
    p = sortie(cfg, "M4_jumeaux", "M4_ecarts.csv")
    if p is None:
        return None
    ec = pd.read_csv(p, sep=";", decimal=",", encoding="utf-8-sig")
    m4 = dict({"ecart_de": 1890, "ecart_a": 1925, "ecart_max": 45, "tirages": 5}, **cfg.get("m4", {}))
    seuil = cfg["analyse"]["seuil_diffusion"]
    groupes = {"meme": (ec.groupe == "jumeaux") & ec.type.isin(["HH", "FF"]),
               "mixte": (ec.groupe == "jumeaux") & (ec.type == "HF"),
               "hasard": (ec.groupe == "hasard") & ec.type.isin(["HH", "FF"]),      # comparé aux jumeaux de même sexe
               "hasard_mixte": (ec.groupe == "hasard") & (ec.type == "HF")}        # comparé aux frères et sœurs
    out = {}
    for g, masque in groupes.items():
        h = ec[masque].groupby("ecart_ans").paires.sum().sort_index()
        n = int(h.sum())
        if n < seuil:
            continue
        part = h / n
        cum = part.cumsum()
        # médiane interpolée dans la tranche d'un an qui la contient
        k = int((cum >= 0.5).idxmax())
        avant = float(cum.get(k - 1, 0.0))
        med = k + (0.5 - avant) / float(part.loc[k]) if part.loc[k] > 0 else float(k)
        out[g] = dict(n=n if not g.startswith("hasard") else n // int(m4["tirages"]), p=[round(100 * float(v), 3) for v in part],
                      med=round(med, 1), m1=round(float(part.loc[0]), 4), m5=round(float(part.loc[:4].sum()), 4))
    if "meme" not in out or "hasard" not in out:
        return None
    temoin = out.pop("hasard_mixte", None)
    if "mixte" in out and temoin:
        out["mixte"]["temoin"] = temoin["med"]
    # part des paires qui ne sont sans doute que des homonymes nés le même jour (estimée par M4)
    hom, p = None, sortie(cfg, "M4_jumeaux", "M4_taux_annuel.csv")
    if p is not None:
        a = pd.read_csv(p, sep=";", decimal=",", encoding="utf-8-sig")
        a = a[a.annee_naiss.between(m4["ecart_de"], m4["ecart_a"])]
        if a.paires.sum():
            hom = round(float((a.homonymes_meme_sexe + a.homonymes_mixtes).sum() / a.paires.sum()), 3)
    print(f"  jumeaux : écart médian {out['meme']['med']} ans (même sexe), "
          f"{out.get('mixte', {}).get('med')} (frère et sœur), {out['hasard']['med']} (hasard)")
    return dict(g=out, hom=hom, de=m4["ecart_de"], a=m4["ecart_a"], max=m4["ecart_max"])


# ---------------------------------------------------------------- 4. prénoms (M2)
def donnees_m2(cfg):
    df = csv_sortie(cfg, "M2_prenoms", "M2_prenoms.csv")
    if df is None:
        return None
    m2 = cfg.get("m2", {})
    mini = m2.get("naissances_min", 2000)
    if "attendus" in df.columns:
        # le tri se fait sur les décès attendus, pas sur les décès observés : sinon un prénom dont les porteurs
        # meurent peu disparaît du classement, et le bas de la liste est faussé
        seuils = {tuple(c): s for c, s in zip(m2.get("cohortes", []), m2.get("seuils", []))}
        mini_att = df.cohorte.map(lambda c: seuils.get(tuple(int(v) for v in re.findall(r"\d{4}", str(c))[:2]), 0))
        df = df[(df.attendus >= mini_att) & (df.naissances >= mini) & df.smr.notna() & (df.prenom.str.len() > 1)]
    else:
        df = df[df.retenu.astype(str).str.lower().isin(["true", "1"])]
    cohortes = []
    for c, x in df.groupby("cohorte", sort=False):
        ans = [int(v) for v in re.findall(r"\d{4}", str(c))]
        if len(ans) < 2:
            continue
        bloc = dict(de=ans[0], a=ans[1], age_de=int(x.age_de.iloc[0]), avant=int(x.age_avant.iloc[0]))
        for sx, k in (("Hommes", "h"), ("Femmes", "f")):
            y = x[x.sexe_lib == sx].sort_values("part_observee")
            if len(y):
                bloc[k] = dict(gen=round(float(y.part_generation.iloc[0]), 4),
                               p=[[prenom_joli(r.prenom), round(r.part_observee, 4), int(r.naissances)] for r in y.itertuples()])
        cohortes.append(bloc)
    cohortes.sort(key=lambda b: b["de"])
    return dict(cohortes=cohortes, min=mini)


# ---------------------------------------------------------------- assemblage
def polices():
    css = []
    for fam, poids in (("Fraunces", "300 800"), ("Inter", "400 700")):
        b64 = base64.b64encode(lire(f"{fam}.woff2", "rb")).decode()
        css.append(f"@font-face{{font-family:'{fam}';font-style:normal;font-weight:{poids};font-display:swap;"
                   f"src:url(data:font/woff2;base64,{b64}) format('woff2');}}")
    return "\n".join(css)


def assembler(D, s):
    """Données + gabarit -> page complète."""
    js_donnees = json.dumps(D, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = lire("gabarit.html").replace("/*URL*/", s["url"])
    for cle, nom, mime in (("/*ANIMATION*/", "vizconti_boucle.webp", "webp"), ("/*LOGO_FIXE*/", "marque/favicon.svg", "svg+xml")):
        page = page.replace(cle, f"data:image/{mime};base64," + base64.b64encode(lire(nom, "rb")).decode(), 1)
    for cle, val in (("/*FONTES*/", polices()), ("/*CSS*/", lire("site.css")), ("/*DONNEES*/", js_donnees),
                     ("/*D3*/", lire("d3.min.js")), ("/*I18N*/", lire("i18n.js")), ("/*JS*/", lire("site.js"))):
        page = page.replace(cle, val, 1)
    return page


def publier(page, dossier):
    """Dossier autonome : la page, les icônes et l'image d'aperçu des liens (src/site/marque)."""
    os.makedirs(dossier, exist_ok=True)
    with open(os.path.join(dossier, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    open(os.path.join(dossier, ".nojekyll"), "w").close()
    marque = os.path.join(SITE, "marque")
    for nom in sorted(os.listdir(marque)):
        shutil.copyfile(os.path.join(marque, nom), os.path.join(dossier, nom))
    poids = sum(os.path.getsize(os.path.join(dossier, n)) for n in os.listdir(dossier))
    print(f"-> {dossier} : prêt à publier ({poids / 1e6:.1f} Mo, GitHub Pages plafonne à 1 Go)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--recalcul", action="store_true", help="refait la carte des diasporas au lieu de reprendre le cache")
    a = ap.parse_args()
    cfg = config()
    s = dict(DEFAUTS, **cfg.get("site", {}))
    out = chemin(cfg, "sorties", "site")
    con = connexion(cfg)
    ch = Chrono("S : site de publication")
    D = dict(seuil=cfg["analyse"]["seuil_diffusion"], genere=dt.date.today().isoformat(), an_min=s["an_min"])
    print("0. le fichier")
    D["intro"] = donnees_intro(cfg, con, s["an_min"])
    print("1. d'une région à l'autre")
    D["v1"] = donnees_v1(cfg, con, s, a.recalcul)
    D["v1b"] = donnees_v1b(cfg, s["an_min"])
    print("2. naître et mourir")
    D["v5"] = donnees_v5(cfg, s)
    D["v12"] = donnees_v12(cfg, s["an_min"])
    D["v15"] = donnees_v15(cfg)
    D["m5"] = donnees_m5(cfg)
    if D["m5"] and D["m5"]["bvs"] and not D["v1"]:
        D["m5"]["geo"] = fond_bv_metro(cfg, s)   # sinon la carte reprend les contours de la carte des diasporas
    print("3. ton nom, 4. ton prénom")
    D["deps"] = fond_departements(cfg, s)
    import V1_matrice_flux as V1
    D["noms_dep"] = dict(V1.NOMS_DEP, **V1.NOMS_DOM)
    D["reg_dep"] = dict({d: r for r, ds in V1.REGIONS for d in ds}, **{d: "Outre-mer" for d in V1.NOMS_DOM})
    D["regions"] = [r for r, _ in V1.REGIONS] + ["Outre-mer"]
    D["m3"] = donnees_m3(cfg, s)
    D["m3b"] = donnees_m3b(cfg, s)
    D["m4"] = donnees_m4(cfg)
    D["m2"] = donnees_m2(cfg)
    print("Poids des données par section :")
    for k, v in D.items():
        if isinstance(v, (dict, list)):
            print(f"  {k:6s} {len(json.dumps(v, ensure_ascii=False, separators=(',', ':'))) // 1024:6,} Ko")
    page = assembler(D, s)
    dest = os.path.join(out, "28_millions_de_vies.html")
    with open(dest, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"-> {dest} ({os.path.getsize(dest) / 1e6:.1f} Mo)")
    absents = [k for k in ("v1", "v1b", "v5", "v12", "v15", "m5", "deps", "m3", "m3b", "m4", "m2") if not D[k]]
    if absents:
        print(f"Sections vides ({', '.join(absents)}) : docs/ n'est pas mis à jour.")
    else:
        publier(page, os.path.join(RACINE, s["publication"]))
    ch.fin()


if __name__ == "__main__":
    sys.exit(main())
