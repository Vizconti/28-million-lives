#!/usr/bin/env python3
"""M2. Prénoms et mortalité, à génération égale (dans l'esprit de Baptiste Coulmont).

La question : sur 100 garçons nés en 1945-1950 et prénommés Jacky, combien sont morts entre
27 et 59 ans ? Et sur 100 Philippe de la même génération ?

Dénominateur : le fichier des prénoms de l'INSEE (naissances par prénom, sexe, année et
département depuis 1900). Numérateur : les décès du fichier INSEE, 1972-2025.

Pour chaque cohorte, on fixe un intervalle d'âge [a1, X[ observé pour toute la cohorte :
a1 = premier âge vu en 1972 pour les plus vieux de la cohorte (avant 1972, le fichier des
décès est vide), X = âge fixé dans config.toml (`ages_avant`), vu jusqu'en 2025 pour les plus
jeunes. Pour chaque prénom :

  N        = naissances du prénom dans la cohorte
  O        = décès entre a1 et X ans de ces personnes ; part observée = O / N
  E        = décès attendus = somme, sur les cases (année de naissance × département), des
             naissances du prénom × taux de la case tous prénoms confondus ; part attendue = E / N
  SMR      = O / E (1,30 = 30 % de décès en plus que sa génération dans son département)

Comparer à l'intérieur d'une année de naissance règle le biais « Kevin meurt jeune ».

Prénoms composés : les deux fichiers ne les écrivent pas de la même façon (le fichier des décès
compte plus de Jean-Marie qu'il n'en est né). On ramène donc chaque prénom à son premier
élément, des deux côtés : « Jean » regroupe Jean, Jean-Pierre, Jean-Claude…

Champ : nés en France métropolitaine (Île-de-France regroupée, Corse = 20, comme le
fichier des prénoms qui ne distingue pas 2A/2B), sexe connu.

  py -3.12 src/M2_prenoms.py
  py -3.12 src/M2_prenoms.py --top 20 --suivis KEVIN,DYLAN,CHARLES,JACKY
Entrées : data/base/deces_n.parquet ; data/ref/prenoms-2024-dpt_csv.zip (téléchargé si absent)
Sortie  : sorties/M2_prenoms/M2_prenoms.html, M2_prenoms.csv, M2_cohorte_*.png
"""
import argparse
import glob
import importlib
import os
import sys
import zipfile

from commun import config, chemin, connexion, sql_path, exiger, Chrono

URL_PRENOMS = "https://www.insee.fr/fr/statistiques/fichier/8894961/prenoms-2024-dpt_csv.zip"
PAGE_PRENOMS = "https://www.insee.fr/fr/statistiques/8894961"
ZIP_PRENOMS = "prenoms-2024-dpt_csv.zip"

DEFAUT = dict(
    cohortes=[[1920, 1929], [1935, 1944], [1945, 1950], [1955, 1964], [1975, 1989]],
    ages_avant=[75, 70, 60, 60, 35],      # X : « morts avant X ans », par cohorte
    seuils=[500, 500, 300, 300, 200],     # décès minimum entre a1 et X, par prénom et sexe
    naissances_min=2000,                  # naissances minimum du prénom dans la cohorte
    top=15,
    nuages=[[1945, 1955, 60], [1975, 1985, 40]],   # nuages façon Coulmont : nés lo-hi, morts avant X ans
    nuage_naissances_min=3000,            # prénoms affichés dans le nuage
    annee_deces_min=1972, annee_deces_max=2025,
    suivis=["JACKY", "PHILIPPE", "CHARLES", "KEVIN", "DYLAN", "THIERRY", "PASCAL", "FRANCK",
            "NATHALIE", "SANDRINE", "JESSICA", "ODILE"],
)

# normalisation commune aux deux fichiers : majuscules, sans accents, puis premier élément
# du prénom (avant tiret ou espace) : Jean-Pierre -> JEAN
NORM = ("split_part(split_part(trim(regexp_replace(upper(strip_accents(trim({x}))), '[^A-Z'' -]', '', 'g')),"
        " '-', 1), ' ', 1)")
# département de naissance : Île-de-France regroupée (la Seine et la Seine-et-Oise d'avant
# 1968 ne se recoupent pas d'un fichier à l'autre), Corse = 20 ; métropole seulement
DEP = """CASE WHEN {d} IN ('75','77','78','91','92','93','94','95') THEN 'IDF'
              WHEN {d} IN ('2A','2B','20') THEN '20' ELSE {d} END"""


