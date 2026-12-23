#!/usr/bin/env python3
"""Télécharge ce qui manque dans data/raw (décès) et data/ref (référentiels).

Un fichier déjà présent n'est jamais retéléchargé. En cas d'échec, le script affiche le lien :
il suffit de poser le fichier à la main au même endroit.
  py -3.12 src/00_telechargement.py
"""
import json
import os

from commun import config, chemin

INSEE_DEC = "https://www.insee.fr/fr/statistiques/fichier/4769950/deces-{a}-{b}-csv.zip"
INSEE_AN = "https://www.insee.fr/fr/statistiques/fichier/4190491/Deces_{a}.zip"
INSEE_MOIS = "https://www.insee.fr/fr/statistiques/fichier/4190491/Deces_2026_M{m:02d}.zip"
REF = {
    "v_commune_2026.csv": "https://www.insee.fr/fr/statistiques/fichier/8740222/v_commune_2026.csv",
    "v_mvt_commune_2026.csv": "https://www.insee.fr/fr/statistiques/fichier/8740222/v_mvt_commune_2026.csv",
    "BV2022_au_01-01-2026.zip": "https://www.insee.fr/fr/statistiques/fichier/6676988/BV2022_au_01-01-2026.zip",
    # fichier des oppositions (personnes dont la rediffusion est refusée), data.gouv.fr
    "oppositions_deces.csv": "https://www.data.gouv.fr/fr/datasets/r/7bcdfa57-dc50-43a8-beb6-6c76537e7057",
    # fichier des prénoms par département de naissance, 1900-2024 (dénominateur de M2_prenoms)
    "prenoms-2024-dpt_csv.zip": "https://www.insee.fr/fr/statistiques/fichier/8894961/prenoms-2024-dpt_csv.zip",
    # fichier des noms : naissances par nom de famille et décennie 1891-2000 (dénominateur de M3b_noms_disparus)
    "noms2008nat_txt.zip": "https://www.insee.fr/fr/statistiques/fichier/3536630/noms2008nat_txt.zip",
    # fonds cartographiques etalab, contours 100 m (quelques Mo, pour V3 et la carte des flux)
    "communes-100m.geojson": "https://etalab-datasets.geo.data.gouv.fr/contours-administratifs/latest/geojson/communes-100m.geojson",
    "arrondissements-municipaux-100m.geojson": "https://etalab-datasets.geo.data.gouv.fr/contours-administratifs/latest/geojson/arrondissements-municipaux-100m.geojson",
}
GEO_API = "https://geo.api.gouv.fr/communes?fields=code,nom,centre&format=json&type={t}"


def get(url, dest, optionnel=False, essais=3):
    """Télécharge en streaming (1 Mo à la fois) avec jusqu'à `essais` tentatives.
    Vérifie la taille contre Content-Length ; le .part est supprimé en cas d'échec."""
    if os.path.exists(dest):
        return
    import time
    import requests
    for k in range(1, essais + 1):
        try:
            print(f"Téléchargement {url}" + (f" (essai {k}/{essais})" if k > 1 else ""))
            with requests.get(url, timeout=900, stream=True, headers={"User-Agent": "Mozilla/5.0"}) as r:
                r.raise_for_status()
                taille = int(r.headers.get("Content-Length", 0))
                fait = 0
                with open(dest + ".part", "wb") as f:
                    for chunk in r.iter_content(chunk_size=1 << 20):
                        f.write(chunk)
                        fait += len(chunk)
                if taille and fait < taille:
                    raise IOError(f"transfert incomplet : {fait}/{taille} octets")
            os.replace(dest + ".part", dest)
            return
        except Exception as e:
            if os.path.exists(dest + ".part"):
                os.remove(dest + ".part")
            if k < essais:
                print(f"  échec ({e}) : nouvel essai dans 5 s")
                time.sleep(5)
            else:
                niveau = "(optionnel) " if optionnel else ""
                print(f"  !! {niveau}échec définitif ({e}). À télécharger à la main :\n     {url}\n     puis à poser ici : {dest}")


def main():
    cfg = config()
    raw, ref = chemin(cfg, "raw"), chemin(cfg, "ref")
    t = cfg["telechargement"]
    for a in t["decennies"]:
        get(INSEE_DEC.format(a=a, b=a + 9), os.path.join(raw, f"deces-{a}-{a+9}-csv.zip"))
    for a in t["annees"]:
        get(INSEE_AN.format(a=a), os.path.join(raw, f"Deces_{a}.zip"))
    if t.get("mois_2026"):
        for m in range(1, 13):
            get(INSEE_MOIS.format(m=m), os.path.join(raw, f"Deces_2026_M{m:02d}.zip"), optionnel=True)
    for nom, url in REF.items():
        get(url, os.path.join(ref, nom), optionnel=nom.startswith(("BV", "opp", "prenoms", "noms")))
    p = os.path.join(ref, "communes_centres.json")
    if not os.path.exists(p):
        import requests
        try:
            out = []
            for typ in ("commune-actuelle", "arrondissement-municipal"):
                print(f"Téléchargement centroïdes geo.api.gouv.fr ({typ})")
                r = requests.get(GEO_API.format(t=typ), timeout=300)
                r.raise_for_status()
                out += r.json()
            with open(p, "w") as f:
                json.dump(out, f)
        except Exception as e:
            print(f"  !! (optionnel) centroïdes non récupérés ({e}) : pas de distances ni de cartes")
    print("\nContenu de data/raw :", sorted(os.listdir(raw)))
    print("Contenu de data/ref :", sorted(os.listdir(ref)))


if __name__ == "__main__":
    main()
