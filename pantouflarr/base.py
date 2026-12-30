"""La base SQLite : une seule connexion, partagée entre les fils par un verrou."""
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS session(jeton TEXT PRIMARY KEY, vue REAL, nom TEXT, jf TEXT, cle TEXT, admin INTEGER);
CREATE TABLE IF NOT EXISTS titre(cle TEXT PRIMARY KEY, contenu TEXT, quand REAL);
CREATE TABLE IF NOT EXISTS invitation(code TEXT PRIMARY KEY, cree REAL, fin REAL, auto INTEGER, utilise REAL, nom TEXT);
CREATE TABLE IF NOT EXISTS abonne(point TEXT PRIMARY KEY, p256dh TEXT, auth TEXT, jeton TEXT, demandes TEXT NOT NULL DEFAULT 'miennes');
CREATE TABLE IF NOT EXISTS alerte(cle TEXT PRIMARY KEY, titre TEXT, vu REAL, dit REAL);
CREATE TABLE IF NOT EXISTS compte(qui TEXT PRIMARY KEY, letterboxd TEXT, refract TEXT, rappel INTEGER NOT NULL DEFAULT 1, debut REAL);
CREATE TABLE IF NOT EXISTS vu(qui TEXT, cle TEXT, quand REAL, detecte REAL, dit REAL, etat TEXT, revu INTEGER, fini REAL, PRIMARY KEY(qui, cle));
CREATE TABLE IF NOT EXISTS donnee(qui TEXT, cle TEXT, note INTEGER, PRIMARY KEY(qui, cle));
CREATE TABLE IF NOT EXISTS mesure(jour TEXT PRIMARY KEY, pris INTEGER);
CREATE TABLE IF NOT EXISTS catalogue(id TEXT PRIMARY KEY, titre TEXT, auteur TEXT, serie TEXT, tome INTEGER, resume TEXT, genre TEXT, image TEXT);
CREATE TABLE IF NOT EXISTS memoire(genre TEXT, cle TEXT, contenu TEXT, quand REAL, PRIMARY KEY(genre, cle));
CREATE TABLE IF NOT EXISTS envoi(qui TEXT, livre INTEGER, quand REAL, PRIMARY KEY(qui, livre));
CREATE TABLE IF NOT EXISTS liseuse(qui TEXT PRIMARY KEY, mail TEXT);
CREATE TABLE IF NOT EXISTS livre_demande(id INTEGER PRIMARY KEY AUTOINCREMENT, qui TEXT, nom TEXT, item TEXT, langue TEXT, etat TEXT, pct INTEGER DEFAULT 0, tache TEXT,
  deja TEXT DEFAULT '[]', auto INTEGER DEFAULT 0, livre INTEGER, base INTEGER, message TEXT DEFAULT '', creee REAL, change REAL, prochain REAL DEFAULT 0, nuits INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS arrivee(cle TEXT PRIMARY KEY, vu REAL, dit REAL, qui, nom TEXT);
"""


class Base:
    def __init__(self, chemin):
        self.c = sqlite3.connect(chemin, check_same_thread=False, timeout=30)
        self.c.row_factory, self.verrou = sqlite3.Row, threading.RLock()
        self.c.executescript(SCHEMA)

    def un(self, q, *a):
        with self.verrou:
            r = self.c.execute(q, a).fetchone()
            return dict(r) if r else None

    def tous(self, q, *a):
        with self.verrou:
            return [dict(r) for r in self.c.execute(q, a).fetchall()]

    def ecrire(self, q, *a):
        with self.verrou, self.c:
            return self.c.execute(q, a).rowcount

    def ecrire_tous(self, q, l):
        with self.verrou, self.c:
            self.c.executemany(q, l)
