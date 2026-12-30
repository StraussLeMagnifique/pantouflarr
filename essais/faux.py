"""Un faux Jellyfin et un faux Seerr, en mémoire : les essais ne touchent aucun vrai service.

Lancé seul (python3 -m essais.faux), il ouvre une démonstration complète sur http://127.0.0.1:8787/ : comptes « admin » et « Camille », mot de passe « pantoufle ».
Avec --simple, seulement Jellyfin et Seerr, sans les services facultatifs de `faux_plus.py`.
"""
import json
import re
import struct
import threading
import time
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CLE_JF, CLE_SEERR, MDP = "cle-jellyfin", "cle-seerr", "pantoufle"


def ident(n):
    return f"{n:032x}"


def iso(jours):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - jours * 86400))


def png(r, v, b):
    """Une image unie, à la place des affiches."""
    bloc = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", struct.pack(">IIBBBBB", 2, 3, 8, 2, 0, 0, 0)) + bloc(b"IDAT", zlib.compress((b"\0" + bytes((r, v, b)) * 2) * 3)) + bloc(b"IEND", b"")


class Faux(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, repondre):
        self.repondre, self.recus, self.coupe = repondre, [], False
        super().__init__(("127.0.0.1", 0), Reponse)
        self.url = f"http://127.0.0.1:{self.server_port}"
        threading.Thread(target=self.serve_forever, args=(.02,), daemon=True).start()


