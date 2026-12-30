"""The optional services, faked: Sonarr, Radarr, Prowlarr, qBittorrent, Shelfmark, a Calibre library, a mail server, and the sites consulted (Refract, Apple Books, BnF, Wikidata)."""
import os
import re
import socketserver
import sqlite3
import threading
import time
import zipfile

from tests.fake import Fake, World, ident, iso, png, settings
from pantouflarr.text import norm

KEY = "key-service"
GO = 2 ** 30
FR = "Il était une fois, dans une maison au bord de la mer, une femme qui lisait des histoires à tous les enfants du village, et personne ne savait pourquoi elle ne sortait jamais. "
EN = "Once upon a time there was a woman who lived in a house by the sea, and she would read stories to all of the children, but nobody in the village knew why she never went out. "


def make_calibre(folder, books=()):
    """A Calibre library with just what the app reads of it."""
    os.makedirs(folder, exist_ok=True)
    c = sqlite3.connect(folder + "/metadata.db")
    c.executescript("""CREATE TABLE books(id INTEGER PRIMARY KEY, title TEXT, path TEXT, timestamp TEXT, series_index REAL);
      CREATE TABLE authors(id INTEGER PRIMARY KEY, name TEXT); CREATE TABLE books_authors_link(id INTEGER PRIMARY KEY, book INTEGER, author INTEGER);
      CREATE TABLE data(id INTEGER PRIMARY KEY, book INTEGER, format TEXT, name TEXT); CREATE TABLE languages(id INTEGER PRIMARY KEY, lang_code TEXT);
      CREATE TABLE books_languages_link(book INTEGER, lang_code INTEGER); CREATE TABLE series(id INTEGER PRIMARY KEY, name TEXT);
      CREATE TABLE books_series_link(book INTEGER, series INTEGER); CREATE TABLE comments(book INTEGER, text TEXT);
      INSERT INTO languages VALUES(1,'fra'),(2,'eng');""")
    c.commit()
    c.close()
    for x in books:
        add_book(folder, *x)


def add_book(folder, title, author, language="fr", show=None, volume=1, formats=("EPUB",)):
    c = sqlite3.connect(folder + "/metadata.db")
    i = c.execute("SELECT COALESCE(max(id),0)+1 FROM books").fetchone()[0]
    d = f"{author}/{title} ({i})"
    os.makedirs(f"{folder}/{d}")
    c.execute("INSERT INTO books VALUES(?,?,?,?,?)", (i, title, d, time.strftime("%Y-%m-%d %H:%M:%S+00:00", time.gmtime(time.time() - 86400 + i)), volume))
    c.execute("INSERT INTO authors VALUES(?,?)", (i, author))
    c.execute("INSERT INTO books_authors_link(book,author) VALUES(?,?)", (i, i))
    c.execute("INSERT INTO books_languages_link VALUES(?,1)", (i,))  # label often wrong, as in real life
    c.execute("INSERT INTO comments VALUES(?,?)", (i, "<p>" + (EN if language == "en" else FR) + "</p>"))
    if show:
        c.execute("INSERT INTO series VALUES(?,?)", (i, show))
        c.execute("INSERT INTO books_series_link VALUES(?,?)", (i, i))
    for f in formats:
        c.execute("INSERT INTO data(book,format,name) VALUES(?,?,?)", (i, f, "book"))
        p = f"{folder}/{d}/book.{f.lower()}"
        if f == "EPUB":
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("page.xhtml", "<html><body><p>" + (EN if language == "en" else FR) * 20 + "</p></body></html>")
        else:
            with open(p, "wb") as file:
                file.write(b"livre")
    with open(f"{folder}/{d}/cover.jpg", "wb") as file:
        file.write(png(90 + i * 31 % 100, 70 + i * 47 % 90, 80 + i * 61 % 110))
    c.commit()
    c.close()
    return i


class Mailbox(socketserver.ThreadingTCPServer):
    """A mail server that keeps what it receives."""
    daemon_threads = allow_reuse_address = True

    def __init__(self):
        self.mails = []
        super().__init__(("127.0.0.1", 0), Postman)
        threading.Thread(target=self.serve_forever, args=(.02,), daemon=True).start()