def params():
    cfg = config()
    p = dict(DEFAUT, **cfg.get("m2", {}))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--top", type=int, default=p["top"], help="prénoms affichés en haut et en bas")
    ap.add_argument("--seuil", type=int, help="décès minimum (remplace les seuils par cohorte)")
    ap.add_argument("--suivis", help="prénoms suivis, séparés par des virgules")
    a = ap.parse_args()
    p["top"] = a.top
    if a.seuil:
        p["seuils"] = [a.seuil] * len(p["cohortes"])
    if a.suivis:
        p["suivis"] = [s.strip().upper() for s in a.suivis.split(",") if s.strip()]
    if not len(p["seuils"]) == len(p["ages_avant"]) == len(p["cohortes"]):
        sys.exit("config [m2] : autant de seuils et d'ages_avant que de cohortes")
    p["suivis"] = [s.split("-")[0] for s in p["suivis"]]
    p["ages"] = []
    for (lo, hi), x in zip(p["cohortes"], p["ages_avant"]):
        a1 = max(1, p["annee_deces_min"] + 1 - lo)
        xmax = p["annee_deces_max"] - hi
        if x > xmax:
            print(f"  nés {lo}-{hi} : « avant {x} ans » ramené à {xmax} (les plus jeunes ont {xmax} ans en "
                  f"{p['annee_deces_max']})")
            x = xmax
        if x <= a1:
            sys.exit(f"nés {lo}-{hi} : intervalle d'âge vide ({a1} à {x})")
        p["ages"].append((a1, x))
    # la cohorte du nuage est calculée même si elle n'est pas dans la liste (sans page dédiée)
    p["n_affiches"] = len(p["cohortes"])
    if "nuage" in p:                      # ancienne forme : un seul nuage
        p["nuages"] = [p["nuage"]]
    p["nuages_calc"] = []
    for lo, hi, x in p["nuages"]:
        a1 = max(1, p["annee_deces_min"] + 1 - lo)
        x = min(x, p["annee_deces_max"] - hi)
        cles = [list(c) for c in p["cohortes"]]
        if [lo, hi] in cles and p["ages"][cles.index([lo, hi])] != (a1, x):
            sys.exit(f"config [m2] : nuage {lo}-{hi} avant {x} ans, mais la cohorte {lo}-{hi} a ages_avant = "
                     f"{p['ages'][cles.index([lo, hi])][1]} : change l'un des deux")
        if [lo, hi] not in cles:
            p["cohortes"] = list(p["cohortes"]) + [[lo, hi]]
            p["ages"].append((a1, x))
            p["seuils"] = list(p["seuils"]) + [0]
        p["nuages_calc"].append((lo, hi, a1, x))
    return cfg, p


def joli(prenom):
    return "-".join(" ".join(w.capitalize() for w in part.split(" ")) for part in prenom.split("-"))


def lib_cohorte(lo, hi):
    return f"nés {lo}-{hi}"


def fichier_prenoms(cfg):
    """Rend le chemin du CSV départemental des prénoms (extrait du zip), en le téléchargeant si besoin."""
    ref = chemin(cfg, "ref")
    csv = glob.glob(os.path.join(ref, "prenoms", "*.csv"))
    if csv:
        return csv[0]
    z = os.path.join(ref, ZIP_PRENOMS)
    if not os.path.exists(z):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        importlib.import_module("00_telechargement").get(URL_PRENOMS, z)
    if not os.path.exists(z):
        print(f"Fichier des prénoms introuvable : M2 non calculé. Télécharge « Fichier par département de "
              f"naissance » sur\n  {PAGE_PRENOMS}\n  ({URL_PRENOMS})\net pose-le ici : {z}")
        sys.exit(0)   # ne bloque pas run_all.py
    with zipfile.ZipFile(z) as zf:
        noms = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not noms:
            sys.exit(f"{z} ne contient pas de CSV")
        zf.extract(noms[0], os.path.join(ref, "prenoms"))
        return os.path.join(ref, "prenoms", noms[0])


