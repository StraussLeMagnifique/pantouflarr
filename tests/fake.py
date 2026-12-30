"""A fake Jellyfin and a fake Seerr, in memory: the tests touch no real service.

Run alone (python3 -m tests.fake), it opens a full demo on http://127.0.0.1:8787/: accounts "admin" and "Camille", password "slippers".
With --simple, only Jellyfin and Seerr, without the optional services of `fake_extras.py`. With --fr, in French.
"""
import json
import re
import struct
import threading
import time
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

JF_KEY, SEERR_KEY, PASSWORD = "key-jellyfin", "key-seerr", "slippers"


def ident(n):
    return f"{n:032x}"


def iso(days):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - days * 86400))


def png(r, v, b):
    """A plain image, in place of posters."""
    block = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + block(b"IHDR", struct.pack(">IIBBBBB", 2, 3, 8, 2, 0, 0, 0)) + block(b"IDAT", zlib.compress((b"\0" + bytes((r, v, b)) * 2) * 3)) + block(b"IEND", b"")


class Fake(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, answer):
        self.answer, self.received, self.cut = answer, [], False
        super().__init__(("127.0.0.1", 0), Response)
        self.url = f"http://127.0.0.1:{self.server_port}"
        threading.Thread(target=self.serve_forever, args=(.02,), daemon=True).start()


