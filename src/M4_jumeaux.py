#!/usr/bin/env python3
"""M4. Les jumeaux du fichier des décès : combien, et à quelle distance l'un de l'autre meurent-ils ?

Détection : deux personnes de même nom de naissance, même date de naissance complète (jour et mois connus) et même
commune de naissance (code 2026, arrondissements de Paris, Lyon et Marseille regroupés), aux prénoms différents.
Le fichier donne le nom de naissance : les jumelles mariées sont retrouvées.

Pièges traités :
  - doublons (la même personne enregistrée deux fois, prénoms écrits autrement) : une paire est un doublon si les deux
    décès tombent le même jour, ou à moins de 31 jours dans la même commune avec des prénoms voisins (l'un contient
    l'autre, ou une ou deux lettres d'écart). On garde la fiche au plus petit identifiant. Les paires aux prénoms
    identiques sont écartées (doublon ou homonyme), et leur groupe aussi ;
  - homonymes fortuits (deux MARTIN nés le même jour à Paris sans être parents) : on compte les paires de même nom et
    même commune nées à 7, 14, 21 et 28 jours d'écart (impossible pour des frères et sœurs) ; leur moyenne estime les
    coïncidences du jour même, qu'on retire ;
  - on ne voit que les paires dont les DEUX membres sont morts entre 1970 et 2025 : on s'en tient aux générations
    anciennes (nées avant `fiable_a`, 1949 par défaut ; les années suivantes sont montrées grisées). Le taux mesuré est
    celui des jumeaux « survivants à deux » jusqu'en 1970, bien plus bas que le taux de gémellité à la naissance.

Sorties :
  1. taux de jumeaux retrouvés pour 1 000 personnes du fichier, par année de naissance, et sa décomposition en vrais
     et faux jumeaux par la règle de Weinberg (faux jumeaux = 2 × paires garçon-fille ; vrais = même sexe − mixtes) ;
  2. écart entre les deux dates de décès (générations `ecart_de`-`ecart_a`), frères, sœurs, frère-sœur, comparé à
     des paires tirées au hasard (même année de naissance, même sexe) : ce que la gémellité change.

  py -3.12 src/M4_jumeaux.py
Sorties : sorties/M4_jumeaux/M4_jumeaux.html, M4_taux_annuel.csv, M4_taux_decennie.csv, M4_ecarts.csv
"""
import base64
import json
import os

import numpy as np
import pandas as pd

from commun import config, chemin, connexion, sql_path, exiger, Chrono, RACINE

NORM_NOM = "regexp_replace(strip_accents(upper(coalesce({x}, ''))), '[^A-Z]', '', 'g')"
NORM_PR = "trim(regexp_replace(strip_accents(upper(coalesce({x}, ''))), '[^A-Z]+', ' ', 'g'))"
COM_MERE = ("CASE WHEN c LIKE '751%' THEN '75056' WHEN c LIKE '6938%' THEN '69123' "
            "WHEN c LIKE '132%' THEN '13055' ELSE c END")
# classement d'une paire (a, b) de même nom, même commune, même date de naissance (ou décalée pour le témoin)
VOISINS = ("(starts_with(a.pr || ' ', b.pr || ' ') OR starts_with(b.pr || ' ', a.pr || ' ') "
           "OR levenshtein(a.pr, b.pr) <= 2)")
CLASSE = f"""CASE WHEN a.dd = b.dd AND (a.pr = b.pr OR a.cd IS NOT DISTINCT FROM b.cd OR {VOISINS}) THEN 'doublon'
     WHEN a.pr = b.pr THEN 'memes_prenoms'
     WHEN a.cd IS NOT DISTINCT FROM b.cd AND abs(datediff('day', a.dd, b.dd)) <= 31 AND {VOISINS} THEN 'doublon'
     ELSE 'ok' END"""
TYPES = {"HH": "Deux frères", "FF": "Deux sœurs", "HF": "Frère et sœur"}


def params(cfg):
    m = dict(cfg.get("m4", {}))
    m.setdefault("nes_de", 1880)
    m.setdefault("nes_a", 1959)
    m.setdefault("fiable_a", 1949)
    m.setdefault("ecart_de", 1890)
    m.setdefault("ecart_a", 1925)
    m.setdefault("decalages", [7, 14, 21, 28])
    m.setdefault("tirages", 5)
    m.setdefault("ecart_max", 45)
    m["seuil"] = int(cfg.get("analyse", {}).get("seuil_diffusion", 10))
    return m