def charger_naissances(con, csv):
    """Table nais(sexe, annee, dep, prenom, n). prenom = '_RARES' pour les prénoms rares
    (comptés dans les totaux, pas analysés). Accepte l'ancien format (preusuel, annais, nombre)
    et le nouveau (PRENOM, PERIODE, VALEUR)."""
    con.execute(f"""CREATE OR REPLACE TEMP VIEW _p AS SELECT * FROM read_csv('{sql_path(csv)}',
                    all_varchar=true, header=true, auto_detect=true)""")
    cols = {c.lower(): c for c in con.execute("SELECT * FROM _p LIMIT 0").df().columns}

    def col(*noms):
        for n in noms:
            if n in cols:
                return f'"{cols[n]}"'
        sys.exit(f"Colonne {noms} absente du fichier des prénoms ({list(cols)})")
    sexe, pre, an = col("sexe"), col("prenom", "preusuel"), col("periode", "annais", "annee")
    dpt, val = col("dpt", "dep", "departement"), col("valeur", "nombre")
    d = f"lpad(trim({dpt}), 2, '0')"
    con.execute(f"""CREATE OR REPLACE TEMP TABLE nais AS
        SELECT try_cast({sexe} AS TINYINT) AS sexe, try_cast({an} AS SMALLINT) AS annee,
               {DEP.format(d=d)} AS dep,
               CASE WHEN starts_with(trim({pre}), '_') THEN '_RARES' ELSE {NORM.format(x=pre)} END AS prenom,
               sum(try_cast(replace({val}, ' ', '') AS DOUBLE)) AS n
        FROM _p
        WHERE try_cast({an} AS SMALLINT) IS NOT NULL AND length({d}) = 2 AND {d} <> 'XX'
          AND try_cast({sexe} AS TINYINT) IN (1, 2)
        GROUP BY ALL HAVING n > 0""")
    r = con.execute("SELECT count(*), sum(n), min(annee), max(annee) FROM nais").fetchone()
    print(f"Fichier des prénoms : {r[0]:,} cases, {r[1]:,.0f} naissances, {r[2]}-{r[3]} ({os.path.basename(csv)})")


