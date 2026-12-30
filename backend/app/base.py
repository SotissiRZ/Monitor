"""Stockage SQLite. Aucune adresse IP de visiteur n'y est écrite, sauf celles citées dans une alerte."""
import json
import sqlite3
import time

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
  debut INTEGER, fin INTEGER, acquittee INTEGER DEFAULT 0, a_envoyer TEXT DEFAULT '', envoyee INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS i_alertes ON alertes(fin, debut);
CREATE TABLE IF NOT EXISTS plateformes(
  id TEXT PRIMARY KEY, nom TEXT, site TEXT, attendu_site TEXT, api TEXT, attendu_api TEXT, jeton TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS visites(jour TEXT, plateforme TEXT, empreinte TEXT, PRIMARY KEY(jour, plateforme, empreinte));
CREATE TABLE IF NOT EXISTS pages(jour TEXT, plateforme TEXT, chemin TEXT, n INTEGER, PRIMARY KEY(jour, plateforme, chemin));
"""


class Base:
    def __init__(self, chemin):
        self.cx = sqlite3.connect(chemin, isolation_level=None, check_same_thread=False)
        self.cx.row_factory = sqlite3.Row
        self.cx.executescript(SCHEMA)

    def lire(self, sql, *args):
        return [dict(r) for r in self.cx.execute(sql, args)]

    def un(self, sql, *args):
        r = self.cx.execute(sql, args).fetchone()
        return r[0] if r else None

    def ecrire(self, sql, *args):
        return self.cx.execute(sql, args)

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
