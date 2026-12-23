# 28 millions de vies : chaîne de traitement

Tout se rejoue depuis `data/raw/` (ce qu'on télécharge, jamais modifié) et `src/` (les scripts).
Le reste (`data/base/`, `sorties/`) est régénérable.

## 1. Installation (une fois)

```bat
cd 28-million-lives
py -3.12 -m pip install -r requirements.txt
```

Sous Windows, `py -3.12` évite de tomber sur un autre Python sans les bibliothèques. Ailleurs : `python3`.

## 2. Télécharger les données (une fois, ~700 Mo)

```bat
py -3.12 src/00_telechargement.py
```

Il récupère ce qui manque, sans rien retélécharger :

| Où | Fichier | Source |
|---|---|---|
| data/raw | deces-1970-1979-csv.zip … deces-2010-2019-csv.zip (66 à 145 Mo) | [insee.fr/fr/information/4769950](https://www.insee.fr/fr/information/4769950) |
| data/raw | Deces_2020.zip … Deces_2025.zip (~17 Mo chacun) | [insee.fr/fr/information/4190491](https://www.insee.fr/fr/information/4190491) |
| data/ref | v_commune_2026.csv, v_mvt_commune_2026.csv | [COG 2026](https://www.insee.fr/fr/information/8740222) |
| data/ref | BV2022_au_01-01-2026.zip | [bassins de vie](https://www.insee.fr/fr/information/6676988) |
| data/ref | oppositions_deces.csv | [data.gouv.fr](https://www.data.gouv.fr/fr/datasets/r/7bcdfa57-dc50-43a8-beb6-6c76537e7057) |
| data/ref | communes_centres.json | geo.api.gouv.fr (centroïdes) |
| data/ref | prenoms-2024-dpt_csv.zip (8 Mo) : naissances par prénom × sexe × année × département, 1900-2024, pour M2 | [Fichier des prénoms](https://www.insee.fr/fr/statistiques/8894961) |
| data/ref | noms2008nat_txt.zip (2 Mo) : naissances par nom de famille × décennie, 1891-2000, pour M3b | [Fichier des noms](https://www.insee.fr/fr/statistiques/3536630) |
| data/ref | communes-100m.geojson, arrondissements-municipaux-100m.geojson | etalab, pour V3 et les cartes de fond |

Si ces deux GeoJSON existent déjà dans un autre dossier, les copier sans les retélécharger :

```
py -3.12 src/01_importer_fond.py "chemin/vers/le/dossier"
```

Si un téléchargement échoue, le script affiche le lien : poser le fichier à la main au même endroit, avec le même nom.

Les mois 2026 (Deces_2026_M01.zip…) sont désactivés par défaut : `mois_2026 = true` dans `config.toml`.

## 3. Lancer

```bat
py -3.12 run_all.py --sans-telechargement      :: tout, dans l'ordre
py -3.12 run_all.py --depuis V15               :: reprendre à une étape
py -3.12 src/40_natifs_commune.py --origine 69381 --deces-de 2000 --deces-a 2009
```

| Script | Fait | Sortie |
|---|---|---|
| 00_telechargement | télécharge ce qui manque | data/raw, data/ref |
| 10_ingestion | lit tous les fichiers, dédoublonne, applique les oppositions, découpe noms et dates, âge | data/base/deces.parquet |
| 20_normalisation | COG historique → 2026, département, bassin de vie, distance naissance → décès | data/base/deces_n.parquet, passage_cog.csv |
| 30_qualite | décès par an, lieux non résolus par décennie, dates partielles, 1er janvier | sorties/qualite/rapport_qualite.md |
| 50_indic_bv | indicateurs par bassin de vie de naissance (rétention, rayon, entropie) | data/base/indic_bv.parquet |
| V1_matrice_flux | matrices naissance → décès (commune, bassin de vie, département × décennie) et 3 vues : carte des bassins de vie avec menu (solde « où l'on vient mourir », puis diasporas : 13 régions, 96 départements, DOM, Algérie française, 14 pays), en % des décès ou en nombre ; matrice département × département à distance égale ; Sankey des régions | data/base/od_com.parquet, od_bv.parquet, od_dep.parquet ; sorties/V1_matrice_flux/V1_matrice_flux.html + CSV |
| V1b_soldes_annuels | solde de chaque région et département, année de décès par année (1972-2025) : morts sur place nés ailleurs en France moins natifs morts ailleurs ; petits multiples par région (pour 100 décès ou en nombre, année de bascule) et carte de chaleur départements × années | sorties/V1b_soldes_annuels/V1b_soldes_annuels.html, V1b_regions.csv, V1b_departements.csv |
| V2_flux_anime | les grandes routes animées, décennie de décès par décennie (1970 → 2020) : rubans, flèches et points qui voyagent ; échelle régions ou départements, filtre Île-de-France ↔ province / province ↔ province, nombre de flux réglable ; clic sur un cercle pour isoler ses flux. Page autonome, sans connexion | sorties/V2_flux_anime/V2_flux_anime.html, V2_flux_decennies.csv |
| V12_calendrier | chaque jour 1970-2025 rapporté aux mêmes jours des années voisines | sorties/V12_calendrier/V12_calendrier.html |
| V15_anniversaire | décès autour de l'anniversaire, observé / attendu | sorties/V15_anniversaire/V15_anniversaire.html |
| V15b_anniversaire_age | effet anniversaire âge par âge, avec intervalle de confiance (courbe en U) + version Reddit en anglais (barres par tranche) | sorties/V15b_anniversaire_age/V15b_anniversaire_age.html, V15b_reddit_en.html |
| V3_sedentaires_exiles | carte choroplèthe bivariée rétention × rayon par BV | sorties/V3_sedentaires_exiles/V3_sedentaires_exiles.html |
| V5_maternites | concentration des lieux de naissance (par année de naissance) et, en miroir, des lieux de décès (par année de décès, 1972-2025) : communes distinctes à effectif égal, part du top 10 / 50, top 10 par décennie | sorties/V5_maternites/V5_maternites.html, V5_naissance_*.csv, V5_deces_*.csv |
| M2_prenoms | prénoms et mortalité à génération égale : sur 100 bébés de chaque prénom (fichier des prénoms INSEE), combien sont morts avant X ans, comparé à l'attendu de leur année et département de naissance (SMR) ; nuages façon Coulmont (nés 1945-1955 morts avant 60 ans, nés 1975-1985 morts avant 40 ans : % morts × naissances, prénoms écrits, bleu/rose) ; 5 cohortes, stabilité, prénoms suivis | sorties/M2_prenoms/M2_prenoms.html, M2_prenoms.csv, M2_nuage_*.png, M2_cohorte_*.png |
| M3_patronymes | berceau de chaque nom (département de naissance le plus fréquent des porteurs nés avant 1915) et dispersion génération par génération : « tape ton nom » (4 cartes par département : naissances avant 1915, 1915-1944, après 1945, décès ; fréquence pour 10 000 ou nombre, fiche du nom), le grand brassage (part née et morte au berceau, distance berceau → décès, par décennie de naissance et région du berceau), nuage qui reste / qui part, noms les plus régionaux | sorties/M3_patronymes/M3_patronymes.html, M3_noms.csv, M3_brassage.csv ; data/base/dep_contours.geojson |
| M3b_noms_disparus | liste rouge des noms de famille, façon espèces menacées : éteint (EX), en danger critique (CR, dernière naissance 1921-1970), en danger (EN, 1971-1980), vulnérable (VU, 1981-1990), en déclin (NT) d'après le fichier des noms ; fiches par catégorie avec le dernier porteur (ou dernier décès connu) et les porteurs encore vivants au plus ; tableau filtrable | sorties/M3b_noms_disparus/M3b_noms_disparus.html, M3b_noms_disparus.csv |
| M4_jumeaux | les jumeaux du fichier (page séparée complète ; le site n'en reprend que l'écart entre les deux décès, en encart) : même nom de naissance, même date et même commune de naissance, prénoms différents. Taux de jumeaux retrouvés pour 1 000 personnes par année de naissance (homonymes fortuits retirés), vrais / faux jumeaux par la règle de Weinberg, écart entre les deux décès (frères, sœurs, frère-sœur) comparé à des paires tirées au hasard. Réglages `[m4]` | sorties/M4_jumeaux/M4_jumeaux.html, M4_taux_annuel.csv, M4_taux_decennie.csv, M4_ecarts.csv |
| M5_longevite | où fallait-il naître pour vivre vieux ? Espérance de vie à 70 ans par lieu de naissance, générations éteintes 1903-1920 (âge moyen au décès des morts à 70 ans ou plus, sans besoin des naissances), standardisée par génération et sexe, lissée (Bayes empirique département → bassin de vie → commune) ; carte BV / département × ensemble / hommes / femmes, haltères H/F et distributions des âges au décès par région, classement des départements avec IC 95 %, communes en tête et en queue, « tape ta commune », contrôle de censure par génération. Le site en reprend la carte par bassin de vie (bouton départements), le classement (même échelle que la carte) et « tape ta commune », métropole seulement | sorties/M5_longevite/M5_longevite.html, M5_departements.csv, M5_bv.csv, M5_communes.csv, M5_generations.csv, M5_regions_ages.csv |
| 40_natifs_commune | où meurent les natifs d'une commune (ex-pipeline_deces.py) | sorties/natifs_75112/ |
| S_site | le site de publication : un seul HTML bilingue FR/EN (bouton en haut à droite), tout embarqué (D3, polices, données), à lancer en dernier. Chapitres : le fichier, D'une région à l'autre (carte des diasporas recalculée ici puis mise en cache, V1b), naître et mourir (V12 avec attendu en médiane et épisodes annotés, V15b, V5 naissances, longévité M5 sans l'outre-mer), ton nom (M3, qui reste / qui part, liste rouge M3b, encart jumeaux M4), ton prénom (M2). M4 et M5 doivent avoir tourné avant (lit M5_departements.csv, M5_bv.csv, M5_communes.csv, M4_ecarts.csv ; contours des BV repris de la carte des diasporas, sinon de bv_contours.geojson). Lit M3_site.json et M3b_site.json, écrits par M3 et M3b depuis le 11/12 (les relancer une fois). Tout démarre en 1972 (`[site] an_min`). Poids réglable dans `[site]` (noms_min, noms_max, simplification). `--recalcul` refait la carte des diasporas. Un module absent laisse un encadré avec la commande | sorties/site/28_millions_de_vies.html |

Les pages HTML s'ouvrent dans le navigateur, sans connexion (plotly est inclus dans le fichier).
La base `data/migrations.duckdb` contient les vues `deces` et `deces_n` pour explorer
(DBeaver, ou `duckdb data/migrations.duckdb`).

Durée indicative sur un PC récent : quelques minutes pour l'ingestion des ~28,7 M de lignes,
une à quelques minutes pour V15. Si la mémoire manque, baisser `memory_limit` dans `config.toml`
(DuckDB déborde alors sur le disque dans `data/_tmp_duckdb`).

## 4. Méthode et hypothèses

- **Dédoublonnage** : clé (nom-prénoms, date et lieu de naissance, date et lieu de décès) ; à doublon égal,
  on garde le fichier le plus récent.
- **Oppositions** : les décès listés dans le fichier des oppositions (date, lieu, n° d'acte) sont retirés.
- **Dates** : jour ou mois inconnus (`00`) gardés en `annee_naiss`, `mois_naiss = 0`… mais `date_naiss` vide.
  `age_deces` en années révolues.
- **COG** : un ancien code est suivi d'événement en événement (v_mvt_commune) jusqu'à une commune 2026 ;
  en cas de scission, l'événement le plus récent l'emporte. Arrondissements de Paris, Lyon, Marseille
  distincts (rattachés à leur commune pour le bassin de vie). Codes 99xxx = étranger, non normalisés.
- **V15** : écart signé à l'anniversaire le plus proche (-182 à +182 jours). L'attendu vient de 3 permutations
  des dates de naissance (jour, mois) entre personnes de même sexe, même année de décès, même décennie de
  naissance : la saisonnalité des naissances et celle des décès sont neutralisées. Champ : nés en France,
  dates complètes, décédés à 1 an ou plus, hors 29 février. Les nés un 1er janvier sont isolés
  (dates parfois reconstituées).
- **V15b** : l'attendu de V15 découpé par âge est biaisé (l'âge au décès dépend de la date d'anniversaire ; quand la
  mortalité varie vite avec l'âge, enfance et grand âge, le jour J n'est pas représentatif de l'année d'âge : sur données
  simulées sans aucun effet, +12 % à 1-39 ans avec la méthode V15). V15b compare le jour J aux décès des jours 4 à 30
  avant et après l'anniversaire (la pente s'annule par symétrie), corrigés de la saisonnalité par l'attendu exact de V15.
  Âge = âge atteint à l'anniversaire le plus proche. IC 95 % de Poisson. Courbe lissée (moyenne mobile sur `lissage` = 5 ans d'âge,
  effectifs cumulés sur la fenêtre), points bruts en gris. Le CSV garde `ratio_v15` pour comparer.
- **V5** : naissance et décès traités de la même façon (le décès = « Où meurt-on ? » ;
  le fichier donne la commune, pas le type de lieu). Côté naissance, le fichier ne contient que les morts de 1970-2025, donc l'effectif par année de naissance varie de quelques milliers à ~500 000 ;
  le nombre brut de communes suit cet effectif. On compte les communes distinctes dans un tirage de `--effectif` personnes par année
  (3 000 par défaut, ordre fixé par hash(id)). Paris, Lyon, Marseille = une commune. Courbe arrêtée à 1995 par défaut (`--a`) : après, seuls les morts jeunes sont dans le fichier.
- **M2** : champ = nés en métropole (Île-de-France regroupée, Corse = 20 comme dans le fichier des prénoms).
  Pour chaque cohorte, intervalle d'âge [a1, X[ observé pour toute la cohorte : a1 = âge des plus vieux en 1973, X = `ages_avant`
  (au plus 2025 − dernière année). Part observée = morts dans l'intervalle / naissances du prénom. Part attendue = Σ naissances du prénom ×
  taux de la case sexe × année × département (tous prénoms) / naissances. SMR = observée / attendue, IC 95 % de Poisson.
  Prénoms composés : le fichier des naissances et celui des décès ne les écrivent pas pareil (plus de Jean-Marie morts que nés) ;
  chaque prénom est ramené à son premier élément des deux côtés (« Jean » = Jean, Jean-Pierre, Jean-Claude…).
  Seuils `naissances_min` et `seuils` (morts) dans `[m2]`. Limites : émigrés morts à l'étranger, naissances arrondies à 5 et moins sûres avant 1946.
  Le fichier des prénoms se télécharge avec 00 ; s'il manque, M2 tente de le récupérer et sinon passe son tour.
  `py -3.12 src/M2_prenoms.py --top 20 --suivis KEVIN,DYLAN,CHARLES,JACKY`
- **V1** : la matrice brute est une diagonale (on meurt près d'où l'on naît) ; chaque vue la retire autrement. *Solde* d'un bassin de vie = décès qui s'y produisent / natifs du bassin décédés en France, nés en France avant `solde_nes_avant` (1940) pour limiter l'effet maternité ; beaucoup de petits bassins sont bleus parce qu'on meurt à l'hôpital du pôle voisin. *Diasporas* : part (ou nombre) des décès du bassin nés dans le groupe, échelle log ; la part montre où le groupe pèse localement, le nombre où il est le plus nombreux (favorise les grandes villes). Groupes SQL (pays, Algérie française = nés avant 1963, codes 99352 + anciens codes non résolus 91-94) dans DIASPORAS du script, à compléter dans `[v1.diasporas]`. *Matrice à distance égale* = observé / attendu, l'attendu venant d'un modèle gravitaire a_i × b_j × f(distance) ajusté hors diagonale (IPF sur lignes, colonnes et 25 classes de distance). Lieu de décès = commune de l'acte (souvent l'hôpital). Les tables od_*.parquet sont complètes (pas de seuil) : à garder sur le PC. `py -3.12 src/V1_matrice_flux.py --sans-tables` refait la page seule. On ne peut pas dézoomer les cartes au-delà de la France entière. Les DOM (Guadeloupe, Martinique, La Réunion, Mayotte, Guyane) sont en encarts à gauche : leurs bassins de vie sont déplacés et mis à l'échelle (échelle propre à chaque DOM, liste ENCARTS du script) ; il faut que bv_contours.geojson les contienne (51_fond_bv les prend dans communes-100m.geojson).
- **V1b** : nés et morts en France (DOM compris), départements comparés entre eux ; au niveau régional, les échanges internes à la région ne comptent pas. Solde rapporté à 100 décès survenus dans le territoire. Bascule = première année où la moyenne mobile sur 5 ans change de signe pour au moins 5 ans. Carte de chaleur : moyenne mobile sur 3 ans, cases de moins de 3 × `seuil_diffusion` décès masquées. L'année de décès mélange les générations (en 1975 meurent les nés vers 1890-1900, en 2020 les nés vers 1930-1945).
- **V2** : solde par paire (nés en A morts en B moins l'inverse) par décennie de décès, en décès par an (1972-1979 = 8 ans, 2020-2025 = 6 ans), interpolé entre les milieux de décennie. Échelle régions (Île-de-France = une région) ou départements (Île-de-France regroupée, paires à plus de `distance_min_km`). À chaque instant, seuls les N plus gros soldes passant le filtre sont tracés. Le gain des cercles compte toutes les paires. Lancer après V1 (lit od_dep.parquet).
- **M3** : nom = nom de naissance (les femmes y sont sous leur nom de jeune fille), passé en majuscules sans accents ; les variantes (LE GALL / LEGALL) restent distinctes. Berceau = département de naissance modal des porteurs de la 1re tranche de `[m3] generations` (nés avant 1915), s'il y en a au moins `berceau_min` ; nom localisé si au moins `localise_min` (40 %) y sont nés. Courbes du brassage : berceau calculé sur une moitié des porteurs (hash de l'id) et mesuré sur l'autre, sinon le berceau (le mode) est favorisé par construction. Distances depuis le barycentre des naissances anciennes dans le berceau. Nés après 1945 = morts avant 2025, souvent jeunes : lieu de naissance comparable, lieu de décès non. Page : noms d'au moins `noms_min` porteurs (le script affiche le poids des données ; `--noms-min 500` allège), cases < `seuil_diffusion` masquées. Le fond des départements est fabriqué une fois depuis communes-100m.geojson (dep_contours.geojson).
- **M3b** : le fichier des décès ne voit pas les vivants ; le dénominateur est le fichier des noms INSEE (naissances en France 1891-2000 par décennie, noms donnés au moins 30 fois). Catégories selon la dernière décennie de naissance : EX ≤ 1920, CR 1921-1970, EN 1971-1980, VU 1981-1990, NT = encore né en 1991-2000 mais moins de `declin` (10 %) de sa meilleure décennie. Les noms ≥ 30 naissances ne s'éteignent presque jamais : les éteints sont surtout des *petits noms* absents du fichier (au moins `porteurs_min` = 5 porteurs décédés, tous nés avant 1921 ; seul critère sans le fichier des noms). Vivants « au plus » = naissances 1891-2000 − décès retrouvés depuis 1970. Le fichier des noms s'arrête en 2000. Dernier porteur = dernier décès du nom dans le fichier (1970-2025) ; les noms éteints avant 1970 n'y sont pas. Variantes d'écriture regroupées (L'HOMME = L HOMME = LHOMME, LE GALL = LEGALL : lettres seules), sinon le fichier des noms fabrique de faux noms menacés. Limites : orthographes voisines, naissances et décès à l'étranger. Page sobre : prénom usuel, années, communes.
- **V12** : attendu d'un jour = médiane des mêmes jours (± 3 jours) des deux années d'avant et d'après (la moyenne se laissait gonfler par un pic voisin : bleu artificiel autour d'août 2003 et du printemps 2020).
- **M4 jumeaux** : paire = même nom de naissance (lettres seules), même date de naissance complète, même commune de naissance (code 2026, arrondissements regroupés), nés en France, prénoms différents. Doublon = décès le même jour (même commune ou prénoms voisins), ou à moins de 31 jours dans la même commune avec des prénoms voisins : on garde une fiche (les jumeaux morts le même jour au même endroit sont perdus). Groupes à prénoms identiques et groupes de 4 et plus écartés ; triplés comptés à part. Homonymes fortuits estimés par les paires de même nom et commune nées à 7, 14, 21, 28 jours d'écart, retirés. Les deux jumeaux doivent être morts entre 1970 et 2025 : taux sous-estimé (mortalité infantile des jumeaux) et biaisé après `fiable_a` (1949). Écarts de décès (générations 1890-1925) comparés à un témoin : chaque jumeau associé à une personne tirée au hasard, même année de naissance et même sexe que son jumeau.
- **Diffusion** : ce qui sort du PC (cartes, exports) respecte un seuil de `seuil_diffusion` personnes par case.

## 5. Publier

`S_site.py` écrit la page dans `docs/` avec les icônes et l'image de partage (l'adresse publique se règle dans `config.toml`, `[site] url`).
Avant chaque envoi : `py -3.12 src/verifier_publication.py`. Le script cherche les traces personnelles, les liens anciens,
les chemins de machine et les requêtes vers des services tiers ; il s'arrête en erreur s'il en trouve.
Les mots propres à l'auteur se mettent dans `prive/mots_interdits.txt` (un par ligne), jamais envoyé sur le dépôt.
