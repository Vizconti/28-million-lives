# 28 millions de vies · 28 million lives

Un projet indépendant de Vizconti. Site bilingue : https://vizconti.github.io/28-million-lives/

Ce que le fichier des personnes décédées de l'INSEE (1972-2025) raconte de la France : où l'on naît, où l'on meurt,
le calendrier des décès, les noms de famille et les prénoms.

- `docs/` : le site publié, une seule page HTML sans serveur ni requête extérieure.
- `src/`, `config.toml`, `run_all.py` : la chaîne de traitement (Python, DuckDB, D3).
- [LISEZMOI.md](LISEZMOI.md) : installation, sources, méthode et limites.

Les données nominatives ne sont pas dans ce dépôt : le script `src/00_telechargement.py` les récupère à la source.

**In English.** An independent project by Vizconti. What France's public file of deceased persons (INSEE, 1972-2025) tells
about where people are born, where they die, and the names they carried. `docs/` holds the site, `src/` the pipeline.

Le code, les statistiques et une partie des textes sont produits avec l'aide de l'IA (Claude, d'Anthropic).
Une erreur, une question : vizconti@proton.me · Soutenir : https://liberapay.com/Vizconti

Licence : textes, graphiques et code sous [CC BY 4.0](LICENSE). Données : INSEE, Licence Ouverte.
