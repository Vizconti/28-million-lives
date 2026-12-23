#!/usr/bin/env python3
"""Contrôle avant publication : rien de personnel, aucun service tiers, balises et liens en place.

Parcourt les fichiers qui partiront sur le dépôt (tout sauf ce que .gitignore écarte) et la page docs/index.html.
Refuse aussi un dossier qui n'est pas prêt : .gitignore absent ou incomplet, fichiers en trop à la racine, historique
Git signé d'un autre nom. Quelques secondes suffisent.
Les mots propres à l'auteur (nom, prénom, courriels, anciennes signatures) se mettent dans prive/mots_interdits.txt,
un par ligne : ce fichier n'est jamais envoyé. Dans les données de la page, un nom de famille ou un prénom seul est
normal (le site parle de noms) : seuls les mots contenant une espace, un point ou un @ y sont cherchés.

  py -3.12 src/verifier_publication.py
"""
import os
import re
import subprocess
import sys
import unicodedata

from commun import RACINE

IGNORES = {"data", "sorties", "prive", "archives", "diffusion", "apercus", "__pycache__", ".git"}
# ce que le dépôt contient à sa racine ; tout le reste est signalé
RACINE_OK = {".gitignore", "LICENSE", "README.md", "LISEZMOI.md", "config.toml", "requirements.txt", "run_all.py", "src", "docs"}
GITIGNORE = {"data/", "sorties/", "prive/", "archives/", "diffusion/", "apercus/", "RETEX*.md", "*.zip", "__pycache__/"}
AUTEUR = "372705249+Vizconti@users.noreply.github.com"
TAILLE_MAX = 30e6   # octets : aucun fichier du dépôt n'approche cette taille
# le script lui-même est écarté de la recherche : il contient les motifs
GENERIQUES = [("chemin de machine", r"[A-Z]:[\\\\/]+Users|/home/\w|/Users/\w|/mnt/\w"),
              ("ancien lien ou ancienne signature", r"codeberg|carbon.?data.?viz|fb.dataviz")]
# courriels : on part de chaque @ et on regarde autour. Chercher le début d'abord prendrait un temps infini
# sur les longues suites de caractères (images ou polices encodées).
DOMAINE = re.compile(r"@(?!proton\.me(?![\w.-]))(?:[\w-]{1,63}\.){1,6}(?:com|fr|org|net|eu|me)\b", re.I)
AVANT_AROBASE = re.compile(r"[\w.+-]{1,64}\Z")
TIERS = r"<(?:script|link|img|iframe)[^>]+(?:src|href)=[\"'](?:https?:)?//[^\"']+|@import|url\([\"']?https?:|\bfetch\(|XMLHttpRequest|sendBeacon"
ATTENDUS = ['<meta name="author" content="Vizconti">', 'property="og:site_name" content="Vizconti"', 'href="favicon.ico"',
            'href="favicon.svg"', 'href="apple_touch_icon_180.png"', "https://liberapay.com/Vizconti", "mailto:vizconti@proton.me"]


def plat(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)).lower()


def mots_prives():
    p = os.path.join(RACINE, "prive", "mots_interdits.txt")
    if not os.path.exists(p):
        print("ATTENTION : prive/mots_interdits.txt absent, le vrai nom ne peut pas être cherché.")
        return None
    return [plat(m.strip()) for m in open(p, encoding="utf-8-sig") if m.strip()]


def en_trop():
    """Ce qui se trouve à la racine sans faire partie du dépôt, et que .gitignore n'écarte pas."""
    return sorted(n for n in os.listdir(RACINE) if n not in RACINE_OK and n not in IGNORES
                  and not (n.startswith("RETEX") and n.endswith(".md")) and not n.endswith(".zip"))


def fichiers(ecartes):
    for d, sous, noms in os.walk(RACINE):
        sous[:] = [x for x in sous if x not in IGNORES and not (d == RACINE and x in ecartes)]
        for n in noms:
            if (d == RACINE and n in ecartes) or (n.startswith("RETEX") and n.endswith(".md")) or n.endswith(".zip") \
                    or n == os.path.basename(__file__):
                continue
            yield os.path.join(d, n)


def courriels(texte):
    for m in DOMAINE.finditer(texte):
        avant = AVANT_AROBASE.search(texte[max(0, m.start() - 64):m.start()])
        if avant:
            yield avant.group(0) + m.group(0)