class Reponse(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def tout(self):
        u, n = urllib.parse.urlsplit(self.path), int(self.headers.get("Content-Length") or 0)
        brut = self.rfile.read(n)
        d = dict(urllib.parse.parse_qsl(brut.decode())) if "form" in (self.headers.get("Content-Type") or "") else json.loads(brut or b"null")
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        self.server.recus.append((self.command, u.path, q, d, self.headers.get("X-Api-User")))
        code, v = (503, None) if self.server.coupe else self.server.repondre(self.command, u.path, q, d, self.headers)
        genre, corps = ("image/png", v) if isinstance(v, bytes) else ("text/plain; charset=utf-8", v.encode()) if isinstance(v, str) else ("application/json", b"" if v is None else json.dumps(v).encode())
        self.send_response(code)
        self.send_header("Content-Type", genre)
        self.send_header("Content-Length", str(len(corps)))
        if u.path.endswith("/auth/login") and v == "Ok.":
            self.send_header("Set-Cookie", "SID=essai; path=/")
        self.end_headers()
        self.wfile.write(corps)

    do_GET = do_POST = do_PUT = do_DELETE = tout


class Monde:
    """Deux services et ce qu'ils contiennent : films 1 (présent) et 2 (absent), film 3 (présent, bibliothèque fermée à Camille), série 10 (saison 1 présente, 2 absente)."""

    TITRES = {("movie", 1): "Le Grand Voyage", ("movie", 2): "La Nuit des phares", ("movie", 3): "Soirée réservée", ("tv", 10): "Les Marées"}

    def __init__(self):
        self.gens = {}
        self.jetons, self.mdps, self.seerr_gens, self.demandes, self.lectures = {}, {}, {}, [], []
        for i, (nom, admin) in enumerate((("admin", True), ("Camille", False), ("Léo", False)), 1):
            self.compte(ident(i), nom, admin)
            self.seerr_gens[i] = {"id": i, "displayName": nom, "jellyfinUserId": ident(i), "permissions": 2 if admin else 32}
        self.demander(2, "tv", 10, [2], 1)
        self.demander(3, "movie", 2, [], 1)
        self.demander(2, "movie", 1, [], 5)
        self.episodes = [1, 2, 3]
        self.jf, self.seerr = Faux(self.jellyfin), Faux(self.repondre_seerr)

    def compte(self, i, nom, admin=False):
        self.gens[i] = {"Id": i, "Name": nom, "Policy": {"IsAdministrator": admin, "IsDisabled": False}, "LastActivityDate": iso(1)}
        self.mdps[i] = MDP

    def demander(self, qui, genre, tmdb, saisons, statut):
        r = {"id": len(self.demandes) + 1, "type": genre, "status": statut, "createdAt": iso(len(self.demandes)), "media": {"tmdbId": tmdb, "status": 5 if statut == 5 else 3},
             "requestedBy": {k: self.seerr_gens[qui][k] for k in ("id", "displayName")}, "seasons": [{"seasonNumber": s} for s in saisons]}
        self.demandes.append(r)
        return r

    # --- Jellyfin
    def items(self):
        film = lambda n, j: {"Id": ident(100 + n), "Type": "Movie", "Name": self.TITRES["movie", n], "ProviderIds": {"Tmdb": str(n)}, "DateCreated": iso(j)}
        eps = [{"Id": ident(1100 + n), "Type": "Episode", "Name": f"Épisode {n}", "SeriesId": ident(110), "SeriesName": "Les Marées", "ParentIndexNumber": 1, "IndexNumber": n, "DateCreated": iso(3)} for n in self.episodes]
        return [film(1, 1), film(3, 2), *eps, {"Id": ident(110), "Type": "Series", "Name": "Les Marées", "ProviderIds": {"Tmdb": "10"}, "DateCreated": iso(3)}]

    def jellyfin(self, m, p, q, d, h):
        if p == "/Users/AuthenticateByName":
            u = next((u for u in self.gens.values() if u["Name"] == d["Username"]), None)
            if not u or self.mdps[u["Id"]] != d["Pw"] or u["Policy"]["IsDisabled"]:
                return 401, None
            j = f"jeton-{len(self.jetons)}"
            self.jetons[j] = u["Id"]
            return 200, {"User": u, "AccessToken": j}
        cle = (re.search(r'Token="([^"]*)"', h.get("Authorization") or "") or [None, ""])[1]
        if cle != CLE_JF and cle not in self.jetons:
            return 401, None
        if p == "/Users/Me":
            return 200, self.gens[self.jetons[cle]]
        if p == "/Sessions/Logout":
            self.jetons.pop(cle, None)
            return 204, None
        if cle != CLE_JF:
            return 403, None
        if p == "/System/Info":
            return 200, {"Version": "essai"}
        if p == "/Users":
            return 200, list(self.gens.values())
        if p == "/Users/New":
            i = ident(500 + len(self.gens))
            self.compte(i, d["Name"])
            self.mdps[i] = d["Password"]
            return 200, self.gens[i]
        if p == "/Users/Password":
            self.mdps[q["userId"]] = d["NewPw"]
            self.jetons = {k: v for k, v in self.jetons.items() if v != q["userId"]}
            return 204, None
        if m == "DELETE" and (i := p.removeprefix("/Users/")) in self.gens:
            del self.gens[i]
            self.jetons = {k: v for k, v in self.jetons.items() if v != i}
            return 204, None
        if p == "/Sessions":
            return 200, self.lectures
        if x := re.fullmatch(r"/Items/(\w+)/Images/Primary", p):
            n = int(x[1], 16)
            return (200, png(60 + n * 37 % 120, 70 + n * 53 % 90, 110 + n * 29 % 100)) if n < 1000 else (404, None)
        if p == "/Items":
            return 200, {"Items": self.chercher(q)}
        return 404, None

    def chercher(self, q):
        l = self.items()
        if "userId" in q and q["userId"] != ident(1):
            l = [x for x in l if x["Id"] != ident(103)]
        if "IncludeItemTypes" in q:
            l = [x for x in l if x["Type"] in q["IncludeItemTypes"].split(",")]
        if "ids" in q:
            l = [x for x in l if x["Id"] == q["ids"]]
        if "ParentId" in q:
            l = [x for x in l if x.get("SeriesId") == q["ParentId"]]
        vu = q.get("userId") == ident(2)
        for x in l:
            x["UserData"] = {"Played": vu and x["Type"] == "Movie", "UnplayedItemCount": 1 if vu else 3, "LastPlayedDate": iso(2) if vu else None}
            x["RecursiveItemCount"] = 3
            x["MediaSources"] = [{"Size": 4 * 2 ** 30, "MediaStreams": [{"Type": "Video", "DisplayTitle": "1080p HEVC"}, {"Type": "Audio", "Language": "fre"}, {"Type": "Subtitle", "Language": "eng"}]}] if x["Type"] != "Series" else None
        return sorted(l, key=lambda x: x["DateCreated"], reverse=True)[:int(q.get("Limit", 999))]

    # --- Seerr
    def info(self, genre, tmdb):
        l = [r for r in self.demandes if (r["type"], r["media"]["tmdbId"]) == (genre, tmdb)]
        return {"status": l[0]["media"]["status"], "requests": l} if l else None

    def repondre_seerr(self, m, p, q, d, h):
        if h.get("X-Api-Key") != CLE_SEERR:
            return 403, None
        p = p.removeprefix("/api/v1")
        if p == "/settings/public":
            return 200, {}
        if p == "/user":
            return 200, {"results": list(self.seerr_gens.values())}
        if p == "/user/import-from-jellyfin":
            for j in d["jellyfinUserIds"]:
                n = max(self.seerr_gens) + 1
                self.seerr_gens[n] = {"id": n, "displayName": self.gens[j]["Name"], "jellyfinUserId": j, "permissions": 32}
            return 201, []
        if x := re.fullmatch(r"/user/(\d+)/settings/permissions", p):
            self.seerr_gens[int(x[1])]["permissions"] = d["permissions"]
            return 200, {}
        if m == "DELETE" and (x := re.fullmatch(r"/user/(\d+)", p)):
            del self.seerr_gens[int(x[1])]
            return 200, {}
        if p == "/request" and m == "POST":
            n = int(h.get("X-Api-User") or 1)
            pris = [r for r in self.demandes if (r["type"], r["media"]["tmdbId"]) == (d["mediaType"], d["mediaId"])]
            if d["mediaType"] == "movie" and pris:
                return 409, {}
            if d["mediaType"] == "tv" and set(d["seasons"]) <= {x["seasonNumber"] for r in pris for x in r["seasons"]}:
                return 202, {"message": "No seasons available to request"}
            droits = self.seerr_gens[n]["permissions"]
            return (201, self.demander(n, d["mediaType"], d["mediaId"], d.get("seasons") or [], 2 if droits & (2 | 128) else 1)) if droits & (2 | 32) else (403, {})
        if p == "/request":
            l = [r for r in self.demandes if q.get("filter") != "pending" or r["status"] == 1]
            return 200, {"results": [r for r in l if "requestedBy" not in q or r["requestedBy"]["id"] == int(q["requestedBy"])]}
        if x := re.fullmatch(r"/request/(\d+)(?:/(approve|decline))?", p):
            r = self.demandes[int(x[1]) - 1]
            if x[2]:
                r["status"] = 2 if x[2] == "approve" else 3
            return 200, r
        if p == "/search":
            t = q["query"].lower()
            return 200, {"results": [{"id": i, "mediaType": g, "title": n, "releaseDate": "2024-05-01", "posterPath": None, "mediaInfo": self.info(g, i)} for (g, i), n in self.TITRES.items() if t in n.lower()] if q["page"] == "1" else []}
        if p.endswith("/ratingscombined"):
            return 200, {"rt": {"criticsScore": 91, "audienceScore": 84}, "imdb": {"criticsScore": 7.6}}
        if p.endswith("/ratings"):
            return 200, {"criticsScore": 88}
        if x := re.fullmatch(r"/(movie|tv)/(\d+)", p):
            g, i = x[1], int(x[2])
            if (g, i) not in self.TITRES:
                return 404, {}
            f = {"id": i, "overview": "Une histoire inventée pour les essais.", "genres": [{"name": "Drame"}], "posterPath": None, "backdropPath": None, "voteAverage": 7.24, "voteCount": 10, "mediaInfo": self.info(g, i),
                 "credits": {"cast": [{"name": "Une actrice", "character": "Le rôle"}], "crew": [{"job": "Director", "name": "Une cinéaste"}]}}
            return 200, {**f, "title": self.TITRES[g, i], "releaseDate": "2024-05-01", "runtime": 104} if g == "movie" else {
                **f, "name": self.TITRES[g, i], "firstAirDate": "2023-02-01", "status": "Ended", "externalIds": {"tvdbId": 5}, "createdBy": [{"name": "Une autrice"}],
                "seasons": [{"seasonNumber": n, "episodeCount": 3, "airDate": f"{2022 + n}-02-01"} for n in (0, 1, 2, 3)]}
        return 404, {}


def reglages(monde, dossier, **plus):
    """Les réglages d'une installation branchée sur ce monde, lus par le vrai lecteur."""
    from pantouflarr import reglages as r
    env = {"PANTOUFLARR_SERVEUR_ADRESSE": "http://127.0.0.1:8787/", "PANTOUFLARR_SERVEUR_ECOUTE": "127.0.0.1:0", "PANTOUFLARR_JELLYFIN_URL": monde.jf.url, "PANTOUFLARR_JELLYFIN_CLE": CLE_JF,
           "PANTOUFLARR_SEERR_URL": monde.seerr.url, "PANTOUFLARR_SEERR_CLE": CLE_SEERR, "PANTOUFLARR_JELLYFIN_PUBLIC": "http://127.0.0.1:8096", **plus}
    return r.lire(f"{dossier}/reglages.toml", env)


if __name__ == "__main__":
    import sys
    import tempfile

    from pantouflarr.serveur import Application, servir
    from essais.faux_plus import MondeComplet, complets
    with tempfile.TemporaryDirectory() as t:
        print(f"Demo: accounts “admin” and “Camille”, password “{MDP}”" if "--en" in sys.argv else f"Démonstration : comptes « admin » et « Camille », mot de passe « {MDP} »")
        ici = {"PANTOUFLARR_SERVEUR_ECOUTE": "127.0.0.1:8787", "PANTOUFLARR_SERVEUR_LANGUE": "en" if "--en" in sys.argv else "fr"}
        servir(Application(reglages(Monde(), t, **ici) if "--simple" in sys.argv else complets(MondeComplet(t), t, **ici)))