def detecter(con, src, m):
    ch = Chrono("Personnes nées en France, date de naissance complète")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE p AS
        WITH s AS (
          SELECT id, {NORM_NOM.format(x='nom')} AS nom, {NORM_PR.format(x='prenoms')} AS pr, sexe::INTEGER AS sexe,
                 annee_naiss::INTEGER AS an, date_naiss AS dn, coalesce(com_naiss, com_naiss_hist) AS c,
                 date_deces AS dd, com_deces AS cd
          FROM read_parquet('{sql_path(src)}')
          WHERE annee_naiss BETWEEN {m['nes_de']} AND {m['nes_a']} AND date_naiss IS NOT NULL
            AND date_deces IS NOT NULL AND sexe IN (1, 2))
        SELECT id, nom, regexp_replace(pr, ' +', ' ', 'g') AS pr, sexe, an, dn, {COM_MERE} AS com, dd, cd FROM s
        WHERE c IS NOT NULL AND c NOT LIKE '99%' AND length(nom) > 1 AND pr <> ''""")
    n = con.execute("SELECT count(*) FROM p").fetchone()[0]
    print(f"  {n:,} personnes nées en {m['nes_de']}-{m['nes_a']}")
    ch.fin()

    ch = Chrono("Paires candidates (même nom, même date, même commune)")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE cand AS
        SELECT a.id AS ia, b.id AS ib, a.nom, a.com, a.dn, a.an, a.sexe AS sa, b.sexe AS sb, a.dd AS da, b.dd AS db,
               {CLASSE} AS classe
        FROM p a JOIN p b ON a.nom = b.nom AND a.com = b.com AND a.dn = b.dn AND a.id < b.id""")
    con.execute("CREATE OR REPLACE TEMP TABLE dbl AS SELECT DISTINCT ib AS id FROM cand WHERE classe = 'doublon'")
    con.execute("""CREATE OR REPLACE TEMP TABLE c2 AS SELECT * FROM cand
        WHERE ia NOT IN (SELECT id FROM dbl) AND ib NOT IN (SELECT id FROM dbl)""")
    # groupes : personnes distinctes restantes par (nom, commune, date) ; ambigu si deux prénoms identiques
    con.execute("""CREATE OR REPLACE TEMP TABLE grp AS
        WITH pers AS (SELECT ia AS id, nom, com, dn FROM c2 UNION SELECT ib, nom, com, dn FROM c2)
        SELECT g.nom, g.com, g.dn, g.n, coalesce(a.ambigu, false) AS ambigu FROM
          (SELECT nom, com, dn, count(*) AS n FROM pers GROUP BY ALL) g
          LEFT JOIN (SELECT nom, com, dn, bool_or(classe = 'memes_prenoms') AS ambigu FROM c2 GROUP BY ALL) a
          USING (nom, com, dn)""")
    con.execute("""CREATE OR REPLACE TEMP TABLE tw AS
        SELECT c.*, CASE WHEN sa = 1 AND sb = 1 THEN 'HH' WHEN sa = 2 AND sb = 2 THEN 'FF' ELSE 'HF' END AS type
        FROM c2 c JOIN grp g USING (nom, com, dn) WHERE g.n = 2 AND NOT g.ambigu AND c.classe = 'ok'""")
    con.execute("""CREATE OR REPLACE TEMP TABLE tri AS
        SELECT g.nom, g.com, g.dn, year(g.dn) AS an FROM grp g JOIN c2 c USING (nom, com, dn)
        WHERE g.n = 3 AND NOT g.ambigu GROUP BY ALL HAVING bool_and(c.classe = 'ok') AND count(*) = 3""")
    bilan = con.execute("SELECT classe, count(*) FROM cand GROUP BY 1 ORDER BY 2 DESC").fetchall()
    print("  paires candidates : " + ", ".join(f"{c} {k:,}" for c, k in bilan))
    r = con.execute("""SELECT (SELECT count(*) FROM dbl), (SELECT count(*) FROM tw), (SELECT count(*) FROM tri),
        (SELECT count(*) FROM grp WHERE ambigu), (SELECT count(*) FROM grp WHERE n >= 4 AND NOT ambigu)""").fetchone()
    print(f"  doublons écartés {r[0]:,} · paires de jumeaux {r[1]:,} · triplés {r[2]:,} · groupes ambigus "
          f"(prénoms identiques) {r[3]:,} · groupes de 4 et plus écartés {r[4]:,}")
    ch.fin()

    ch = Chrono("Témoin : homonymes nés à 7-28 jours d'écart")
    # même règle que pour les jumeaux : une personne seule de chaque côté (groupe de 2), prénoms différents, pas doublon
    con.execute("""CREATE OR REPLACE TEMP TABLE q AS
        SELECT * FROM p WHERE id NOT IN (SELECT id FROM dbl)
        QUALIFY count(*) OVER (PARTITION BY nom, com, dn) = 1""")
    union = " UNION ALL ".join(
        f"""SELECT a.an, CASE WHEN a.sexe = b.sexe THEN 'meme' ELSE 'mixte' END AS sx, {CLASSE} AS classe
            FROM q a JOIN q b ON a.nom = b.nom AND a.com = b.com AND b.dn = a.dn + INTERVAL {int(k)} DAY"""
        for k in m["decalages"])
    con.execute(f"""CREATE OR REPLACE TEMP TABLE hom AS
        SELECT an, sx, count(*) / {len(m['decalages'])} AS h FROM ({union}) WHERE classe = 'ok' GROUP BY ALL""")
    h = con.execute("SELECT sum(h) FROM hom").fetchone()[0] or 0
    print(f"  {h:,.0f} paires homonymes fortuites estimées (soit {100 * h / max(r[1], 1):.1f} % des paires trouvées)")
    ch.fin()
    return r


