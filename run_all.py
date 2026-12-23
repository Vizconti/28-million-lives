#!/usr/bin/env python3
"""Rejoue toute la chaîne. Usage : py -3.12 run_all.py [--sans-telechargement] [--depuis <prefix>]"""
import argparse
import os
import subprocess
import sys

ICI = os.path.dirname(os.path.abspath(__file__))
ETAPES = ["00_telechargement", "10_ingestion", "20_normalisation", "30_qualite",
          "50_indic_bv", "51_fond_bv", "V1_matrice_flux", "V1b_soldes_annuels", "V2_flux_anime",
          "V12_calendrier", "V15_anniversaire", "V15b_anniversaire_age", "V6_distances", "V15c_jours_fixes", "V3_sedentaires_exiles", "V5_maternites", "M2_prenoms", "M3_patronymes", "M3b_noms_disparus", "M4_jumeaux", "M5_longevite", "40_natifs_commune", "S_site"]

ap = argparse.ArgumentParser()
ap.add_argument("--sans-telechargement", action="store_true")
ap.add_argument("--depuis", default="", help="préfixe de l'étape de départ, ex. 20 ou V15")
a = ap.parse_args()
go = not a.depuis
for e in ETAPES:
    go = go or e.startswith(a.depuis)
    if not go or (a.sans_telechargement and e.startswith("00")):
        continue
    print(f"\n######## {e}")
    r = subprocess.run([sys.executable, os.path.join(ICI, "src", e + ".py")], cwd=ICI)
    if r.returncode:
        sys.exit(f"Échec à l'étape {e} (code {r.returncode})")
print("\nTerminé. Résultats dans sorties/")
