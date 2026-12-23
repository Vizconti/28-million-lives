"""Fonctions partagées par les scripts du projet Migrations de vie."""
import os
import sys
import time
import tomllib

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def config():
    with open(os.path.join(RACINE, "config.toml"), "rb") as f:
        cfg = tomllib.load(f)
    for k, v in cfg["chemins"].items():
        cfg["chemins"][k] = os.path.join(RACINE, v)
    return cfg


def chemin(cfg, cle, *parts, creer=True):
    p = os.path.join(cfg["chemins"][cle], *parts)
    if creer:
        os.makedirs(p if not os.path.splitext(p)[1] else os.path.dirname(p), exist_ok=True)
    return p


def connexion(cfg):
    import duckdb
    db = cfg["chemins"]["base_duckdb"]
    os.makedirs(os.path.dirname(db), exist_ok=True)
    con = duckdb.connect(db)
    con.execute(f"SET memory_limit='{cfg['duckdb']['memory_limit']}'")
    if cfg["duckdb"].get("threads"):
        con.execute(f"SET threads={int(cfg['duckdb']['threads'])}")
    tmp = os.path.join(os.path.dirname(db), "_tmp_duckdb")
    con.execute(f"SET temp_directory='{sql_path(tmp)}'")
    return Con(con)


class Con:
    """Connexion DuckDB qui solde le résultat précédent avant chaque requête
    (DuckDB 2 refuse une nouvelle requête tant que la précédente n'est pas lue ; DuckDB 1 non)."""
    def __init__(self, con):
        self._c = con

    def _solder(self):
        f = getattr(self._c, "complete", None)
        if f:
            f()

    def execute(self, *a, **k):
        self._solder()
        return self._c.execute(*a, **k)

    def register(self, nom, df):
        """Les colonnes texte de pandas 3 (dtype str) ne passent pas dans DuckDB 1.x : on les convertit."""
        self._solder()
        import pandas as pd
        df = df.copy()
        for c in df.columns:
            if pd.api.types.is_string_dtype(df[c]) and df[c].dtype != object:
                df[c] = df[c].astype(object)
        return self._c.register(nom, df)

    def __getattr__(self, name):
        return getattr(self._c, name)


def sql_path(p):
    """Chemin utilisable dans une requête DuckDB (Windows : antislashs -> slashs)."""
    return p.replace("\\", "/").replace("'", "''")


def exiger(path, script):
    if not os.path.exists(path):
        sys.exit(f"{os.path.basename(path)} introuvable : lance d'abord {script}")


class Chrono:
    def __init__(self, titre):
        self.titre, self.t0 = titre, time.time()
        print(f"\n=== {titre} ===")

    def fin(self):
        print(f"--- {self.titre} : {time.time() - self.t0:.0f} s")


def commune_mere(code):
    """Arrondissement municipal -> commune (Paris, Lyon, Marseille)."""
    if code is None:
        return None
    if code.startswith("751") and code != "75100":
        return "75056"
    if code.startswith("6938"):
        return "69123"
    if code.startswith("132") and len(code) == 5:
        return "13055"
    return code