def main():
    import numpy as np
    import pandas as pd
    cfg, p = params()
    src = os.path.join(cfg["chemins"]["base"], "deces_n.parquet")
    exiger(src, "src/20_normalisation.py")
    out = chemin(cfg, "sorties", "M2_prenoms")
    con = connexion(cfg)
    ch = Chrono("M2 : prénoms et mortalité")

    charger_naissances(con, fichier_prenoms(cfg))
    amin = min(c[0] for c in p["cohortes"])
    amax = max(c[1] for c in p["cohortes"])
    ordre = [lib_cohorte(lo, hi) for lo, hi in p["cohortes"]]
    # une ligne par (cohorte, année) : une année peut appartenir à deux cohortes qui se chevauchent
    coh = pd.DataFrame([(lib_cohorte(lo, hi), y, a1, x) for (lo, hi), (a1, x) in zip(p["cohortes"], p["ages"])
                        for y in range(lo, hi + 1)], columns=["cohorte", "annee", "a1", "x"])
    con.register("_coh", coh)
    con.execute("CREATE OR REPLACE TEMP TABLE coh AS SELECT * FROM _coh")
    # décès de l'intervalle [a1, X[ de chaque cohorte
    con.execute(f"""CREATE OR REPLACE TEMP TABLE d AS
        SELECT c.cohorte, x.sexe::TINYINT AS sexe, x.annee_naiss AS annee, {DEP.format(d='x.dep_naiss')} AS dep,
               {NORM.format(x='x.prenom1')} AS prenom, x.age_deces AS age
        FROM read_parquet('{sql_path(src)}') x
        JOIN coh c ON c.annee = x.annee_naiss AND x.age_deces >= c.a1 AND x.age_deces < c.x
        WHERE NOT coalesce(x.ne_etranger, true) AND x.sexe IN (1, 2)
          AND length(x.dep_naiss) = 2
          AND x.annee_deces BETWEEN {p['annee_deces_min']} AND {p['annee_deces_max']}""")
    n = con.execute("SELECT count(*) FROM d").fetchone()[0]
    print(f"Champ : {n:,} décès dans les intervalles d'âge (nés en métropole, cohortes {amin}-{amax})")
    if not n:
        raise SystemExit("Champ vide : vérifie deces_n.parquet.")

    # taux de chaque case (cohorte × sexe × année × département), tous prénoms : décès / naissances
    con.execute("""CREATE OR REPLACE TEMP TABLE taux AS
        WITH dd AS (SELECT cohorte, sexe, annee, dep, count(*) AS deces FROM d GROUP BY ALL),
             nn AS (SELECT c.cohorte, n.sexe, n.annee, n.dep, sum(n.n) AS naiss
                    FROM nais n JOIN coh c USING (annee) GROUP BY ALL)
        SELECT nn.*, coalesce(dd.deces, 0) AS deces, coalesce(dd.deces, 0) / nn.naiss AS t
        FROM nn LEFT JOIN dd USING (cohorte, sexe, annee, dep)""")
    perdus = con.execute("""SELECT count(*) FROM d LEFT JOIN taux USING (cohorte, sexe, annee, dep)
                            WHERE taux.t IS NULL""").fetchone()[0]
    if perdus:
        print(f"  {perdus:,} décès dans des cases sans naissances du fichier des prénoms (ignorés)")
    gen = con.execute("""SELECT cohorte, sexe, sum(deces) / sum(naiss) AS part_generation
                         FROM taux GROUP BY ALL""").df()

    res = con.execute("""
        WITH obs AS (
            SELECT d.cohorte, d.sexe, d.prenom, count(*) AS deces, median(d.age) AS age_median
            FROM d JOIN taux USING (cohorte, sexe, annee, dep)
            GROUP BY ALL),
        att AS (
            SELECT t.cohorte, n.sexe, n.prenom, sum(n.n) AS naissances, sum(n.n * t.t) AS attendus
            FROM nais n JOIN taux t USING (sexe, annee, dep)
            WHERE n.prenom <> '_RARES'
            GROUP BY ALL)
        SELECT att.*, coalesce(obs.deces, 0) AS deces, obs.age_median
        FROM att LEFT JOIN obs USING (cohorte, sexe, prenom)""").df()
    res = res.merge(gen, on=["cohorte", "sexe"], how="left")
    res["part_observee"] = res.deces / res.naissances
    res["part_attendue"] = res.attendus / res.naissances
    res["smr"] = res.deces / res.attendus
    o = res.deces.clip(lower=1)
    res["smr_bas"] = res.smr * np.exp(-1.96 / np.sqrt(o))
    res["smr_haut"] = res.smr * np.exp(1.96 / np.sqrt(o))
    ages = dict(zip(ordre, p["ages"]))
    res["age_de"] = res.cohorte.map(lambda c: ages[c][0])
    res["age_avant"] = res.cohorte.map(lambda c: ages[c][1])
    seuil = dict(zip(ordre, p["seuils"]))
    res["retenu"] = ((res.deces >= res.cohorte.map(seuil)) & (res.naissances >= p["naissances_min"])
                     & res.smr.notna() & (res.prenom.str.len() > 1))
    res["sexe_lib"] = res.sexe.map({1: "Hommes", 2: "Femmes"})
    res["cohorte"] = pd.Categorical(res.cohorte, ordre, ordered=True)
    res = res.sort_values(["cohorte", "sexe", "smr"], ascending=[True, True, False])

    # export : seuil de diffusion appliqué
    sd = cfg["analyse"].get("seuil_diffusion", 10)
    cols = ["cohorte", "sexe_lib", "prenom", "age_de", "age_avant", "naissances", "deces", "part_observee",
            "attendus", "part_attendue", "part_generation", "smr", "smr_bas", "smr_haut", "age_median", "retenu"]
    exp = res[(res.deces >= sd) & (res.naissances >= sd)][cols].round(4)
    exp.to_csv(os.path.join(out, "M2_prenoms.csv"), index=False)
    print(f"\n{int(res.retenu.sum())} couples prénom × cohorte × sexe au-dessus des seuils")

    ret = res[res.retenu]
    for c in ordre[:p["n_affiches"]]:
        a1, x = ages[c]
        for s in ("Hommes", "Femmes"):
            z = ret[(ret.cohorte == c) & (ret.sexe_lib == s)]
            if len(z):
                h, b = z.iloc[0], z.iloc[-1]
                print(f"  {c}, {s}, morts entre {a1} et {x - 1} ans ({len(z)} prénoms, génération "
                      f"{100 * h.part_generation:.1f} %) : {joli(h.prenom)} {100 * h.part_observee:.1f} % "
                      f"(SMR {h.smr:.2f}), {joli(b.prenom)} {100 * b.part_observee:.1f} % (SMR {b.smr:.2f})")
    graphe(res, ordre, p, ages, os.path.join(out, "M2_prenoms.html"))
    ch.fin()


# ------------------------------------------------------------------ graphiques

TICKS_SMR = [0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4]
BLEU, ORANGE, GRIS, TXT, TXT2 = "#257de0", "#f47230", "#9a9a9a", "#191919", "#666"
ROSE = "#e0457b"
TICKS_N = [1000, 2000, 3000, 5000, 10000, 20000, 30000, 50000, 100000, 200000, 300000, 500000]


def nb(v):
    return f"{v:,.0f}".replace(",", " ")


def dec(v, d=2):
    return f"{v:.{d}f}".replace(".", ",")