class Response(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def everything(self):
        u, n = urllib.parse.urlsplit(self.path), int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        d = dict(urllib.parse.parse_qsl(raw.decode())) if "form" in (self.headers.get("Content-Type") or "") else json.loads(raw or b"null")
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        self.server.received.append((self.command, u.path, q, d, self.headers.get("X-Api-User")))
        code, v = (503, None) if self.server.cut else self.server.answer(self.command, u.path, q, d, self.headers)
        kind, body = ("image/png", v) if isinstance(v, bytes) else ("text/plain; charset=utf-8", v.encode()) if isinstance(v, str) else ("application/json", b"" if v is None else json.dumps(v).encode())
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        if u.path.endswith("/auth/login") and v == "Ok.":
            self.send_header("Set-Cookie", "SID=trial; path=/")
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = everything


class World:
    """Two services and what they hold: films 1 (there) and 2 (missing), film 3 (there, library closed to Camille), show 10 (season 1 there, 2 missing)."""

    TITLES = {("movie", 1): "The Long Voyage", ("movie", 2): "Night of the Lighthouses", ("movie", 3): "Private Evening", ("tv", 10): "The Tides"}

    def __init__(self):
        self.people = {}
        self.tokens, self.passwords, self.seerr_people, self.requests, self.plays = {}, {}, {}, [], []
        for i, (name, admin) in enumerate((("admin", True), ("Camille", False), ("Léo", False)), 1):
            self.account(ident(i), name, admin)
            self.seerr_people[i] = {"id": i, "displayName": name, "jellyfinUserId": ident(i), "permissions": 2 if admin else 32}
        self.ask(2, "tv", 10, [2], 1)
        self.ask(3, "movie", 2, [], 1)
        self.ask(2, "movie", 1, [], 5)
        self.episodes = [1, 2, 3]
        self.jf, self.seerr = Fake(self.jellyfin), Fake(self.answer_seerr)

    def account(self, i, name, admin=False):
        self.people[i] = {"Id": i, "Name": name, "Policy": {"IsAdministrator": admin, "IsDisabled": False}, "LastActivityDate": iso(1)}
        self.passwords[i] = PASSWORD

    def ask(self, who, kind, tmdb, seasons, status):
        r = {"id": len(self.requests) + 1, "type": kind, "status": status, "createdAt": iso(len(self.requests)), "media": {"tmdbId": tmdb, "status": 5 if status == 5 else 3},
             "requestedBy": {k: self.seerr_people[who][k] for k in ("id", "displayName")}, "seasons": [{"seasonNumber": s} for s in seasons]}
        self.requests.append(r)
        return r

    # --- Jellyfin
    def items(self):
        film = lambda n, j: {"Id": ident(100 + n), "Type": "Movie", "Name": self.TITLES["movie", n], "ProviderIds": {"Tmdb": str(n)}, "DateCreated": iso(j)}
        eps = [{"Id": ident(1100 + n), "Type": "Episode", "Name": f"Épisode {n}", "SeriesId": ident(110), "SeriesName": "The Tides", "ParentIndexNumber": 1, "IndexNumber": n, "DateCreated": iso(3)} for n in self.episodes]
        return [film(1, 1), film(3, 2), *eps, {"Id": ident(110), "Type": "Series", "Name": "The Tides", "ProviderIds": {"Tmdb": "10"}, "DateCreated": iso(3)}]

    def jellyfin(self, m, p, q, d, h):
        if p == "/Users/AuthenticateByName":
            u = next((u for u in self.people.values() if u["Name"] == d["Username"]), None)
            if not u or self.passwords[u["Id"]] != d["Pw"] or u["Policy"]["IsDisabled"]:
                return 401, None
            j = f"token-{len(self.tokens)}"
            self.tokens[j] = u["Id"]
            return 200, {"User": u, "AccessToken": j}
        key = (re.search(r'Token="([^"]*)"', h.get("Authorization") or "") or [None, ""])[1]
        if key != JF_KEY and key not in self.tokens:
            return 401, None
        if p == "/Users/Me":
            return 200, self.people[self.tokens[key]]
        if p == "/Sessions/Logout":
            self.tokens.pop(key, None)
            return 204, None
        if key != JF_KEY:
            return 403, None
        if p == "/System/Info":
            return 200, {"Version": "trial"}
        if p == "/Users":
            return 200, list(self.people.values())
        if p == "/Users/New":
            i = ident(500 + len(self.people))
            self.account(i, d["Name"])
            self.passwords[i] = d["Password"]
            return 200, self.people[i]
        if p == "/Users/Password":
            self.passwords[q["userId"]] = d["NewPw"]
            self.tokens = {k: v for k, v in self.tokens.items() if v != q["userId"]}
            return 204, None
        if m == "DELETE" and (i := p.removeprefix("/Users/")) in self.people:
            del self.people[i]
            self.tokens = {k: v for k, v in self.tokens.items() if v != i}
            return 204, None
        if p == "/Sessions":
            return 200, self.plays
        if x := re.fullmatch(r"/Items/(\w+)/Images/Primary", p):
            n = int(x[1], 16)
            return (200, png(60 + n * 37 % 120, 70 + n * 53 % 90, 110 + n * 29 % 100)) if n < 1000 else (404, None)
        if p == "/Items":
            return 200, {"Items": self.search(q)}
        return 404, None

    def search(self, q):
        l = self.items()
        if "userId" in q and q["userId"] != ident(1):
            l = [x for x in l if x["Id"] != ident(103)]
        if "IncludeItemTypes" in q:
            l = [x for x in l if x["Type"] in q["IncludeItemTypes"].split(",")]
        if "ids" in q:
            l = [x for x in l if x["Id"] == q["ids"]]
        if "ParentId" in q:
            l = [x for x in l if x.get("SeriesId") == q["ParentId"]]
        seen = q.get("userId") == ident(2)
        for x in l:
            x["UserData"] = {"Played": seen and x["Type"] == "Movie", "UnplayedItemCount": 1 if seen else 3, "LastPlayedDate": iso(2) if seen else None}
            x["RecursiveItemCount"] = 3
            x["MediaSources"] = [{"Size": 4 * 2 ** 30, "MediaStreams": [{"Type": "Video", "DisplayTitle": "1080p HEVC"}, {"Type": "Audio", "Language": "fre"}, {"Type": "Subtitle", "Language": "eng"}]}] if x["Type"] != "Series" else None
        return sorted(l, key=lambda x: x["DateCreated"], reverse=True)[:int(q.get("Limit", 999))]

    # --- Seerr
    def info(self, kind, tmdb):
        l = [r for r in self.requests if (r["type"], r["media"]["tmdbId"]) == (kind, tmdb)]
        return {"status": l[0]["media"]["status"], "requests": l} if l else None

    def answer_seerr(self, m, p, q, d, h):
        if h.get("X-Api-Key") != SEERR_KEY:
            return 403, None
        p = p.removeprefix("/api/v1")
        if p == "/settings/public":
            return 200, {}
        if p == "/user":
            return 200, {"results": list(self.seerr_people.values())}
        if p == "/user/import-from-jellyfin":
            for j in d["jellyfinUserIds"]:
                n = max(self.seerr_people) + 1
                self.seerr_people[n] = {"id": n, "displayName": self.people[j]["Name"], "jellyfinUserId": j, "permissions": 32}
            return 201, []
        if x := re.fullmatch(r"/user/(\d+)/settings/permissions", p):
            self.seerr_people[int(x[1])]["permissions"] = d["permissions"]
            return 200, {}
        if m == "DELETE" and (x := re.fullmatch(r"/user/(\d+)", p)):
            del self.seerr_people[int(x[1])]
            return 200, {}
        if p == "/request" and m == "POST":
            n = int(h.get("X-Api-User") or 1)
            used = [r for r in self.requests if (r["type"], r["media"]["tmdbId"]) == (d["mediaType"], d["mediaId"])]
            if d["mediaType"] == "movie" and used:
                return 409, {}
            if d["mediaType"] == "tv" and set(d["seasons"]) <= {x["seasonNumber"] for r in used for x in r["seasons"]}:
                return 202, {"message": "No seasons available to request"}
            rights = self.seerr_people[n]["permissions"]
            return (201, self.ask(n, d["mediaType"], d["mediaId"], d.get("seasons") or [], 2 if rights & (2 | 128) else 1)) if rights & (2 | 32) else (403, {})
        if p == "/request":
            l = [r for r in self.requests if q.get("filter") != "pending" or r["status"] == 1]
            return 200, {"results": [r for r in l if "requestedBy" not in q or r["requestedBy"]["id"] == int(q["requestedBy"])]}
        if x := re.fullmatch(r"/request/(\d+)(?:/(approve|decline))?", p):
            r = self.requests[int(x[1]) - 1]
            if x[2]:
                r["status"] = 2 if x[2] == "approve" else 3
            return 200, r
        if p == "/search":
            t = q["query"].lower()
            return 200, {"results": [{"id": i, "mediaType": g, "title": n, "releaseDate": "2024-05-01", "posterPath": None, "mediaInfo": self.info(g, i)} for (g, i), n in self.TITLES.items() if t in n.lower()] if q["page"] == "1" else []}
        if p.endswith("/ratingscombined"):
            return 200, {"rt": {"criticsScore": 91, "audienceScore": 84}, "imdb": {"criticsScore": 7.6}}
        if p.endswith("/ratings"):
            return 200, {"criticsScore": 88}
        if x := re.fullmatch(r"/(movie|tv)/(\d+)", p):
            g, i = x[1], int(x[2])
            if (g, i) not in self.TITLES:
                return 404, {}
            f = {"id": i, "overview": "A story made up for the tests.", "genres": [{"name": "Drame"}], "posterPath": None, "backdropPath": None, "voteAverage": 7.24, "voteCount": 10, "mediaInfo": self.info(g, i),
                 "credits": {"cast": [{"name": "An actor", "character": "The part"}], "crew": [{"job": "Director", "name": "A director"}]}}
            return 200, {**f, "title": self.TITLES[g, i], "releaseDate": "2024-05-01", "runtime": 104} if g == "movie" else {
                **f, "name": self.TITLES[g, i], "firstAirDate": "2023-02-01", "status": "Ended", "externalIds": {"tvdbId": 5}, "createdBy": [{"name": "An author"}],
                "seasons": [{"seasonNumber": n, "episodeCount": 3, "airDate": f"{2022 + n}-02-01"} for n in (0, 1, 2, 3)]}
        return 404, {}


def settings(world, folder, **more):
    """The settings of an installation connected to this world, read by the real reader."""
    from pantouflarr import settings as r
    env = {"PANTOUFLARR_SERVER_ADDRESS": "http://127.0.0.1:8787/", "PANTOUFLARR_SERVER_LISTEN": "127.0.0.1:0", "PANTOUFLARR_JELLYFIN_URL": world.jf.url, "PANTOUFLARR_JELLYFIN_KEY": JF_KEY,
           "PANTOUFLARR_SEERR_URL": world.seerr.url, "PANTOUFLARR_SEERR_KEY": SEERR_KEY, "PANTOUFLARR_JELLYFIN_PUBLIC": "http://127.0.0.1:8096", **more}
    return r.read(f"{folder}/settings.toml", env)


if __name__ == "__main__":
    import sys
    import tempfile

    from pantouflarr.server import Application, serve
    from tests.fake_extras import FullWorld, complete
    with tempfile.TemporaryDirectory() as t:
        print(f"Demo on http://127.0.0.1:8787/, accounts “admin” and “Camille”, password “{PASSWORD}”")
        current = {"PANTOUFLARR_SERVER_LISTEN": "127.0.0.1:8787", "PANTOUFLARR_SERVER_LANGUAGE": "fr" if "--fr" in sys.argv else "en"}
        serve(Application(settings(World(), t, **current) if "--simple" in sys.argv else complete(FullWorld(t), t, **current)))
