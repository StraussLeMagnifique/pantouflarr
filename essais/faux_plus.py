"""Les services facultatifs, en faux : Sonarr, Radarr, Prowlarr, qBittorrent, Shelfmark, une bibliothèque Calibre, un serveur mail, et les sites consultés (Refract, Apple Books, BnF, Wikidata)."""
import os
import re
import socketserver
import sqlite3
import threading
import time
import zipfile

from essais.faux import Faux, Monde, ident, iso, png, reglages
from pantouflarr.texte import norm

CLE = "cle-service"
GO = 2 ** 30
FR = "Il était une fois, dans une maison au bord de la mer, une femme qui lisait des histoires à tous les enfants du village, et personne ne savait pourquoi elle ne sortait jamais. "
EN = "Once upon a time there was a woman who lived in a house by the sea, and she would read stories to all of the children, but nobody in the village knew why she never went out. "


def faire_calibre(dossier, livres=()):
    """Une bibliothèque Calibre avec juste ce que l'app en lit."""
    os.makedirs(dossier, exist_ok=True)
    c = sqlite3.connect(dossier + "/metadata.db")
    c.executescript("""CREATE TABLE books(id INTEGER PRIMARY KEY, title TEXT, path TEXT, timestamp TEXT, series_index REAL);
      CREATE TABLE authors(id INTEGER PRIMARY KEY, name TEXT); CREATE TABLE books_authors_link(id INTEGER PRIMARY KEY, book INTEGER, author INTEGER);
      CREATE TABLE data(id INTEGER PRIMARY KEY, book INTEGER, format TEXT, name TEXT); CREATE TABLE languages(id INTEGER PRIMARY KEY, lang_code TEXT);
      CREATE TABLE books_languages_link(book INTEGER, lang_code INTEGER); CREATE TABLE series(id INTEGER PRIMARY KEY, name TEXT);
      CREATE TABLE books_series_link(book INTEGER, series INTEGER); CREATE TABLE comments(book INTEGER, text TEXT);
      INSERT INTO languages VALUES(1,'fra'),(2,'eng');""")
    c.commit()
    c.close()
    for x in livres:
        ajouter_livre(dossier, *x)


def ajouter_livre(dossier, titre, auteur, langue="fr", serie=None, tome=1, formats=("EPUB",)):
    c = sqlite3.connect(dossier + "/metadata.db")
    i = c.execute("SELECT COALESCE(max(id),0)+1 FROM books").fetchone()[0]
    d = f"{auteur}/{titre} ({i})"
    os.makedirs(f"{dossier}/{d}")
    c.execute("INSERT INTO books VALUES(?,?,?,?,?)", (i, titre, d, time.strftime("%Y-%m-%d %H:%M:%S+00:00", time.gmtime(time.time() - 86400 + i)), tome))
    c.execute("INSERT INTO authors VALUES(?,?)", (i, auteur))
    c.execute("INSERT INTO books_authors_link(book,author) VALUES(?,?)", (i, i))
    c.execute("INSERT INTO books_languages_link VALUES(?,1)", (i,))  # étiquette souvent fausse, comme en vrai
    c.execute("INSERT INTO comments VALUES(?,?)", (i, "<p>" + (EN if langue == "en" else FR) + "</p>"))
    if serie:
        c.execute("INSERT INTO series VALUES(?,?)", (i, serie))
        c.execute("INSERT INTO books_series_link VALUES(?,?)", (i, i))
    for f in formats:
        c.execute("INSERT INTO data(book,format,name) VALUES(?,?,?)", (i, f, "livre"))
        p = f"{dossier}/{d}/livre.{f.lower()}"
        if f == "EPUB":
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("page.xhtml", "<html><body><p>" + (EN if langue == "en" else FR) * 20 + "</p></body></html>")
        else:
            with open(p, "wb") as fichier:
                fichier.write(b"livre")
    with open(f"{dossier}/{d}/cover.jpg", "wb") as fichier:
        fichier.write(png(90 + i * 31 % 100, 70 + i * 47 % 90, 80 + i * 61 % 110))
    c.commit()
    c.close()
    return i


class Poste(socketserver.ThreadingTCPServer):
    """Un serveur mail qui garde ce qu'il reçoit."""
    daemon_threads = allow_reuse_address = True

    def __init__(self):
        self.mails = []
        super().__init__(("127.0.0.1", 0), Facteur)
        threading.Thread(target=self.serve_forever, args=(.02,), daemon=True).start()