def selection(x, top):
    """Les `top` SMR les plus hauts et les `top` plus bas (tout si moins de 2 × top)."""
    import pandas as pd
    x = x.sort_values("smr", ascending=False)
    if len(x) > 2 * top:
        x = pd.concat([x.head(top), x.tail(top)])
    return x.sort_values("smr")


def fig_cohorte(res, c, top, a1, x):
    """Sur 100 naissances de chaque prénom, combien de morts entre a1 et x ans : observé (point
    coloré) et attendu d'après sa génération et son département (cercle gris). Hommes | Femmes."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    parts = [(s, selection(res[(res.cohorte == c) & (res.sexe_lib == s) & res.retenu], top))
             for s in ("Hommes", "Femmes")]
    if not any(len(z) for _, z in parts):
        return None
    lignes = max(len(z) for _, z in parts)
    hauteur = 260 + 21 * max(lignes, 4)
    titres = [f"<b>{s}</b> <span style='color:{TXT2}'>(toute la génération : "
              f"{dec(100 * z.part_generation.iloc[0], 1)} %)</span>" if len(z) else s for s, z in parts]
    f = make_subplots(rows=1, cols=2, horizontal_spacing=0.17, subplot_titles=titres)
    for j, (s, z) in enumerate(parts, start=1):
        if not len(z):
            continue
        y = [f"{joli(v)} <span style='color:{TXT2}'>×{dec(m)}</span>" for v, m in zip(z.prenom, z.smr)]
        po, pa = 100 * z.part_observee, 100 * z.part_attendue
        coul = [ORANGE if m > 1 else BLEU for m in z.smr]
        cd = [[joli(r.prenom), nb(r.naissances), nb(r.deces), dec(100 * r.part_observee, 1),
               dec(100 * r.part_attendue, 1), dec(r.smr), dec(r.smr_bas), dec(r.smr_haut)] for r in z.itertuples()]
        hov = (f"<b>%{{customdata[0]}}</b><br>%{{customdata[1]}} naissances, %{{customdata[2]}} morts entre "
               f"{a1} et {x - 1} ans<br>soit <b>%{{customdata[3]}} %</b> ; attendu d'après sa génération et son "
               "département : %{customdata[4]} %<br>rapport (SMR) %{customdata[5]} "
               "[%{customdata[6]} ; %{customdata[7]}]<extra></extra>")
        for k in range(len(z)):   # trait attendu -> observé
            f.add_trace(go.Scatter(x=[pa.iloc[k], po.iloc[k]], y=[y[k], y[k]], mode="lines", showlegend=False,
                                   hoverinfo="skip", line=dict(color="#d0d0d0", width=2)), row=1, col=j)
        f.add_trace(go.Scatter(x=pa, y=y, mode="markers", name="attendu (sa génération, son département)",
                               marker=dict(symbol="circle-open", color=GRIS, size=9, line=dict(width=1.5)),
                               customdata=cd, hovertemplate=hov, showlegend=(j == 1)), row=1, col=j)
        f.add_trace(go.Scatter(x=po, y=y, mode="markers", name="observé",
                               marker=dict(color=coul, size=10), customdata=cd, hovertemplate=hov,
                               showlegend=(j == 1)), row=1, col=j)
        g = 100 * z.part_generation.iloc[0]
        f.add_vline(x=g, line=dict(color=TXT2, width=1, dash="dot"), row=1, col=j)
        f.update_xaxes(ticksuffix=" %", showgrid=True, gridcolor="#eee", rangemode="tozero",
                       title_text=f"sur 100 naissances, morts entre {a1} et {x - 1} ans", row=1, col=j)
        f.update_yaxes(type="category", tickfont=dict(size=12), row=1, col=j)
    f.update_layout(template="simple_white", separators=", ", height=hauteur,
                    font=dict(family="system-ui, sans-serif", size=13, color=TXT),
                    margin=dict(l=150, r=30, t=150, b=110),
                    title=dict(text=f"Sur 100 bébés {c}, combien sont morts avant {x} ans ?<br>"
                                    f"<sup style='color:{TXT2}'>Morts entre {a1} et {x - 1} ans (le fichier des décès "
                                    f"commence en 1972). Les {top} prénoms qui s'écartent le plus de l'attendu, dans "
                                    "chaque sens. ×1,30 = 30 % de morts en plus que l'attendu.</sup>"),
                    legend=dict(orientation="h", x=0.5, xanchor="center", y=-110 / hauteur, yanchor="top",
                                font=dict(size=12)))
    return f


def fig_stabilite(res, ordre):
    """SMR d'une cohorte contre la suivante, pour les prénoms retenus dans les deux."""
    import numpy as np
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    paires = list(zip(ordre, ordre[1:]))
    r = res[res.retenu]
    data, titres = [], []
    for a, b in paires:
        m = r[r.cohorte == a][["sexe_lib", "prenom", "smr"]].merge(
            r[r.cohorte == b][["sexe_lib", "prenom", "smr"]], on=["sexe_lib", "prenom"], suffixes=("_a", "_b"))
        cor = np.corrcoef(np.log(m.smr_a), np.log(m.smr_b))[0, 1] if len(m) > 2 else float("nan")
        data.append(m)
        titres.append(f"{a} → {b.replace('nés ', '')}<br><sup>{len(m)} prénoms, r = {dec(cor)}</sup>")
    if not any(len(m) for m in data):
        return None
    f = make_subplots(rows=1, cols=len(paires), subplot_titles=titres, horizontal_spacing=0.06)
    for j, m in enumerate(data, start=1):
        for s, coul in (("Hommes", BLEU), ("Femmes", ORANGE)):
            x = m[m.sexe_lib == s]
            f.add_trace(go.Scatter(x=x.smr_a, y=x.smr_b, mode="markers", name=s, showlegend=(j == 1),
                                   marker=dict(color=coul, size=7, opacity=0.75), text=[joli(v) for v in x.prenom],
                                   hovertemplate="<b>%{text}</b><br>SMR %{x:.2f} puis %{y:.2f}<extra></extra>"),
                        row=1, col=j)
        if len(m):
            lo, hi = min(m.smr_a.min(), m.smr_b.min()), max(m.smr_a.max(), m.smr_b.max())
            f.add_trace(go.Scatter(x=[lo, hi], y=[lo, hi], mode="lines", showlegend=False, hoverinfo="skip",
                                   line=dict(color=GRIS, width=1, dash="dot")), row=1, col=j)
        tk = dict(type="log", tickvals=TICKS_SMR, ticktext=[dec(v) for v in TICKS_SMR])
        f.update_xaxes(**tk, title_text="SMR, cohorte la plus ancienne", row=1, col=j)
        f.update_yaxes(**tk, title_text="SMR, cohorte suivante" if j == 1 else None, row=1, col=j)
    f.update_layout(template="simple_white", separators=", ", height=470,
                    font=dict(family="system-ui, sans-serif", size=13, color=TXT), margin=dict(l=60, r=30, t=120, b=60),
                    title=dict(text="Le classement tient-il d'une génération à l'autre ?<br><sup style='color:{0}'>"
                                    "Chaque point est un prénom porté dans deux cohortes successives. Sur la diagonale : "
                                    "même mortalité relative. r = corrélation des log-SMR.</sup>".format(TXT2)),
                    legend=dict(x=0.01, y=0.99))
    return f


