"""Stockage SQLite. Aucune adresse IP de visiteur n'y est écrite, sauf celles citées dans une alerte."""
import json
import sqlite3
import threading
import time
from contextlib import contextmanager

from . import config

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS mesures(ts INTEGER, cible TEXT, ok INTEGER, code INTEGER, ms INTEGER, detail TEXT);
DROP INDEX IF EXISTS i_mesures;
CREATE INDEX IF NOT EXISTS i_mesures_courbes ON mesures(cible, ts, ok, ms);
CREATE TABLE IF NOT EXISTS series(ts INTEGER, plateforme TEXT, service TEXT, nom TEXT, valeur REAL);
DROP INDEX IF EXISTS i_series;
CREATE INDEX IF NOT EXISTS i_series_courbes ON series(plateforme, nom, service, ts, valeur);
CREATE TABLE IF NOT EXISTS etats(cle TEXT PRIMARY KEY, ts INTEGER, valeur TEXT);
CREATE TABLE IF NOT EXISTS alertes(
  id INTEGER PRIMARY KEY, cle TEXT, plateforme TEXT, gravite TEXT, titre TEXT, detail TEXT, action TEXT,
  debut INTEGER, fin INTEGER, acquittee INTEGER DEFAULT 0, a_envoyer TEXT DEFAULT '', envoyee INTEGER DEFAULT 0,
  analyse TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS i_alertes ON alertes(fin, debut);
CREATE TABLE IF NOT EXISTS plateformes(
  id TEXT PRIMARY KEY, nom TEXT, site TEXT, attendu_site TEXT, api TEXT, attendu_api TEXT, jeton TEXT DEFAULT '',
  stats TEXT DEFAULT '', cle_stats TEXT DEFAULT '', proprietaire INTEGER, preuve INTEGER DEFAULT 0, cle_cf TEXT DEFAULT '',
  echeance TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS comptes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE, mdp TEXT, cree INTEGER, verifie INTEGER DEFAULT 0,
  admin INTEGER DEFAULT 0, alertes INTEGER DEFAULT 1, envoi TEXT DEFAULT '', prenom TEXT DEFAULT '', nom TEXT DEFAULT '',
  entreprise TEXT DEFAULT '', contact TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS photos(compte INTEGER PRIMARY KEY, version TEXT, image BLOB);
CREATE TABLE IF NOT EXISTS sessions(empreinte TEXT PRIMARY KEY, compte INTEGER, expire INTEGER);
CREATE TABLE IF NOT EXISTS liens(empreinte TEXT PRIMARY KEY, email TEXT, expire INTEGER);
CREATE TABLE IF NOT EXISTS visites(jour TEXT, plateforme TEXT, empreinte TEXT, PRIMARY KEY(jour, plateforme, empreinte));
CREATE TABLE IF NOT EXISTS pages(jour TEXT, plateforme TEXT, chemin TEXT, n INTEGER, PRIMARY KEY(jour, plateforme, chemin));
CREATE TABLE IF NOT EXISTS provenances(jour TEXT, plateforme TEXT, genre TEXT, nom TEXT, n INTEGER, PRIMARY KEY(jour, plateforme, genre, nom));
CREATE TABLE IF NOT EXISTS parcours(id TEXT PRIMARY KEY, plateforme TEXT, nom TEXT, url TEXT, attendu TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS taches(
  id TEXT PRIMARY KEY, plateforme TEXT, nom TEXT, frequence TEXT, jeton TEXT UNIQUE, dernier INTEGER, reussie INTEGER DEFAULT 1);
-- Relevés de l'ancien contrôle de sécurité, remplacé par l'audit complet.
DELETE FROM etats WHERE cle LIKE 'securite:%';
DELETE FROM alertes WHERE cle LIKE 'entetes:%' OR cle LIKE 'fuite:%' OR cle LIKE 'debug:%';
"""


class Base:
    """Une seule connexion, partagée par la surveillance et les requêtes web : le verrou empêche deux fils de s'y croiser."""

    def __init__(self, chemin):
        self.verrou = threading.RLock()
        self.cx = sqlite3.connect(chemin, isolation_level=None, check_same_thread=False)
        self.cx.row_factory = sqlite3.Row
        self.cx.executescript(SCHEMA)
        presentes = {r["name"] for r in self.cx.execute("PRAGMA table_info(plateformes)")}
        ajouts = {"stats": "TEXT DEFAULT ''", "cle_stats": "TEXT DEFAULT ''", "proprietaire": "INTEGER", "preuve": "INTEGER DEFAULT 0", "cle_cf": "TEXT DEFAULT ''",
                  "echeance": "TEXT DEFAULT ''"}
        for colonne in ajouts.keys() - presentes:  # bases créées avant le connecteur ou avant les comptes
            self.cx.execute(f"ALTER TABLE plateformes ADD COLUMN {colonne} {ajouts[colonne]}")
        presentes = {r["name"] for r in self.cx.execute("PRAGMA table_info(comptes)")}
        for colonne in {"prenom", "nom", "entreprise", "contact"} - presentes:
            self.cx.execute(f"ALTER TABLE comptes ADD COLUMN {colonne} TEXT DEFAULT ''")
        if "analyse" not in {r["name"] for r in self.cx.execute("PRAGMA table_info(alertes)")}:  # verdict de l'analyste
            self.cx.execute("ALTER TABLE alertes ADD COLUMN analyse TEXT DEFAULT ''")
        self.cx.execute("CREATE INDEX IF NOT EXISTS i_proprietaire ON plateformes(proprietaire)")

    def lire(self, sql, *args):
        with self.verrou:
            return [dict(r) for r in self.cx.execute(sql, args)]

    def un(self, sql, *args):
        with self.verrou:
            r = self.cx.execute(sql, args).fetchone()
            return r[0] if r else None

    def ecrire(self, sql, *args):
        with self.verrou:
            self.cx.execute(sql, args)

    @contextmanager
    def transaction(self):
        """Tout ou rien, et bien plus rapide pour des centaines de lignes. Ne rien attendre (await) à l'intérieur."""
        with self.verrou:
            self.cx.execute("BEGIN")
            try:
                yield
            except BaseException:
                self.cx.execute("ROLLBACK")
                raise
            self.cx.execute("COMMIT")

    def etat(self, cle, defaut=None):
        v = self.un("SELECT valeur FROM etats WHERE cle=?", cle)
        return json.loads(v) if v is not None else defaut

    def poser(self, cle, valeur):
        self.ecrire("INSERT OR REPLACE INTO etats VALUES(?,?,?)", cle, int(time.time()), json.dumps(valeur))

    def purger(self):
        limite = int(time.time()) - config.RETENTION_JOURS * 86400
        jour = time.strftime("%Y-%m-%d", time.localtime(limite))
        self.ecrire("DELETE FROM mesures WHERE ts<?", limite)
        self.ecrire("DELETE FROM series WHERE ts<?", limite)
        self.ecrire("DELETE FROM alertes WHERE fin<?", limite)
        self.ecrire("DELETE FROM visites WHERE jour<?", jour)
        self.ecrire("DELETE FROM pages WHERE jour<?", jour)
        self.ecrire("DELETE FROM provenances WHERE jour<?", jour)
        self.ecrire("DELETE FROM sessions WHERE expire<?", int(time.time()))
        self.ecrire("DELETE FROM liens WHERE expire<?", int(time.time()))