class Postman(socketserver.StreamRequestHandler):
    def handle(self):
        tell = lambda t: self.wfile.write(t.encode() + b"\r\n")
        tell("220 trial")
        a = None
        while row := self.rfile.readline():
            m = row.decode().strip()
            if m.upper().startswith("RCPT"):
                a = re.search(r"<(.*?)>", m)[1]
            if m.upper() == "DATA":
                tell("354 go on")
                body = b""
                while (x := self.rfile.readline()) != b".\r\n":
                    body += x
                self.server.mails.append((a, body))
            if m.upper() == "QUIT":
                return tell("221 goodbye")
            tell("250 ok")


class FullWorld(World):
    """In addition: films 20 (never watched), 21 (watched by Camille 100 days ago), 22 (Léo's favourite), 23 (sharing too recent), 24 (shares a torrent with 25, too recent to go),
    show 30 whose seasons 1 and 2 come from the same torrent. Film 40 and show 10: upcoming."""

    TITLES = {**World.TITLES, ("movie", 20): "Forgotten on the Quay", ("movie", 21): "Endless Summer", ("movie", 22): "The Favourite One", ("movie", 23): "Freshly Shared", ("movie", 24): "Diptych, Part One",
              ("movie", 25): "Diptych, Part Two", ("tv", 30): "The Closed Valley", ("movie", 40): "Snow Tomorrow"}
    AGES = {20: 200, 21: 300, 22: 250, 23: 120, 24: 220, 25: 10}

    def __init__(self, folder):
        self.views = {(2, ident(121)): {"Played": True, "LastPlayedDate": iso(100)}, (3, ident(122)): {"IsFavorite": True}}
        self.images = None
        super().__init__()
        for u in self.people.values():
            u["Policy"]["EnableAllFolders"] = u["Name"] != "Camille"
        torrent = lambda days, path: {"seeding_time": days * 86400, "num_complete": 4, "content_path": path, "save_path": "/t"}
        self.torrents = {"a" * 40: torrent(50, "/t/oublies"), "b" * 40: torrent(90, "/t/ete"), "c" * 40: torrent(2, "/t/frais"), "d" * 40: torrent(60, "/t/diptyque"), "e" * 40: torrent(40, "/t/vallee"),
                         "f" * 40: {**torrent(45, "/t/oublies"), "num_complete": 1}}  # the same file, shared elsewhere
        self.films = {n: {"id": 1000 + n, "tmdbId": n, "title": self.TITLES["movie", n], "hasFile": True, "sizeOnDisk": n * GO // 2} for n in (1, 3, 20, 21, 22, 23, 24, 25)}
        self.story = [("a" * 40, 20), ("b" * 40, 21), ("c" * 40, 23), ("d" * 40, 24), ("d" * 40, 25)]
        self.seasons = {1: [1, 2], 2: [3]}
        self.monitored = {1: True, 2: True}
        self.file = {"Sonarr": [], "Radarr": []}
        self.imported, self.commands = {}, []
        one = lambda name, done, low, top, left=8640000, finished=-1: {"name": name, "state": "uploading" if done == 1 else "downloading", "progress": done, "dlspeed": low, "upspeed": top, "eta": left, "size": 5 * GO, "completion_on": finished}
        self.direct = [one("Snow.Tomorrow.2026.MULTi.1080p", .62, 3000000, 0, 700), one("The.Tides.S03E01.FRENCH", .08, 0, 0), one("Endless.Summer.2023.VFF", 1, 0, 1900000, finished=int(time.time()) - 90000), one("The.Favourite.2021.MULTi", 1, 0, 500000, finished=int(time.time()) - 400000)]
        self.down, self.back = {}, True
        self.refracts = []
        self.catalog = [("Le Phare des ombres", "Jeanne Morel", FR, "Les Marins, tome 2"), ("La Côte sauvage", "Jeanne Morel", FR, None), ("Trois hivers", "Paul Rivet", FR, None)]
        self.sources, self.buckets = [], {}
        self.calibre = folder + "/calibre"
        make_calibre(self.calibre, [("Le Départ", "Jeanne Morel", "fr", "Les Marins", 1), ("The Long Road", "Ann Field", "en"), ("Un vieux manuel", "Paul Rivet", "fr", None, 1, ("PDF",)), ("Format rare", "Paul Rivet", "fr", None, 1, ("CBZ",))])
        self.mailbox = Mailbox()
        self.sonarr, self.radarr, self.prowlarr, self.qbit = Fake(self.rep_sonarr), Fake(self.rep_radarr), Fake(self.rep_prowlarr), Fake(self.rep_qbit)
        self.shelfmark, self.sites = Fake(self.rep_shelfmark), Fake(self.rep_sites)
        self.servers = [self.jf, self.seerr, self.sonarr, self.radarr, self.prowlarr, self.qbit, self.shelfmark, self.sites, self.mailbox]

    # --- Jellyfin and Seerr
    def items(self):
        old = [{"Id": ident(100 + n), "Type": "Movie", "Name": self.TITLES["movie", n], "ProviderIds": {"Tmdb": str(n)}, "DateCreated": iso(j)} for n, j in self.AGES.items() if n in self.films]
        eps = [{"Id": ident(1300 + n), "Type": "Episode", "Name": f"Épisode {n}", "SeriesId": ident(130), "SeriesName": "The Closed Valley", "ParentIndexNumber": s, "IndexNumber": n, "DateCreated": iso(150)} for s, l in self.seasons.items() for n in l]
        return super().items() + old + eps + [{"Id": ident(130), "Type": "Series", "Name": "The Closed Valley", "ProviderIds": {"Tmdb": "30"}, "DateCreated": iso(150)}]

    def search(self, q):
        l = super().search({k: v for k, v in q.items() if k != "Limit"})
        for x in l:
            if int(x["Id"], 16) >= 120 and not 1100 <= int(x["Id"], 16) < 1200:
                x["UserData"] = {"Played": False}
            if "userId" in q:
                x["UserData"] = {**x["UserData"], **self.views.get((int(q["userId"], 16), x["Id"]), {})}
        if q.get("Filters") == "IsPlayed":
            l = [x for x in l if x["UserData"].get("Played")]
        return l[:int(q.get("Limit", 999))]

    def answer_seerr(self, m, p, q, d, h):
        code, v = super().answer_seerr(m, p, q, d, h)
        if self.images and isinstance(v, dict):
            for x in [v, *(v.get("results") or [])]:
                if "posterPath" in x:
                    x["posterPath"] = self.images
                if "backdropPath" in x:
                    x["backdropPath"] = self.images
        return code, v

    # --- Sonarr and Radarr
    def arr(self, name, m, p, q, d, h):
        """What both have in common."""
        if h.get("X-Api-Key") != KEY:
            return 401, None
        if p == "/system/status":
            return 200, {"version": "trial"}
        if p == "/rootfolder":
            return 200, [{"path": f"/disk/{name}"}]
        if p == "/diskspace":
            return 200, [{"path": "/", "totalSpace": 10 * GO, "freeSpace": GO}, {"path": "/disk", "totalSpace": 1000 * GO, "freeSpace": 250 * GO}]
        if p == "/queue":
            return 200, {"records": self.file[name]}
        if x := re.fullmatch(r"/queue/(\d+)", p):
            before = len(self.file[name])
            self.file[name] = [y for y in self.file[name] if y["id"] != int(x[1])]
            return (200, {}) if len(self.file[name]) < before else (404, {})
        if p == "/manualimport":
            return 200, self.imported.get(q.get("downloadId"), [])
        if p == "/command":
            self.commands.append(d)
            self.file[name] = [y for y in self.file[name] if y.get("downloadId") != d["files"][0]["downloadId"]]
            return 201, {"id": 1, "status": "completed"}
        if p == "/indexer":
            return 200, [{"id": 3, "name": "A tracker (Prowlarr)", "enableRss": True}]
        if p == "/indexer/test":
            return 200, {}
        return None

    def rep_radarr(self, m, p, q, d, h):
        p = p.removeprefix("/api/v3")
        if (r := self.arr("Radarr", m, p, q, d, h)):
            return r
        if p == "/calendar":
            return 200, [{"tmdbId": 40, "title": "Snow Tomorrow", "digitalRelease": iso(-6), "hasFile": False}, {"tmdbId": 1, "title": "The Long Voyage", "physicalRelease": iso(-2), "hasFile": True}]
        if p == "/movie":
            return 200, list(self.films.values())
        if m == "DELETE" and (x := re.fullmatch(r"/movie/(\d+)", p)):
            assert q["deleteFiles"] == "true"
            self.films = {k: v for k, v in self.films.items() if v["id"] != int(x[1])}
            return 200, {}
        if p.startswith("/history"):
            l = [{"id": i, "eventType": "downloadFolderImported", "downloadId": t.upper(), "movieId": 1000 + n} for i, (t, n) in enumerate(self.story)]
            l += [{"id": 900 + i, "eventType": "downloadFolderImported", "downloadId": c["files"][0]["downloadId"], "movieId": 1} for i, c in enumerate(self.commands)]
            l = [y for y in l if q.get("movieId") in (None, str(y["movieId"])) and q.get("downloadId") in (None, y["downloadId"])]
            return 200, l if p.endswith("/movie") else {"records": l}
        return 404, None

    def rep_sonarr(self, m, p, q, d, h):
        p = p.removeprefix("/api/v3")
        if (r := self.arr("Sonarr", m, p, q, d, h)):
            return r
        show = {"id": 77, "tmdbId": 30, "title": "The Closed Valley", "seasons": [{"seasonNumber": s, "monitored": self.monitored[s], "statistics": {"episodeFileCount": len(l), "sizeOnDisk": len(l) * 6 * GO}} for s, l in self.seasons.items()]}
        eps = [{"id": 700 + n, "episodeNumber": n, "seasonNumber": s} for s, l in self.seasons.items() for n in l]
        if p == "/calendar":
            return 200, [{"airDateUtc": iso(-3 - n), "seasonNumber": 3, "episodeNumber": n, "hasFile": False, "series": {"tmdbId": 10, "title": "The Tides"}} for n in (1, 2)]
        if p == "/series":
            return 200, [show]
        if p == "/series/77":
            if m == "PUT":
                self.monitored = {s["seasonNumber"]: s["monitored"] for s in d["seasons"]}
            return 200, show
        if p == "/episode":
            return 200, [y for y in eps if str(y["seasonNumber"]) == q["seasonNumber"]]
        if p == "/episode/monitor":
            return 202, {}
        if p == "/episodefile":
            return 200, eps
        if p == "/episodefile/bulk":
            gone = {i - 700 for i in d["episodeFileIds"]}
            assert not any(self.monitored[s] for s, l in self.seasons.items() if gone & set(l)), "deleted before monitoring was stopped"
            self.seasons = {s: [n for n in l if n not in gone] for s, l in self.seasons.items()}
            return 200, {}
        if p.startswith("/history"):
            l = [{"id": n, "eventType": "downloadFolderImported", "downloadId": "E" * 40, "seriesId": 77, "episode": {"seasonNumber": s}} for s, k in self.seasons.items() for n in k]
            l = [y for y in l if q.get("seasonNumber") in (None, str(y["episode"]["seasonNumber"])) and q.get("downloadId") in (None, y["downloadId"])]
            return 200, l if p.endswith("/series") else {"records": l}
        return 404, None

    # --- Prowlarr and qBittorrent
    def rep_prowlarr(self, m, p, q, d, h):
        if h.get("X-Api-Key") != KEY:
            return 401, None
        p = p.removeprefix("/api/v1")
        if p == "/system/status":
            return 200, {}
        if p == "/indexerstatus":
            return 200, [{"indexerId": i, "initialFailure": iso(j), "disabledTill": iso(-1)} for i, j in self.down.items()]
        if p == "/indexer":
            return 200, [{"id": 1, "name": "A tracker", "enable": True}, {"id": 2, "name": "Another", "enable": True}]
        if p == "/indexer/1":
            return 200, {"id": 1, "name": "A tracker"}
        if p == "/indexer/test":
            if not self.back:
                return 400, [{"errorMessage": "HTTP 403 Forbidden"}]
            self.down.pop(d["id"], None)
            return 200, {}
        return 404, None

    def rep_qbit(self, m, p, q, d, h):
        p = p.removeprefix("/api/v2")
        if p == "/auth/login":
            return 200, "Ok." if d == {"username": "trial", "password": "secret"} else "Fails."
        if "SID=trial" not in (h.get("Cookie") or ""):
            return 403, "Forbidden"
        if p == "/app/version":
            return 200, "v5"
        if p == "/transfer/info":
            return 200, {"up_info_speed": 2400000, "dl_info_speed": 3000000, "connection_status": "connected"}
        if p == "/torrents/info" and q.get("filter"):
            states = {"downloading": lambda x: x["progress"] < 1, "active": lambda x: x["upspeed"] or x["dlspeed"], "completed": lambda x: x["progress"] == 1}
            return 200, [x for x in self.direct if states[q["filter"]](x)]
        if p == "/torrents/info":
            return 200, [{"hash": k, **v} for k, v in self.torrents.items()]
        if p == "/torrents/delete":
            assert d["deleteFiles"] == "true"
            for k in d["hashes"].split("|"):
                del self.torrents[k]
            return 200, ""
        return 404, ""

    # --- books
    def rep_shelfmark(self, m, p, q, d, h):
        if h.get("X-Api-Key") != KEY:
            return 401, None
        if p == "/api/status":
            return 200, self.buckets
        if p == "/api/releases":
            return 200, {"releases": self.sources}
        if p == "/api/releases/download":
            self.buckets.setdefault("downloading", {})[d["source_id"]] = {"progress": 40}
            return 200, {"status": "queued"}
        return 404, None

    def rep_sites(self, m, p, q, d, h):
        """All the public sites, at a single address."""
        if p.startswith("/v1/"):
            self.refracts.append((m, p[3:], d))
            if h.get("Authorization") != "Bearer rfk_good":
                return 401, None
            if p.startswith("/v1/search/"):
                return 200, {"data": [{"ids": {"refract": "r1"}, "show": {"ids": {"refract": "s1"}}, "episode": {"season": int(q.get("season", 1)), "number": int(q.get("number", 1))}}]}
            return (404, {}) if m == "DELETE" else (200, {})
        if p == "/search":
            nu = lambda t: {x for x in norm(t).split() if x not in ("le", "available", "of", "du")}
            words = nu(q["term"])
            l = [(i, t, a, r, s) for i, (t, a, r, s) in enumerate(self.catalog, 1) if words <= nu(f"{t} {a} {s or ''}")]
            return 200, {"results": [{"trackId": i, "trackName": f"{t} ({s})" if s else t, "artistName": a, "description": r, "genres": ["Romans et littérature"], "artworkUrl100": "https://is1-ssl.mzstatic.com/essai/100x100bb.jpg",
                                      "averageUserRating": 4.5, "userRatingCount": 12} for i, t, a, r, s in l]}
        if "customerreviews" in p:
            return 200, {"feed": {"entry": [{"title": {"label": f"Reviews {n}"}, "content": {"label": FR}, "im:rating": {"label": str(n)}} for n in range(1, 6)]}}
        return 200, "" if p == "/bnf" else {"query": {"search": []}}

    def book_arrived(self, source, *book):
        """Shelfmark is done, and Calibre has filed the book."""
        self.buckets.setdefault("complete", {})[source] = self.buckets["downloading"].pop(source)
        return add_book(self.calibre, *book)


def connect_sites(url):
    """The public sites are replaced by the fake ones, for the whole life of the program."""
    from pantouflarr import catalog, tracking
    catalog.APPLE, catalog.BNF, catalog.WIKIDATA, catalog.PAUSE = url, url + "/bnf", url + "/wikidata", 0
    tracking.Tracking.refract_url = url + "/v1"


def complete(m, folder, **more):
    connect_sites(m.sites.url)
    env = {f"PANTOUFLARR_{n}_URL": getattr(m, n.lower()).url for n in ("SONARR", "RADARR", "PROWLARR", "SHELFMARK")}
    env |= {f"PANTOUFLARR_{n}_KEY": KEY for n in ("SONARR", "RADARR", "PROWLARR", "SHELFMARK")}
    env |= {"PANTOUFLARR_QBITTORRENT_URL": m.qbit.url, "PANTOUFLARR_QBITTORRENT_NAME": "trial", "PANTOUFLARR_QBITTORRENT_PASSWORD": "secret", "PANTOUFLARR_BOOKS_CALIBRE": m.calibre,
            "PANTOUFLARR_MAIL_SERVER": "127.0.0.1", "PANTOUFLARR_MAIL_PORT": str(m.mailbox.server_address[1]), "PANTOUFLARR_MAIL_FROM": "home@example.com"}
    return settings(m, folder, **{**env, **more})