def fig_suivis(res, ordre, suivis):
    """SMR des prénoms suivis, cohorte par cohorte (seulement là où ils passent les seuils)."""
    import plotly.graph_objects as go
    r = res[res.retenu & res.prenom.isin(suivis)]
    if r.empty:
        return None
    f = go.Figure()
    pal = ["#257de0", "#f47230", "#2a9d8f", "#8e44ad", "#c0392b", "#7f8c8d", "#d4a017", "#1a5aa6",
           "#e76f51", "#264653", "#6a994e", "#b5179e"]
    for k, (pr, x) in enumerate(r.groupby("prenom", sort=False)):
        x = x.sort_values("cohorte")
        f.add_trace(go.Scatter(
            x=x.cohorte.astype(str), y=x.smr, mode="lines+markers", name=f"{joli(pr)} ({x.sexe_lib.iloc[0][0]})",
            line=dict(color=pal[k % len(pal)], width=2), marker=dict(size=8),
            error_y=dict(type="data", symmetric=False, array=x.smr_haut - x.smr, arrayminus=x.smr - x.smr_bas,
                         thickness=1, width=3),
            customdata=[[nb(v), nb(w)] for v, w in zip(x.naissances, x.deces)],
            hovertemplate=f"<b>{joli(pr)}</b>, %{{x}}<br>SMR %{{y:.2f}}<br>%{{customdata[0]}} naissances, "
                          "%{customdata[1]} décès<extra></extra>"))
    f.add_hline(y=1, line=dict(color=TXT2, width=1, dash="dot"))
    f.update_layout(template="simple_white", separators=", ", height=480,
                    font=dict(family="system-ui, sans-serif", size=13, color=TXT), margin=dict(l=60, r=30, t=90, b=60),
                    title=dict(text="Quelques prénoms suivis<br><sup style='color:{0}'>SMR par cohorte, intervalle "
                                    "de confiance à 95 %. Un prénom n'apparaît que dans les cohortes où il passe les "
                                    "seuils.</sup>".format(TXT2)),
                    xaxis=dict(categoryorder="array", categoryarray=ordre, title=None),
                    yaxis=dict(type="log", tickformat=".2f", title="SMR (log)", showgrid=True, gridcolor="#eee"))
    return f