def taux(con, m):
    df = con.execute("""
        WITH n AS (SELECT an, count(*) AS personnes FROM p WHERE id NOT IN (SELECT id FROM dbl) GROUP BY 1),
        t AS (SELECT an, count(*) FILTER (WHERE type <> 'HF') AS meme, count(*) FILTER (WHERE type = 'HF') AS mixte,
                     count(*) FILTER (WHERE type = 'HH') AS hh, count(*) FILTER (WHERE type = 'FF') AS ff FROM tw GROUP BY 1),
        h AS (SELECT an, sum(h) FILTER (WHERE sx = 'meme') AS h_meme, sum(h) FILTER (WHERE sx = 'mixte') AS h_mixte
              FROM hom GROUP BY 1),
        tr AS (SELECT an, count(*) AS triples FROM tri GROUP BY 1)
        SELECT n.an AS annee_naiss, n.personnes, coalesce(meme, 0) AS paires_meme_sexe, coalesce(mixte, 0) AS paires_mixtes,
               coalesce(hh, 0) AS paires_hh, coalesce(ff, 0) AS paires_ff,
               coalesce(h_meme, 0) AS homonymes_meme_sexe, coalesce(h_mixte, 0) AS homonymes_mixtes,
               coalesce(triples, 0) AS triples
        FROM n LEFT JOIN t USING (an) LEFT JOIN h USING (an) LEFT JOIN tr USING (an) ORDER BY 1""").df()
    df["paires"] = df.paires_meme_sexe + df.paires_mixtes
    df["paires_corrigees"] = (df.paires - df.homonymes_meme_sexe - df.homonymes_mixtes).clip(lower=0)
    df["jumeaux_pour_1000"] = 1000 * (2 * df.paires_corrigees + 3 * df.triples) / df.personnes
    df["brut_pour_1000"] = 1000 * (2 * df.paires + 3 * df.triples) / df.personnes
    df["fiable"] = df.annee_naiss <= m["fiable_a"]
    df["decennie"] = df.annee_naiss // 10 * 10
    g = df.groupby("decennie").agg(personnes=("personnes", "sum"), paires=("paires", "sum"),
                                   meme=("paires_meme_sexe", "sum"), mixte=("paires_mixtes", "sum"),
                                   h_meme=("homonymes_meme_sexe", "sum"), h_mixte=("homonymes_mixtes", "sum"),
                                   triples=("triples", "sum"), fin=("annee_naiss", "max")).reset_index()
    S = (g.meme - g.h_meme).clip(lower=0)
    O = (g.mixte - g.h_mixte).clip(lower=0)
    g["faux_pour_1000"] = 1000 * 2 * (2 * O) / g.personnes          # personnes faux jumeaux : 2 × (2 × paires mixtes)
    g["vrais_pour_1000"] = 1000 * 2 * (S - O).clip(lower=0) / g.personnes
    g["jumeaux_pour_1000"] = 1000 * (2 * (S + O) + 3 * g.triples) / g.personnes
    g["part_vrais"] = ((S - O).clip(lower=0) / (S + O)).where(S + O > 0)
    g["fiable"] = g.fin <= m["fiable_a"]
    return df, g


def ecarts(con, m):
    ch = Chrono("Écarts entre les deux décès, et paires tirées au hasard")
    de, a = m["ecart_de"], m["ecart_a"]
    con.execute(f"""CREATE OR REPLACE TEMP TABLE pool AS
        SELECT an, sexe, dd, row_number() OVER (PARTITION BY an, sexe ORDER BY hash(id)) AS r
        FROM p WHERE an BETWEEN {de} AND {a} AND id NOT IN (SELECT id FROM dbl)""")
    jum = con.execute(f"""SELECT type, datediff('day', da, db) AS j,
        CASE WHEN type = 'HF' THEN (CASE WHEN sa = 2 THEN da ELSE db END) > (CASE WHEN sa = 1 THEN da ELSE db END) END AS soeur_survit
        FROM tw WHERE an BETWEEN {de} AND {a}""").df()
    alea = con.execute(f"""
        WITH g AS (SELECT an, sexe, count(*) AS n FROM pool GROUP BY ALL),
        d AS (SELECT x.*, 1 + (hash(x.ia, t.t) % g.n)::BIGINT AS k FROM tw x CROSS JOIN range({int(m['tirages'])}) t(t)
              JOIN g ON g.an = x.an AND g.sexe = x.sb WHERE x.an BETWEEN {de} AND {a})
        SELECT d.type, datediff('day', d.da, q.dd) AS j,
          CASE WHEN d.type = 'HF' THEN (CASE WHEN d.sa = 2 THEN d.da ELSE q.dd END) > (CASE WHEN d.sa = 1 THEN d.da ELSE q.dd END) END AS soeur_survit
        FROM d JOIN pool q ON q.an = d.an AND q.sexe = d.sb AND q.r = d.k""").df()
    ch.fin()
    bins = np.arange(0, m["ecart_max"] + 1)
    lignes, stats = [], {}
    for t in TYPES:
        for src, df in (("jumeaux", jum), ("hasard", alea)):
            x = df[df.type == t]
            ans = x.j.abs().to_numpy() / 365.25
            n = len(ans)
            if n == 0:
                continue
            h, _ = np.histogram(np.minimum(ans, m["ecart_max"] - 1e-9), bins=bins)
            for b, v in zip(bins[:-1], h):
                lignes.append(dict(type=t, groupe=src, ecart_ans=int(b), paires=int(v), part=v / n))
            meme_jour = int((x.j == 0).sum())
            s = dict(paires=n, mediane=float(np.median(ans)), moins_1an=float((ans < 1).mean()),
                     moins_5ans=float((ans < 5).mean()), meme_jour=meme_jour if src == "hasard" or meme_jour >= m["seuil"] else None,
                     meme_jour_part=float((x.j == 0).mean()))
            if t == "HF":
                s["soeur_survit"] = float(x.soeur_survit.mean())
            if src == "hasard":
                s["paires"] = n // int(m["tirages"])
                s["meme_jour"] = (x.j == 0).sum() / int(m["tirages"])
            stats[f"{t}_{src}"] = s
            print(f"  {TYPES[t]:<14} {src:<8} {s['paires']:>8,} paires · écart médian {s['mediane']:5.1f} ans · "
                  f"< 1 an {100 * s['moins_1an']:4.1f} % · même jour {s['meme_jour'] if s['meme_jour'] is not None else '< seuil'}"
                  + (f" · la sœur survit {100 * s['soeur_survit']:.1f} %" if t == "HF" else ""))
    return pd.DataFrame(lignes), stats