def git(*args):
    try:
        r = subprocess.run(["git", "-C", RACINE, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.splitlines() if r.returncode == 0 else None


def etat_dossier(ecartes):
    """Le dossier lui-même : .gitignore, fichiers en trop, et l'historique Git s'il y en a un."""
    soucis = []
    p = os.path.join(RACINE, ".gitignore")
    if not os.path.exists(p):
        soucis.append(".gitignore absent : data, sorties et prive partiraient sur GitHub. Reprendre celui du zip")
    else:
        manque = GITIGNORE - {x.strip() for x in open(p, encoding="utf-8-sig")}
        if manque:
            soucis.append(".gitignore incomplet, il manque : " + ", ".join(sorted(manque)))
    soucis += [f"en trop à la racine : « {n} » (contenu non lu)" for n in ecartes]
    if os.path.exists(os.path.join(RACINE, ".git")):
        suivis = git("-c", "core.quotepath=off", "ls-files")
        if suivis is None:
            soucis.append("dossier .git présent mais illisible : partir d'un dossier neuf")
        else:
            soucis += [f"déjà suivi par Git alors qu'il ne doit pas partir : « {x} »" for x in
                       sorted({x.split("/")[0] for x in suivis} - RACINE_OK)]
        auteurs = git("log", "--all", "--format=%ae%n%ce") or []
        if set(auteurs) - {AUTEUR}:
            soucis.append("l'historique Git contient des commits d'un autre auteur que Vizconti : partir d'un dossier neuf, sans .git")
    return soucis


def main():
    prives, soucis = mots_prives(), []
    if prives is None:
        soucis.append("liste des mots interdits absente")
    ecartes = en_trop()
    soucis += etat_dossier(ecartes)
    n = 0
    for p in fichiers(set(ecartes)):
        n += 1
        rel = os.path.relpath(p, RACINE)
        taille = os.path.getsize(p)
        print(f"  {n:3d}  {rel} ({taille / 1e6:.1f} Mo)", flush=True)
        if taille > TAILLE_MAX:
            soucis.append(f"{rel} : fichier trop gros pour ce dépôt ({taille / 1e6:.0f} Mo), contenu non lu")
            continue
        brut = open(p, "rb").read().decode("utf-8", errors="ignore")   # images comprises : propriétés en clair
        brut = re.sub(r"base64,[A-Za-z0-9+/=]+", "base64,", brut)
        m = re.search(r'<script id="donnees"[^>]*>(.*?)</script>', brut, re.S)
        donnees, hors = (m.group(1), brut[:m.start(1)] + brut[m.end(1):]) if m else ("", brut)
        for quoi, motif in GENERIQUES:
            for x in re.finditer(motif, brut, re.I):
                soucis.append(f"{rel} : {quoi} « {x.group(0)[:60]} »")
        soucis += [f"{rel} : courriel « {x[:60]} »" for x in courriels(brut)]
        bas, bas_donnees = plat(rel + "\n" + hors), plat(donnees)
        for mot in prives or []:
            entier = re.compile(r"(?<!\w)" + re.escape(mot) + r"(?!\w)")
            if entier.search(bas) or (re.search(r"[ .@]", mot) and entier.search(bas_donnees)):
                soucis.append(f"{rel} : mot interdit « {mot} »")
    page = os.path.join(RACINE, "docs", "index.html")
    if not os.path.exists(page):
        soucis.append("docs/index.html absent : lancer src/S_site.py")
    else:
        h = open(page, encoding="utf-8").read()
        sans_d3 = h.replace(open(os.path.join(RACINE, "src", "site", "d3.min.js"), encoding="utf-8").read(), "")   # d3 sait télécharger, la page ne s'en sert pas
        soucis += [f"docs/index.html : balise ou lien manquant « {a} »" for a in ATTENDUS if a not in h]
        soucis += [f"docs/index.html : service tiers « {x.group(0)[:80]} »" for x in re.finditer(TIERS, sans_d3)
                   if 'rel="canonical"' not in x.group(0)]
        for nom in ("favicon.ico", "favicon.svg", "apple_touch_icon_180.png", "vizconti_og_1200x630.png"):
            if not os.path.exists(os.path.join(RACINE, "docs", nom)):
                soucis.append(f"docs/{nom} absent")
    print(f"{n} fichiers contrôlés.")
    soucis = list(dict.fromkeys(soucis))
    if soucis:
        print(f"{len(soucis)} problème(s) :\n  " + "\n  ".join(soucis))
        return 1
    print("Rien à signaler : le dossier peut être publié.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