def fig_nuage(res, c, a1, x, nmin):
    """À la Coulmont : abscisse = % morts avant x ans, ordonnée = naissances (log), le prénom écrit
    à la place du point, bleu garçons, rose filles."""
    import plotly.graph_objects as go
    z = res[(res.cohorte == c) & (res.naissances >= nmin) & (res.prenom.str.len() > 1)]
    if z.empty:
        return None
    f = go.Figure()
    for s, coul in (("Hommes", BLEU), ("Femmes", ROSE)):
        w = z[z.sexe_lib == s]
        if w.empty:
            continue
        g = 100 * w.part_generation.iloc[0]
        f.add_vline(x=g, line=dict(color=coul, width=1, dash="dot"), opacity=0.6)
        f.add_trace(go.Scatter(
            x=100 * w.part_observee, y=w.naissances, mode="text", text=[joli(v) for v in w.prenom],
            textfont=dict(color=coul, size=11), name=f"{'garçons' if s == 'Hommes' else 'filles'} "
                                                     f"(ensemble : {dec(g, 1)} %)",
            customdata=[[joli(r.prenom), nb(r.naissances), nb(r.deces), dec(100 * r.part_observee, 1),
                         dec(100 * r.part_attendue, 1), dec(r.smr)] for r in w.itertuples()],
            hovertemplate=f"<b>%{{customdata[0]}}</b><br>%{{customdata[1]}} naissances {c.replace('nés ', '')}<br>"
                          f"%{{customdata[2]}} morts entre {a1} et {x - 1} ans : <b>%{{customdata[3]}} %</b><br>"
                          "attendu d'après l'année et le département de naissance : %{customdata[4]} % "
                          "(rapport %{customdata[5]})<extra></extra>"))
    f.update_layout(template="simple_white", separators=", ", height=850,
                    font=dict(family="system-ui, sans-serif", size=13, color=TXT),
                    margin=dict(l=80, r=30, t=110, b=70),
                    title=dict(text=f"Prénoms et mort avant {x} ans, {c}<br><sup style='color:{TXT2}'>"
                                    f"Part des bébés de chaque prénom morts entre {a1} et {x - 1} ans (le fichier des "
                                    f"décès commence en 1972). Prénoms donnés au moins {nb(nmin)} fois. "
                                    "Pointillés : moyenne de tous les garçons, de toutes les filles.</sup>"),
                    xaxis=dict(title=f"morts avant {x} ans, pour 100 naissances", ticksuffix=" %",
                               showgrid=True, gridcolor="#f0f0f0"),
                    yaxis=dict(title="nombre de naissances (échelle log)", type="log", showgrid=True,
                               gridcolor="#f0f0f0", tickvals=TICKS_N, ticktext=[nb(v) for v in TICKS_N]),
                    legend=dict(x=0.99, xanchor="right", y=0.99, bgcolor="rgba(255,255,255,0.85)"))
    return f