def page(out, df, g, ec, stats, m, r):
    site = os.path.join(RACINE, "src", "site")
    d3 = open(os.path.join(site, "d3.min.js"), encoding="utf-8").read()
    polices = ""
    for fam, f in (("Fraunces", "Fraunces.woff2"), ("Inter", "Inter.woff2")):
        p = os.path.join(site, f)
        if os.path.exists(p):
            b = base64.b64encode(open(p, "rb").read()).decode()
            polices += f"@font-face{{font-family:'{fam}';src:url(data:font/woff2;base64,{b}) format('woff2');font-weight:100 900;font-display:swap}}"
    seuil = m["seuil"]
    annuel = [dict(a=int(x.annee_naiss), t=round(float(x.jumeaux_pour_1000), 3), b=round(float(x.brut_pour_1000), 3),
                   p=int(x.paires), h=round(float(x.homonymes_meme_sexe + x.homonymes_mixtes), 1), n=int(x.personnes),
                   f=bool(x.fiable)) for x in df.itertuples() if x.paires >= seuil]
    dec = [dict(d=int(x.decennie), v=round(float(x.vrais_pour_1000), 3), fx=round(float(x.faux_pour_1000), 3),
                t=round(float(x.jumeaux_pour_1000), 3), pv=None if pd.isna(x.part_vrais) else round(float(x.part_vrais), 3),
                p=int(x.paires), f=bool(x.fiable)) for x in g.itertuples() if x.paires >= seuil]
    hist = {}
    for (t, grp), x in ec.groupby(["type", "groupe"]):
        hist.setdefault(t, {})[grp] = [round(100 * v, 3) for v in x.sort_values("ecart_ans").part]
    fi = df[df.fiable]
    tot = dict(paires=int(fi.paires.sum()), corr=float(fi.paires_corrigees.sum()), hom=float(fi.paires.sum() - fi.paires_corrigees.sum()),
               personnes=int(fi.personnes.sum()), triples=int(fi.triples.sum()), doublons=int(r[0]))
    data = dict(annuel=annuel, dec=dec, hist=hist, stats=stats, tot=tot, types=TYPES,
                p=dict(nes_de=m["nes_de"], nes_a=m["nes_a"], fiable_a=m["fiable_a"], ecart_de=m["ecart_de"],
                       ecart_a=m["ecart_a"], ecart_max=m["ecart_max"], decalages=m["decalages"], tirages=m["tirages"]))
    html = GABARIT.replace("/*POLICES*/", polices).replace("/*D3*/", d3).replace(
        "/*DATA*/null", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    dest = os.path.join(out, "M4_jumeaux.html")
    with open(dest, "w", encoding="utf-8") as f:
        f.write(html)
    return dest


def main():
    cfg = config()
    m = params(cfg)
    src = os.path.join(cfg["chemins"]["base"], "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", "M4_jumeaux")
    con = connexion(cfg)
    r = detecter(con, src, m)
    df, g = taux(con, m)
    print("\nJumeaux retrouvés pour 1 000 personnes, par décennie de naissance (vrais / faux, règle de Weinberg) :")
    for x in g.itertuples():
        print(f"  {x.decennie}s {x.jumeaux_pour_1000:5.1f} ‰  (vrais {x.vrais_pour_1000:4.1f} · faux {x.faux_pour_1000:4.1f})"
              f"  {x.paires:>7,} paires{'' if x.fiable else '  [biaisé : les deux doivent être morts]'}")
    ec, stats = ecarts(con, m)
    df.to_csv(os.path.join(out, "M4_taux_annuel.csv"), index=False, sep=";", decimal=",", encoding="utf-8-sig")
    g.to_csv(os.path.join(out, "M4_taux_decennie.csv"), index=False, sep=";", decimal=",", encoding="utf-8-sig")
    ec.to_csv(os.path.join(out, "M4_ecarts.csv"), index=False, sep=";", decimal=",", encoding="utf-8-sig")
    dest = page(out, df, g, ec, stats, m, r)
    print(f"\nPage : {dest}")


GABARIT = r"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Les jumeaux du fichier des décès</title>
<style>/*POLICES*/
:root{--papier:#f6f1e8;--papier-2:#efe8db;--encre:#1d1b18;--encre-2:#5f584e;--encre-3:#978f83;--filet:#d8cfc0;
--chaud:#d2552a;--froid:#2c5d88;--gris:#8a8478;--serif:"Fraunces",Georgia,serif;--sans:"Inter",system-ui,-apple-system,"Segoe UI",sans-serif}
*{box-sizing:border-box}body{margin:0;background:var(--papier);color:var(--encre);font:400 17px/1.65 var(--sans);-webkit-font-smoothing:antialiased}
main{max-width:1000px;margin:0 auto;padding:56px 24px 80px}.txt{max-width:680px}
.sur{font:600 12px/1 var(--sans);letter-spacing:.14em;text-transform:uppercase;color:var(--chaud)}
h1{font:600 46px/1.08 var(--serif);margin:14px 0 18px;letter-spacing:-.01em}h2{font:600 28px/1.2 var(--serif);margin:64px 0 10px}
.chapo{font:400 20px/1.55 var(--serif);color:var(--encre-2)}p{color:var(--encre)}.m{color:var(--encre-2);font-size:14px}
.tuiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px;margin:28px 0}
.tuile{border-top:2px solid var(--encre);padding-top:10px}.tuile b{display:block;font:600 34px/1.1 var(--serif);font-variant-numeric:tabular-nums}
.tuile span{font-size:14px;color:var(--encre-2);line-height:1.4;display:block;margin-top:4px}
.graphe{position:relative;margin:18px 0 6px}.graphe svg{display:block;width:100%;overflow:visible}
.axe text{font:12px var(--sans);fill:var(--encre-3);font-variant-numeric:tabular-nums}.axe line,.axe path{stroke:var(--filet)}
.grille line{stroke:var(--filet);stroke-opacity:.6}.grille path{display:none}
.leg{display:flex;gap:18px;flex-wrap:wrap;font-size:14px;color:var(--encre-2);margin:6px 0}.leg i{display:inline-block;width:14px;height:3px;vertical-align:middle;margin-right:6px;border-radius:2px}
.leg i.pt{height:0;border-top:2px dashed var(--gris);background:none}
.bulle{position:absolute;pointer-events:none;background:#fffdf8;border:1px solid var(--filet);border-radius:6px;padding:8px 10px;font-size:13px;line-height:1.45;
box-shadow:0 4px 14px rgba(0,0,0,.08);opacity:0;transition:opacity .12s;white-space:nowrap;z-index:5}.bulle b{font-variant-numeric:tabular-nums}
.multi{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:26px}.multi h3{font:600 17px/1.3 var(--sans);margin:0 0 2px}
.multi .s{font-size:13.5px;color:var(--encre-2);min-height:62px;line-height:1.45}
details{margin-top:56px;border-top:1px solid var(--filet);padding-top:14px}summary{cursor:pointer;font-weight:600}
table{border-collapse:collapse;font-size:14px;margin-top:12px;font-variant-numeric:tabular-nums}th,td{padding:4px 12px 4px 0;text-align:right;border-bottom:1px solid var(--filet)}th{color:var(--encre-2);font-weight:600}td:first-child,th:first-child{text-align:left}
.src{font-size:13px;color:var(--encre-3);margin-top:48px}
@media (max-width:640px){h1{font-size:34px}main{padding:36px 16px 60px}}
</style></head><body><main>
<div class="txt">
<div class="sur">28 millions de vies · module jumeaux</div>
<h1>Nés le même jour, morts à quelques années d'écart</h1>
<p class="chapo">Dans le fichier des personnes décédées, deux fiches au même nom de naissance, nées le même jour dans la même commune, sous des prénoms différents : ce sont presque toujours des jumeaux. Le nom de naissance permet de retrouver aussi les jumelles mariées.</p>
</div>
<div class="tuiles" id="tuiles"></div>

<div class="txt"><h2>Combien de jumeaux, génération après génération&nbsp;?</h2>
<p id="t1"></p></div>
<div class="leg"><span><i style="background:var(--chaud)"></i>jumeaux retrouvés, pour 1 000 personnes du fichier</span><span><i class="pt"></i>avant retrait des homonymes fortuits</span></div>
<div class="graphe" id="g1"></div>
<p class="m" id="n1"></p>

<div class="txt"><h2>Vrais et faux jumeaux</h2>
<p>Les faux jumeaux sont garçon-fille une fois sur deux, les vrais jumeaux toujours de même sexe. D'où la règle de Weinberg : <b>faux jumeaux ≈ 2 × paires mixtes</b>, <b>vrais jumeaux ≈ paires de même sexe − paires mixtes</b>. Une estimation, pas un comptage.</p></div>
<div class="leg"><span><i style="background:var(--froid)"></i>vrais jumeaux (monozygotes)</span><span><i style="background:var(--chaud)"></i>faux jumeaux (dizygotes)</span></div>
<div class="graphe" id="g2"></div>
<p class="m" id="n2"></p>

<div class="txt"><h2>Combien de temps survit-on à son jumeau&nbsp;?</h2>
<p id="t3"></p></div>
<div class="leg"><span><i style="background:var(--chaud)"></i>jumeaux</span><span><i class="pt"></i>deux personnes tirées au hasard, même année de naissance et mêmes sexes</span></div>
<div class="multi" id="g3"></div>
<p class="m" id="n3"></p>

<details><summary>Méthode et limites</summary><div class="txt">
<p><b>Détection.</b> Même nom de naissance (lettres seules : L'HOMME = LHOMME), même date de naissance complète, même commune de naissance (code 2026, arrondissements regroupés), personnes nées en France. Les prénoms doivent différer.</p>
<p><b>Doublons.</b> La même personne enregistrée deux fois, prénoms écrits autrement : on considère comme doublon une paire dont les deux décès tombent le même jour dans la même commune ou avec des prénoms voisins (l'un contient l'autre, ou une ou deux lettres d'écart), ou à moins d'un mois dans la même commune avec des prénoms voisins. Des jumeaux morts le même jour au même endroit sont donc écartés. Les groupes où deux fiches ont exactement les mêmes prénoms sont écartés, et ceux de quatre personnes ou plus aussi (homonymes probables). Les triplés sont comptés à part.</p>
<p><b>Homonymes fortuits.</b> Deux enfants sans lien, de même nom, peuvent naître le même jour dans une grande ville. On compte les paires de même nom et même commune nées à <span id="dec"></span> jours d'écart, ce qui est impossible pour des frères et sœurs ; leur moyenne estime ces coïncidences, qu'on retire.</p>
<p><b>Survie.</b> Le fichier commence en 1970 : une paire n'est visible que si les deux jumeaux étaient encore en vie en 1970. Pour les générations anciennes, cela exclut les nombreux jumeaux morts en bas âge, si bien que le taux mesuré est bien inférieur au taux de gémellité à la naissance ; pour les générations récentes, il faut au contraire que les deux soient déjà morts, ce qui sélectionne les décès précoces (zone grisée). Les décès à l'étranger manquent, et les jumeaux nés de part et d'autre de minuit ne sont pas retrouvés.</p>
<p><b>Écarts de décès.</b> Le témoin associe chaque jumeau à une personne tirée au hasard dans le fichier, de même année de naissance et du même sexe que son jumeau (<span id="tir"></span> tirages). Les deux subissent ainsi la même fenêtre 1970-2025.</p>
</div>
<div id="tab"></div></details>
<p class="src">Source : INSEE, fichier des personnes décédées 1970-2025. Traitement : projet Migrations de vie (M4_jumeaux.py).</p>
</main>
<div class="bulle" id="bulle"></div>
<script>/*D3*/</script>
<script>
const D=/*DATA*/null;
const fr=d3.formatLocale({decimal:",",thousands:" ",grouping:[3]});
const f0=fr.format(",.0f"),f1=fr.format(",.1f"),f2=fr.format(",.2f"),pc=v=>f0(100*v)+"\u202f%";
const C={chaud:"#d2552a",froid:"#2c5d88",gris:"#8a8478",encre:"#1d1b18",filet:"#d8cfc0"};
const bulle=document.getElementById("bulle");
function montre(ev,html){bulle.innerHTML=html;bulle.style.opacity=1;const w=bulle.offsetWidth,x=ev.pageX+14,y=ev.pageY-10;
 bulle.style.left=(x+w>window.scrollX+innerWidth-8?ev.pageX-w-14:x)+"px";bulle.style.top=y+"px";}
function cache(){bulle.style.opacity=0}
const P=D.p,T=D.tot;
document.getElementById("dec").textContent=P.decalages.join(", ");document.getElementById("tir").textContent=P.tirages;
// tuiles
const sH=D.stats.HH_jumeaux,sF=D.stats.FF_jumeaux,sX=D.stats.HF_jumeaux,rX=D.stats.HF_hasard;
const tous=["HH","FF","HF"].map(t=>D.stats[t+"_jumeaux"]).filter(Boolean),alea=["HH","FF","HF"].map(t=>D.stats[t+"_hasard"]).filter(Boolean);
const moy=(a,k)=>d3.sum(a,s=>s[k]*s.paires)/d3.sum(a,s=>s.paires);
const tuiles=[[f0(T.corr),`paires de jumeaux nées en ${P.nes_de}-${P.fiable_a}, les deux morts après 1970`],
 [f1(1000*2*T.corr/T.personnes)+" ‰",`des personnes nées en ${P.nes_de}-${P.fiable_a} ont leur jumeau dans le fichier`]];
if(tous.length){tuiles.push([f1(moy(tous,"mediane"))+" ans",`écart médian entre les deux décès (${f1(moy(alea,"mediane"))} ans pour deux inconnus)`]);}
if(sX&&rX){tuiles.push([pc(sX.soeur_survit),`des sœurs survivent à leur frère jumeau (${pc(rX.soeur_survit)} au hasard)`]);}
d3.select("#tuiles").selectAll("div").data(tuiles).join("div").attr("class","tuile").html(d=>`<b>${d[0]}</b><span>${d[1]}</span>`);
document.getElementById("t1").innerHTML=`Pour 1 000 personnes nées une année donnée et mortes après 1970, combien ont leur jumeau dans le fichier ? Sur les générations ${P.nes_de}-${P.fiable_a}, on trouve <b>${f0(T.paires)}</b> paires, dont environ <b>${f0(T.hom)}</b> homonymes fortuits retirés, et <b>${f0(T.triples)}</b> triplés.`;
document.getElementById("n1").textContent=`Zone grisée : générations nées après ${P.fiable_a}, pour lesquelles les deux jumeaux doivent déjà être morts : le taux y est biaisé. Années de moins de 10 paires masquées.`;

function cadre(sel,h,ml=44){const el=document.querySelector(sel),W=el.clientWidth,m={t:12,r:14,b:30,l:ml};
 const svg=d3.select(el).append("svg").attr("viewBox",`0 0 ${W} ${h}`).attr("height",h);return {svg,W,h,m,iw:W-m.l-m.r,ih:h-m.t-m.b,g:svg.append("g").attr("transform",`translate(${m.l},${m.t})`)};}

// 1. taux annuel
(function(){const A=D.annuel;if(!A.length)return;const c=cadre("#g1",340);
 const x=d3.scaleLinear().domain(d3.extent(A,d=>d.a)).range([0,c.iw]),y=d3.scaleLinear().domain([0,d3.max(A,d=>Math.max(d.t,d.b))*1.1]).nice().range([c.ih,0]);
 const xf=x(Math.min(P.fiable_a+.5,x.domain()[1]));
 c.g.append("rect").attr("x",xf).attr("width",Math.max(0,c.iw-xf)).attr("height",c.ih).attr("fill","#e7dfd1").attr("opacity",.6);
 c.g.append("g").attr("class","grille").call(d3.axisLeft(y).ticks(5).tickSize(-c.iw).tickFormat(""));
 c.g.append("g").attr("class","axe").call(d3.axisLeft(y).ticks(5).tickSize(0).tickPadding(8).tickFormat(f1)).select(".domain").remove();
 c.g.append("g").attr("class","axe").attr("transform",`translate(0,${c.ih})`).call(d3.axisBottom(x).ticks(8).tickFormat(d3.format("d")));
 const l=k=>d3.line().defined(d=>d[k]!=null).x(d=>x(d.a)).y(d=>y(d[k]));
 c.g.append("path").datum(A).attr("d",l("b")).attr("fill","none").attr("stroke",C.gris).attr("stroke-width",1.5).attr("stroke-dasharray","4 3");
 c.g.append("path").datum(A).attr("d",l("t")).attr("fill","none").attr("stroke",C.chaud).attr("stroke-width",2);
 const fa=A.filter(d=>d.f);
 const pt=c.g.append("circle").attr("r",4.5).attr("fill",C.chaud).attr("stroke","#f6f1e8").attr("stroke-width",2).style("display","none");
 const vl=c.g.append("line").attr("y1",0).attr("y2",c.ih).attr("stroke",C.encre).attr("stroke-opacity",.25).style("display","none");
 c.svg.append("rect").attr("x",c.m.l).attr("y",c.m.t).attr("width",c.iw).attr("height",c.ih).attr("fill","transparent")
  .on("pointermove",ev=>{const [mx]=d3.pointer(ev,c.g.node()),a=Math.round(x.invert(mx)),d=A.find(v=>v.a===a);if(!d){cache();return}
   pt.style("display",null).attr("cx",x(d.a)).attr("cy",y(d.t));vl.style("display",null).attr("x1",x(d.a)).attr("x2",x(d.a));
   montre(ev,`<b>Nés en ${d.a}</b>${d.f?"":" <span style='color:#978f83'>(biaisé)</span>"}<br><b>${f2(d.t)} ‰</b> sont jumeaux<br>${f0(d.p)} paires, dont ≈ ${f0(d.h)} homonymes<br>${f0(d.n)} personnes du fichier`)})
  .on("pointerleave",()=>{cache();pt.style("display","none");vl.style("display","none")});
})();

// 2. vrais / faux par décennie
(function(){const A=D.dec;if(!A.length)return;const c=cadre("#g2",300);
 const x0=d3.scaleBand().domain(A.map(d=>d.d)).range([0,c.iw]).padding(.28),x1=d3.scaleBand().domain(["v","fx"]).range([0,x0.bandwidth()]).padding(.08);
 const y=d3.scaleLinear().domain([0,d3.max(A,d=>Math.max(d.v,d.fx))*1.15]).nice().range([c.ih,0]);
 c.g.append("g").attr("class","grille").call(d3.axisLeft(y).ticks(5).tickSize(-c.iw).tickFormat(""));
 c.g.append("g").attr("class","axe").call(d3.axisLeft(y).ticks(5).tickSize(0).tickPadding(8).tickFormat(f1)).select(".domain").remove();
 c.g.append("g").attr("class","axe").attr("transform",`translate(0,${c.ih})`).call(d3.axisBottom(x0).tickSize(0).tickPadding(8).tickFormat(d=>x0.bandwidth()>56?d+"-"+(d+9):"’"+String(d).slice(2)));
 const bar=(x,y0,w,h)=>{const r=Math.min(4,w/2,h);return `M${x},${y0}v${-(h-r)}q0,${-r} ${r},${-r}h${w-2*r}q${r},0 ${r},${r}v${h-r}z`};
 const g=c.g.selectAll("g.d").data(A).join("g").attr("transform",d=>`translate(${x0(d.d)},0)`).attr("opacity",d=>d.f?1:.38);
 g.selectAll("path").data(d=>[["v",d.v,d],["fx",d.fx,d]]).join("path").attr("fill",k=>k[0]==="v"?C.froid:C.chaud)
  .attr("d",k=>bar(x1(k[0]),c.ih,x1.bandwidth(),Math.max(0,c.ih-y(k[1]))))
  .on("pointermove",(ev,k)=>{const d=k[2];montre(ev,`<b>Nés en ${d.d}-${d.d+9}</b>${d.f?"":" (biaisé)"}<br>vrais jumeaux ${f1(d.v)} ‰ · faux ${f1(d.fx)} ‰<br>${d.pv==null?"":"part des vrais jumeaux : "+pc(d.pv)+"<br>"}${f0(d.p)} paires`)}).on("pointerleave",cache);
 const fa=A.filter(d=>d.f&&d.pv!=null);
 if(fa.length)document.getElementById("n2").textContent=`Part estimée des vrais jumeaux parmi les paires retrouvées : de ${pc(d3.min(fa,d=>d.pv))} à ${pc(d3.max(fa,d=>d.pv))} selon la décennie (générations ${P.nes_de}-${P.fiable_a}). Décennies pâles : biaisées.`;
})();

// 3. écarts
(function(){const H=D.hist,S=D.stats;
 document.getElementById("t3").innerHTML=`Pour les jumeaux nés entre ${P.ecart_de} et ${P.ecart_a}, écart entre les deux dates de décès, en années. Chaque courbe donne la part des paires par tranche d'un an ; la courbe pointillée, ce qu'on attendrait de deux inconnus de la même génération.`;
 const tt=["HH","FF","HF"].filter(t=>H[t]&&H[t].jumeaux),boxes={};
 for(const t of tt)boxes[t]=d3.select("#g3").append("div");
 for(const t of tt){const j=S[t+"_jumeaux"],h=S[t+"_hasard"];
  const box=boxes[t];box.append("h3").text(D.types[t]);
  box.append("div").attr("class","s").html(`${f0(j.paires)} paires · écart médian <b>${f1(j.mediane)} ans</b> (${f1(h.mediane)} au hasard) · ${pc(j.moins_1an)} à moins d'un an (${pc(h.moins_1an)})`
   +(j.meme_jour!=null?` · ${f0(j.meme_jour)} le même jour`:"")+(t==="HF"?` · la sœur survit dans ${pc(j.soeur_survit)} des cas (${pc(h.soeur_survit)})`:""));
  const id="g3"+t;box.append("div").attr("class","graphe").attr("id",id);
  const c=cadre("#"+id,220,38),n=H[t].jumeaux.length,mx=d3.max(tt,u=>d3.max([...H[u].jumeaux,...(H[u].hasard||[])]));
  const x=d3.scaleLinear().domain([0,n]).range([0,c.iw]),y=d3.scaleLinear().domain([0,mx*1.1]).nice().range([c.ih,0]);
  c.g.append("g").attr("class","grille").call(d3.axisLeft(y).ticks(4).tickSize(-c.iw).tickFormat(""));
  c.g.append("g").attr("class","axe").call(d3.axisLeft(y).ticks(4).tickSize(0).tickPadding(6).tickFormat(v=>f0(v)+" %")).select(".domain").remove();
  c.g.append("g").attr("class","axe").attr("transform",`translate(0,${c.ih})`).call(d3.axisBottom(x).ticks(5).tickFormat(v=>v+(v===n?"+":"")+" an"+(v>1?"s":"")));
  const ln=a=>d3.line().x((v,i)=>x(i+.5)).y(v=>y(v)).curve(d3.curveMonotoneX)(a);
  if(H[t].hasard)c.g.append("path").attr("d",ln(H[t].hasard)).attr("fill","none").attr("stroke",C.gris).attr("stroke-width",1.5).attr("stroke-dasharray","4 3");
  c.g.append("path").attr("d",ln(H[t].jumeaux)).attr("fill","none").attr("stroke",C.chaud).attr("stroke-width",2);
  const pt=c.g.append("circle").attr("r",4.5).attr("fill",C.chaud).attr("stroke","#f6f1e8").attr("stroke-width",2).style("display","none");
  c.svg.append("rect").attr("x",c.m.l).attr("y",c.m.t).attr("width",c.iw).attr("height",c.ih).attr("fill","transparent")
   .on("pointermove",ev=>{const [m]=d3.pointer(ev,c.g.node()),i=Math.max(0,Math.min(n-1,Math.floor(x.invert(m))));
    pt.style("display",null).attr("cx",x(i+.5)).attr("cy",y(H[t].jumeaux[i]));
    montre(ev,`<b>${i===n-1?i+" ans et plus":i+" à "+(i+1)+" an"+(i?"s":"")}</b><br>jumeaux ${f1(H[t].jumeaux[i])} %<br>au hasard ${H[t].hasard?f1(H[t].hasard[i]):"–"} %`)})
   .on("pointerleave",()=>{cache();pt.style("display","none")});
 }
 document.getElementById("n3").textContent=`Écarts plafonnés à ${P.ecart_max} ans (dernière tranche). Les jumeaux et le témoin sont soumis à la même fenêtre d'observation (morts entre 1970 et 2025).`;
})();

// tableau
(function(){const t=d3.select("#tab").append("table"),A=D.dec;
 t.append("tr").html("<th>Naissances</th><th>Paires</th><th>Jumeaux ‰</th><th>Vrais ‰</th><th>Faux ‰</th><th>Part des vrais</th>");
 t.selectAll("tr.l").data(A).join("tr").attr("class","l").html(d=>`<td>${d.d}-${d.d+9}${d.f?"":" (biaisé)"}</td><td>${f0(d.p)}</td><td>${f2(d.t)}</td><td>${f2(d.v)}</td><td>${f2(d.fx)}</td><td>${d.pv==null?"–":pc(d.pv)}</td>`);
})();
</script></body></html>"""

if __name__ == "__main__":
    main()
