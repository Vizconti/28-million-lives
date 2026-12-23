#!/usr/bin/env python3
"""Importe les fonds cartographiques depuis un dossier existant (un autre projet, par exemple).

Cherche, dans le dossier donné, les fichiers utiles au projet migrations et les copie dans data/ref/.
Un fichier est retenu seulement s'il contient bien une FeatureCollection avec des géométries
Polygon/MultiPolygon (évite les listes COG et les listings qui portent le mot « commune »).

  py -3.12 src/01_importer_fond.py "chemin/vers/le/dossier"
"""
import argparse
import json
import os
import shutil
import sys

from commun import config, chemin

CIBLES = [
    # (nom cible, mots-clés obligatoires dans le chemin, mots-clés exclus)
    ("communes-100m.geojson",
        [["commune"]],
        ["cog", "secours", "outre-mer", "depart", "qpv", "arrondiss"]),
    ("arrondissements-municipaux-100m.geojson",
        [["arrondiss"], ["arm"]],
        ["cog", "secours", "qpv"]),
]


def est_contour(path, mots_cible):
    """Vrai si le JSON est un GeoJSON FeatureCollection avec des polygones et que la première
    feature porte un code qui ressemble à ce qu'on vise (5 chiffres pour commune/ARM)."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return False
    if not isinstance(d, dict) or d.get("type") != "FeatureCollection":
        return False
    feats = d.get("features", [])
    if not feats:
        return False
    # échantillon des 5 premières features : au moins une doit être Polygon/MultiPolygon
    poly = any((f.get("geometry") or {}).get("type") in ("Polygon", "MultiPolygon") for f in feats[:5])
    if not poly:
        return False
    # arrondissements : code commence par 751, 6938 ou 132 ; communes : tout autre code à 5 car.
    codes = [(f.get("properties") or {}).get("code") or f.get("id") for f in feats[:20]]
    codes = [c for c in codes if c]
    if not codes:
        return True  # accepte par défaut si pas de code lisible
    if "arrondiss" in "".join(mots_cible) or any("arm" in m for m in mots_cible):
        return any(str(c).startswith(("751", "6938", "132")) for c in codes)
    # fichier communes : rejette s'il est plein d'ARM
    return sum(not str(c).startswith(("751", "6938", "132")) for c in codes) >= 10


def choisir(candidats, motifs, exclus):
    """Candidat : chemin dont le nom contient tous les mots d'un motif et aucun mot exclu,
    ET qui est un vrai GeoJSON de contours. Priorité aux fichiers avec « 100m »."""
    hits = []
    for cand in candidats:
        n = cand.lower()
        if any(x in n for x in exclus):
            continue
        for mots in motifs:
            if all(m in n for m in mots):
                hits.append(cand)
                break
    if not hits:
        return None
    # tri : « 100m » d'abord, puis par taille décroissante (un fond complet est plus gros)
    hits.sort(key=lambda p: (0 if "100m" in p.lower() else 1, -os.path.getsize(p)))
    for cand in hits:
        if est_contour(cand, [m for mts in motifs for m in mts]):
            return cand
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dossier", help="dossier source")
    a = ap.parse_args()
    if not os.path.isdir(a.dossier):
        sys.exit(f"Dossier introuvable : {a.dossier}")
    cfg = config()
    ref = chemin(cfg, "ref")
    candidats = []
    for racine, _, files in os.walk(a.dossier):
        for f in files:
            if f.lower().endswith((".geojson", ".json")):
                candidats.append(os.path.join(racine, f))
    print(f"{len(candidats)} fichiers .geojson/.json trouvés dans {a.dossier}")

    for cible, motifs, exclus in CIBLES:
        dest = os.path.join(ref, cible)
        if os.path.exists(dest):
            print(f"{cible} : déjà dans data/ref/")
            continue
        best = choisir(candidats, motifs, exclus)
        if best:
            shutil.copy2(best, dest)
            taille = os.path.getsize(dest) // 1024
            print(f"{cible} : copié depuis {best} ({taille:,} Ko)")
        else:
            print(f"{cible} : aucun fichier GeoJSON de contours correspondant")
    print("\nSi des fichiers manquent, tu peux les télécharger via src/00_telechargement.py,")
    print("ou lancer la suite avec ce qu'on a : py -3.12 run_all.py --sans-telechargement --depuis 20")


if __name__ == "__main__":
    main()