def graphe(res, ordre, p, ages, path):
    ordre_tout, ordre = ordre, ordre[:p["n_affiches"]]
    cfg_png = dict(toImageButtonOptions=dict(format="png", filename="M2_prenoms", scale=2))
    html = ["<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>M2 : Prénoms et mortalité</title>",
            "<style>body{font-family:system-ui,sans-serif;max-width:1150px;margin:24px auto;padding:0 16px;color:#191919}"
            "p,li{color:#444;line-height:1.5}h2{margin-top:40px}</style></head><body>",
            "<h1>Dis-moi ton prénom, je te dirai ta mortalité</h1>",
            "<p>Les prénoms suivent la hiérarchie sociale : ils naissent dans les milieux favorisés, puis se diffusent "
            "vers les autres. À génération égale, le prénom est donc un indice (imparfait) du milieu d'origine, et la "
            "mortalité dépend du milieu.</p>",
            "<ul><li><b>Point coloré</b> : sur 100 bébés de ce prénom (fichier des prénoms de l'INSEE), combien sont "
            "morts dans l'intervalle d'âge (fichier des décès). L'intervalle commence à l'âge qu'avaient les plus "
            "vieux de la cohorte en 1972, première année complète du fichier des décès.</li>"
            "<li><b>Cercle gris</b> : ce qu'on attendrait si ces bébés mouraient comme tous ceux nés la même année "
            "dans le même département. Un prénom très breton ou très nordiste (régions de forte mortalité) a un "
            "attendu plus haut.</li>"
            "<li><b>×1,30</b> à côté du prénom : rapport observé / attendu (ratio standardisé de mortalité). "
            "Les prénoms sont classés sur ce rapport.</li></ul>",
            "<p>Prénoms composés : le fichier des naissances et celui des décès ne les écrivent pas de la même façon. "
            "Chaque prénom est donc ramené à son premier élément, des deux côtés : « Jean » compte aussi les "
            "Jean-Pierre et les Jean-Claude, « Marie » les Marie-Thérèse.</p>",
            f"<p>Prénoms retenus : au moins {p['naissances_min']} naissances dans la cohorte et un nombre minimal de "
            f"morts ({', '.join(f'{s} pour les {c}' for s, c in zip(p['seuils'], ordre))}).</p>"]
    premier = True
    for lo, hi, a1, x in p["nuages_calc"]:
        c = lib_cohorte(lo, hi)
        f = fig_nuage(res, c, a1, x, p["nuage_naissances_min"])
        if f is None:
            continue
        html += [f"<h2>Le nuage des prénoms, {c}, morts avant {x} ans</h2>",
                 f.to_html(full_html=False, include_plotlyjs=premier, config=cfg_png)]
        premier = False
        png = os.path.join(os.path.dirname(path), f"M2_nuage_{lo}-{hi}.png")
        try:
            f.write_image(png, width=1300, height=850, scale=2)
            print(f"-> {png}")
        except Exception as e:
            print(f"PNG non écrit ({e}). Pour l'activer : py -3.12 -m pip install kaleido")
    for c in ordre:
        a1, x = ages[c]
        f = fig_cohorte(res, c, p["top"], a1, x)
        if f is None:
            continue
        html += [f"<h2>{c[0].upper() + c[1:]} : morts avant {x} ans</h2>",
                 f.to_html(full_html=False, include_plotlyjs=premier, config=cfg_png)]
        premier = False
        png = os.path.join(os.path.dirname(path), f"M2_cohorte_{c.replace('nés ', '')}.png")
        try:
            f.write_image(png, width=1300, height=f.layout.height, scale=2)
            print(f"-> {png}")
        except Exception as e:
            print(f"PNG non écrit ({e}). Pour l'activer : py -3.12 -m pip install kaleido")
    for titre, f in (("Stabilité d'une génération à l'autre", fig_stabilite(res, ordre)),
                     ("Prénoms suivis", fig_suivis(res, ordre, p["suivis"]))):
        if f is not None:
            html += [f"<h2>{titre}</h2>", f.to_html(full_html=False, include_plotlyjs=premier, config=cfg_png)]
            premier = False
    html += ["<h2>Précautions</h2><ul>"
             "<li>Le prénom n'est pas une cause : c'est un indice du milieu social, de la région, parfois de l'origine. "
             "Le département de naissance est neutralisé dans l'attendu, pas le milieu.</li>"
             "<li>Naissances et décès ne couvrent pas exactement les mêmes personnes : les émigrés morts à l'étranger "
             "manquent au numérateur. Les naissances du fichier des prénoms sont arrondies à 5 et moins fiables "
             "avant 1946.</li>"
             "<li>Nés à l'étranger exclus (leur prénom n'est pas dans le fichier des naissances). "
             "Île-de-France regroupée : les départements d'avant 1968 ne se recoupent pas d'un fichier à l'autre.</li>"
             "<li>Les plus jeunes cohortes ne comptent que des morts précoces (accidents, suicides, maladies "
             "rares).</li>"
             "<li>En choisissant les extrêmes parmi des centaines de prénoms, on retient aussi du hasard : "
             "regarder la stabilité d'une cohorte à l'autre.</li></ul>",
             "<p style='font-size:12px;color:#666'>Source : INSEE, fichier des personnes décédées 1970-2025 ; INSEE, "
             "fichier des prénoms (édition 2025, naissances 1900-2024). Données dans M2_prenoms.csv. "
             "Bouton appareil photo en haut à droite de chaque graphique : export PNG.</p></body></html>"]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(html))
    print(f"\n-> {path}")


if __name__ == "__main__":
    main()