class Facteur(socketserver.StreamRequestHandler):
    def handle(self):
        dire = lambda t: self.wfile.write(t.encode() + b"\r\n")
        dire("220 essai")
        a = None
        while ligne := self.rfile.readline():
            m = ligne.decode().strip()
            if m.upper().startswith("RCPT"):
                a = re.search(r"<(.*?)>", m)[1]
            if m.upper() == "DATA":
                dire("354 vas-y")
                corps = b""
                while (x := self.rfile.readline()) != b".\r\n":
                    corps += x
                self.server.mails.append((a, corps))
            if m.upper() == "QUIT":
                return dire("221 au revoir")
            dire("250 ok")


class MondeComplet(Monde):
    """En plus : films 20 (jamais vu), 21 (vu par Camille il y a 100 jours), 22 (favori de Léo), 23 (partage trop récent), 24 (partage un torrent avec 25, trop récent pour partir),
    série 30 dont les saisons 1 et 2 viennent du même torrent. Films 40 et série 10 : à venir."""

    TITRES = {**Monde.TITRES, ("movie", 20): "Les Oubliés du quai", ("movie", 21): "Un été sans fin", ("movie", 22): "Le Préféré", ("movie", 23): "Tout frais partagé", ("movie", 24): "Diptyque, première partie",
              ("movie", 25): "Diptyque, seconde partie", ("tv", 30): "La Vallée close", ("movie", 40): "Demain la neige"}
    AGES = {20: 200, 21: 300, 22: 250, 23: 120, 24: 220, 25: 10}

    def __init__(self, dossier):
        self.vues = {(2, ident(121)): {"Played": True, "LastPlayedDate": iso(100)}, (3, ident(122)): {"IsFavorite": True}}
        self.images = None
        super().__init__()
        for u in self.gens.values():
            u["Policy"]["EnableAllFolders"] = u["Name"] != "Camille"
        torrent = lambda jours, chemin: {"seeding_time": jours * 86400, "num_complete": 4, "content_path": chemin, "save_path": "/t"}
        self.torrents = {"a" * 40: torrent(50, "/t/oublies"), "b" * 40: torrent(90, "/t/ete"), "c" * 40: torrent(2, "/t/frais"), "d" * 40: torrent(60, "/t/diptyque"), "e" * 40: torrent(40, "/t/vallee"),
                         "f" * 40: {**torrent(45, "/t/oublies"), "num_complete": 1}}  # le même fichier, partagé ailleurs
        self.films = {n: {"id": 1000 + n, "tmdbId": n, "title": self.TITRES["movie", n], "hasFile": True, "sizeOnDisk": n * GO // 2} for n in (1, 3, 20, 21, 22, 23, 24, 25)}
        self.histoire = [("a" * 40, 20), ("b" * 40, 21), ("c" * 40, 23), ("d" * 40, 24), ("d" * 40, 25)]
        self.saisons = {1: [1, 2], 2: [3]}
        self.surveille = {1: True, 2: True}
        self.file = {"Sonarr": [], "Radarr": []}
        self.importes, self.commandes = {}, []
        un = lambda nom, fait, bas, haut, reste=8640000, fini=-1: {"name": nom, "state": "uploading" if fait == 1 else "downloading", "progress": fait, "dlspeed": bas, "upspeed": haut, "eta": reste, "size": 5 * GO, "completion_on": fini}
        self.direct = [un("Demain.la.neige.2026.MULTi.1080p", .62, 3000000, 0, 700), un("Les.Marees.S03E01.FRENCH", .08, 0, 0), un("Un.ete.sans.fin.2023.VFF", 1, 0, 1900000, fini=int(time.time()) - 90000), un("Le.Prefere.2021.MULTi", 1, 0, 500000, fini=int(time.time()) - 400000)]
        self.en_panne, self.remarche = {}, True
        self.refracts = []
        self.catalogue = [("Le Phare des ombres", "Jeanne Morel", FR, "Les Marins, tome 2"), ("La Côte sauvage", "Jeanne Morel", FR, None), ("Trois hivers", "Paul Rivet", FR, None)]
        self.sources, self.casiers = [], {}
        self.calibre = dossier + "/calibre"
        faire_calibre(self.calibre, [("Le Départ", "Jeanne Morel", "fr", "Les Marins", 1), ("The Long Road", "Ann Field", "en"), ("Un vieux manuel", "Paul Rivet", "fr", None, 1, ("PDF",)), ("Format rare", "Paul Rivet", "fr", None, 1, ("CBZ",))])
        self.poste = Poste()
        self.sonarr, self.radarr, self.prowlarr, self.qbit = Faux(self.rep_sonarr), Faux(self.rep_radarr), Faux(self.rep_prowlarr), Faux(self.rep_qbit)
        self.shelfmark, self.sites = Faux(self.rep_shelfmark), Faux(self.rep_sites)
        self.serveurs = [self.jf, self.seerr, self.sonarr, self.radarr, self.prowlarr, self.qbit, self.shelfmark, self.sites, self.poste]

    # --- Jellyfin et Seerr
    def items(self):
        vieux = [{"Id": ident(100 + n), "Type": "Movie", "Name": self.TITRES["movie", n], "ProviderIds": {"Tmdb": str(n)}, "DateCreated": iso(j)} for n, j in self.AGES.items() if n in self.films]
        eps = [{"Id": ident(1300 + n), "Type": "Episode", "Name": f"Épisode {n}", "SeriesId": ident(130), "SeriesName": "La Vallée close", "ParentIndexNumber": s, "IndexNumber": n, "DateCreated": iso(150)} for s, l in self.saisons.items() for n in l]
        return super().items() + vieux + eps + [{"Id": ident(130), "Type": "Series", "Name": "La Vallée close", "ProviderIds": {"Tmdb": "30"}, "DateCreated": iso(150)}]

    def chercher(self, q):
        l = super().chercher({k: v for k, v in q.items() if k != "Limit"})
        for x in l:
            if int(x["Id"], 16) >= 120 and not 1100 <= int(x["Id"], 16) < 1200:
                x["UserData"] = {"Played": False}
            if "userId" in q:
                x["UserData"] = {**x["UserData"], **self.vues.get((int(q["userId"], 16), x["Id"]), {})}
        if q.get("Filters") == "IsPlayed":
            l = [x for x in l if x["UserData"].get("Played")]
        return l[:int(q.get("Limit", 999))]

    def repondre_seerr(self, m, p, q, d, h):
        code, v = super().repondre_seerr(m, p, q, d, h)
        if self.images and isinstance(v, dict):
            for x in [v, *(v.get("results") or [])]:
                if "posterPath" in x:
                    x["posterPath"] = self.images
                if "backdropPath" in x:
                    x["backdropPath"] = self.images
        return code, v

    # --- Sonarr et Radarr
    def arr(self, nom, m, p, q, d, h):
        """Ce que les deux ont en commun."""
        if h.get("X-Api-Key") != CLE:
            return 401, None
        if p == "/system/status":
            return 200, {"version": "essai"}
        if p == "/rootfolder":
            return 200, [{"path": f"/disque/{nom}"}]
        if p == "/diskspace":
            return 200, [{"path": "/", "totalSpace": 10 * GO, "freeSpace": GO}, {"path": "/disque", "totalSpace": 1000 * GO, "freeSpace": 250 * GO}]
        if p == "/queue":
            return 200, {"records": self.file[nom]}
        if x := re.fullmatch(r"/queue/(\d+)", p):
            avant = len(self.file[nom])
            self.file[nom] = [y for y in self.file[nom] if y["id"] != int(x[1])]
            return (200, {}) if len(self.file[nom]) < avant else (404, {})
        if p == "/manualimport":
            return 200, self.importes.get(q.get("downloadId"), [])
        if p == "/command":
            self.commandes.append(d)
            self.file[nom] = [y for y in self.file[nom] if y.get("downloadId") != d["files"][0]["downloadId"]]
            return 201, {"id": 1, "status": "completed"}
        if p == "/indexer":
            return 200, [{"id": 3, "name": "Un tracker (Prowlarr)", "enableRss": True}]
        if p == "/indexer/test":
            return 200, {}
        return None

    def rep_radarr(self, m, p, q, d, h):
        p = p.removeprefix("/api/v3")
        if (r := self.arr("Radarr", m, p, q, d, h)):
            return r
        if p == "/calendar":
            return 200, [{"tmdbId": 40, "title": "Demain la neige", "digitalRelease": iso(-6), "hasFile": False}, {"tmdbId": 1, "title": "Le Grand Voyage", "physicalRelease": iso(-2), "hasFile": True}]
        if p == "/movie":
            return 200, list(self.films.values())
        if m == "DELETE" and (x := re.fullmatch(r"/movie/(\d+)", p)):
            assert q["deleteFiles"] == "true"
            self.films = {k: v for k, v in self.films.items() if v["id"] != int(x[1])}
            return 200, {}
        if p.startswith("/history"):
            l = [{"id": i, "eventType": "downloadFolderImported", "downloadId": t.upper(), "movieId": 1000 + n} for i, (t, n) in enumerate(self.histoire)]
            l += [{"id": 900 + i, "eventType": "downloadFolderImported", "downloadId": c["files"][0]["downloadId"], "movieId": 1} for i, c in enumerate(self.commandes)]
            l = [y for y in l if q.get("movieId") in (None, str(y["movieId"])) and q.get("downloadId") in (None, y["downloadId"])]
            return 200, l if p.endswith("/movie") else {"records": l}
        return 404, None

    def rep_sonarr(self, m, p, q, d, h):
        p = p.removeprefix("/api/v3")
        if (r := self.arr("Sonarr", m, p, q, d, h)):
            return r
        serie = {"id": 77, "tmdbId": 30, "title": "La Vallée close", "seasons": [{"seasonNumber": s, "monitored": self.surveille[s], "statistics": {"episodeFileCount": len(l), "sizeOnDisk": len(l) * 6 * GO}} for s, l in self.saisons.items()]}
        eps = [{"id": 700 + n, "episodeNumber": n, "seasonNumber": s} for s, l in self.saisons.items() for n in l]
        if p == "/calendar":
            return 200, [{"airDateUtc": iso(-3 - n), "seasonNumber": 3, "episodeNumber": n, "hasFile": False, "series": {"tmdbId": 10, "title": "Les Marées"}} for n in (1, 2)]
        if p == "/series":
            return 200, [serie]
        if p == "/series/77":
            if m == "PUT":
                self.surveille = {s["seasonNumber"]: s["monitored"] for s in d["seasons"]}
            return 200, serie
        if p == "/episode":
            return 200, [y for y in eps if str(y["seasonNumber"]) == q["seasonNumber"]]
        if p == "/episode/monitor":
            return 202, {}
        if p == "/episodefile":
            return 200, eps
        if p == "/episodefile/bulk":
            parti = {i - 700 for i in d["episodeFileIds"]}
            assert not any(self.surveille[s] for s, l in self.saisons.items() if parti & set(l)), "effacé avant d'arrêter la surveillance"
            self.saisons = {s: [n for n in l if n not in parti] for s, l in self.saisons.items()}
            return 200, {}
        if p.startswith("/history"):
            l = [{"id": n, "eventType": "downloadFolderImported", "downloadId": "E" * 40, "seriesId": 77, "episode": {"seasonNumber": s}} for s, k in self.saisons.items() for n in k]
            l = [y for y in l if q.get("seasonNumber") in (None, str(y["episode"]["seasonNumber"])) and q.get("downloadId") in (None, y["downloadId"])]
            return 200, l if p.endswith("/series") else {"records": l}
        return 404, None

    # --- Prowlarr et qBittorrent
    def rep_prowlarr(self, m, p, q, d, h):
        if h.get("X-Api-Key") != CLE:
            return 401, None
        p = p.removeprefix("/api/v1")
        if p == "/system/status":
            return 200, {}
        if p == "/indexerstatus":
            return 200, [{"indexerId": i, "initialFailure": iso(j), "disabledTill": iso(-1)} for i, j in self.en_panne.items()]
        if p == "/indexer":
            return 200, [{"id": 1, "name": "Un tracker", "enable": True}, {"id": 2, "name": "Un autre", "enable": True}]
        if p == "/indexer/1":
            return 200, {"id": 1, "name": "Un tracker"}
        if p == "/indexer/test":
            if not self.remarche:
                return 400, [{"errorMessage": "HTTP 403 Forbidden"}]
            self.en_panne.pop(d["id"], None)
            return 200, {}
        return 404, None

    def rep_qbit(self, m, p, q, d, h):
        p = p.removeprefix("/api/v2")
        if p == "/auth/login":
            return 200, "Ok." if d == {"username": "essai", "password": "secret"} else "Fails."
        if "SID=essai" not in (h.get("Cookie") or ""):
            return 403, "Forbidden"
        if p == "/app/version":
            return 200, "v5"
        if p == "/transfer/info":
            return 200, {"up_info_speed": 2400000, "dl_info_speed": 3000000, "connection_status": "connected"}
        if p == "/torrents/info" and q.get("filter"):
            etats = {"downloading": lambda x: x["progress"] < 1, "active": lambda x: x["upspeed"] or x["dlspeed"], "completed": lambda x: x["progress"] == 1}
            return 200, [x for x in self.direct if etats[q["filter"]](x)]
        if p == "/torrents/info":
            return 200, [{"hash": k, **v} for k, v in self.torrents.items()]
        if p == "/torrents/delete":
            assert d["deleteFiles"] == "true"
            for k in d["hashes"].split("|"):
                del self.torrents[k]
            return 200, ""
        return 404, ""

    # --- livres
    def rep_shelfmark(self, m, p, q, d, h):
        if h.get("X-Api-Key") != CLE:
            return 401, None
        if p == "/api/status":
            return 200, self.casiers
        if p == "/api/releases":
            return 200, {"releases": self.sources}
        if p == "/api/releases/download":
            self.casiers.setdefault("downloading", {})[d["source_id"]] = {"progress": 40}
            return 200, {"status": "queued"}
        return 404, None

    def rep_sites(self, m, p, q, d, h):
        """Tous les sites publics, à une seule adresse."""
        if p.startswith("/v1/"):
            self.refracts.append((m, p[3:], d))
            if h.get("Authorization") != "Bearer rfk_bonne":
                return 401, None
            if p.startswith("/v1/search/"):
                return 200, {"data": [{"ids": {"refract": "r1"}, "show": {"ids": {"refract": "s1"}}, "episode": {"season": int(q.get("season", 1)), "number": int(q.get("number", 1))}}]}
            return (404, {}) if m == "DELETE" else (200, {})
        if p == "/search":
            nu = lambda t: {x for x in norm(t).split() if x not in ("le", "la", "des", "du")}
            mots = nu(q["term"])
            l = [(i, t, a, r, s) for i, (t, a, r, s) in enumerate(self.catalogue, 1) if mots <= nu(f"{t} {a} {s or ''}")]
            return 200, {"results": [{"trackId": i, "trackName": f"{t} ({s})" if s else t, "artistName": a, "description": r, "genres": ["Romans et littérature"], "artworkUrl100": "https://is1-ssl.mzstatic.com/essai/100x100bb.jpg",
                                      "averageUserRating": 4.5, "userRatingCount": 12} for i, t, a, r, s in l]}
        if "customerreviews" in p:
            return 200, {"feed": {"entry": [{"title": {"label": f"Avis {n}"}, "content": {"label": FR}, "im:rating": {"label": str(n)}} for n in range(1, 6)]}}
        return 200, "" if p == "/bnf" else {"query": {"search": []}}

    def livre_arrive(self, source, *livre):
        """Shelfmark a fini, et Calibre a rangé le livre."""
        self.casiers.setdefault("complete", {})[source] = self.casiers["downloading"].pop(source)
        return ajouter_livre(self.calibre, *livre)


def brancher_sites(url):
    """Les sites publics sont remplacés par les faux, pour toute la durée du programme."""
    from pantouflarr import catalogue, suivi
    catalogue.APPLE, catalogue.BNF, catalogue.WIKIDATA, catalogue.PAUSE = url, url + "/bnf", url + "/wikidata", 0
    suivi.Suivi.refract_url = url + "/v1"


def complets(m, dossier, **plus):
    brancher_sites(m.sites.url)
    env = {f"PANTOUFLARR_{n}_URL": getattr(m, n.lower()).url for n in ("SONARR", "RADARR", "PROWLARR", "SHELFMARK")}
    env |= {f"PANTOUFLARR_{n}_CLE": CLE for n in ("SONARR", "RADARR", "PROWLARR", "SHELFMARK")}
    env |= {"PANTOUFLARR_QBITTORRENT_URL": m.qbit.url, "PANTOUFLARR_QBITTORRENT_NOM": "essai", "PANTOUFLARR_QBITTORRENT_MDP": "secret", "PANTOUFLARR_LIVRES_CALIBRE": m.calibre,
            "PANTOUFLARR_COURRIEL_SERVEUR": "127.0.0.1", "PANTOUFLARR_COURRIEL_PORT": str(m.poste.server_address[1]), "PANTOUFLARR_COURRIEL_DE": "maison@example.com"}
    return reglages(m, dossier, **{**env, **plus})
