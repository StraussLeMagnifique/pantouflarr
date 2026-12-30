"""The SQLite database: a single connection, shared between threads through a lock."""
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS session(token TEXT PRIMARY KEY, last_seen REAL, name TEXT, jf TEXT, key TEXT, admin INTEGER);
CREATE TABLE IF NOT EXISTS title(key TEXT PRIMARY KEY, content TEXT, at REAL);
CREATE TABLE IF NOT EXISTS invitation(code TEXT PRIMARY KEY, created REAL, ends REAL, auto INTEGER, used_at REAL, name TEXT);
CREATE TABLE IF NOT EXISTS subscriber(endpoint TEXT PRIMARY KEY, p256dh TEXT, auth TEXT, token TEXT, requests TEXT NOT NULL DEFAULT 'mine');
CREATE TABLE IF NOT EXISTS alert(key TEXT PRIMARY KEY, title TEXT, seen REAL, said REAL);
CREATE TABLE IF NOT EXISTS account(who TEXT PRIMARY KEY, letterboxd TEXT, refract TEXT, reminder INTEGER NOT NULL DEFAULT 1, start REAL);
CREATE TABLE IF NOT EXISTS seen(who TEXT, key TEXT, at REAL, detected REAL, said REAL, state TEXT, rewatch INTEGER, finished REAL, PRIMARY KEY(who, key));
CREATE TABLE IF NOT EXISTS given(who TEXT, key TEXT, rating INTEGER, PRIMARY KEY(who, key));
CREATE TABLE IF NOT EXISTS measure(day TEXT PRIMARY KEY, used INTEGER);
CREATE TABLE IF NOT EXISTS catalog(id TEXT PRIMARY KEY, title TEXT, author TEXT, series TEXT, volume INTEGER, summary TEXT, kind TEXT, image TEXT);
CREATE TABLE IF NOT EXISTS cache(kind TEXT, key TEXT, content TEXT, at REAL, PRIMARY KEY(kind, key));
CREATE TABLE IF NOT EXISTS sending(who TEXT, book INTEGER, at REAL, PRIMARY KEY(who, book));
CREATE TABLE IF NOT EXISTS ereader(who TEXT PRIMARY KEY, mail TEXT);
CREATE TABLE IF NOT EXISTS book_request(id INTEGER PRIMARY KEY AUTOINCREMENT, who TEXT, name TEXT, item TEXT, language TEXT, state TEXT, pct INTEGER DEFAULT 0, task TEXT,
  already TEXT DEFAULT '[]', auto INTEGER DEFAULT 0, book INTEGER, base INTEGER, message TEXT DEFAULT '', created REAL, change REAL, next REAL DEFAULT 0, nights INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS arrival(key TEXT PRIMARY KEY, seen REAL, said REAL, who, name TEXT);
"""


class Database:
    def __init__(self, path):
        self.c = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.c.row_factory, self.lock = sqlite3.Row, threading.RLock()
        self.c.executescript(SCHEMA)

    def one(self, q, *a):
        with self.lock:
            r = self.c.execute(q, a).fetchone()
            return dict(r) if r else None

    def all(self, q, *a):
        with self.lock:
            return [dict(r) for r in self.c.execute(q, a).fetchall()]

    def write(self, q, *a):
        with self.lock, self.c:
            return self.c.execute(q, a).rowcount

    def write_all(self, q, l):
        with self.lock, self.c:
            self.c.executemany(q, l)
