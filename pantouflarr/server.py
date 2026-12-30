"""The web server: pages, API and who has a right to what. No dependency, to be placed behind an HTTPS server (nginx, Caddy, Traefik)."""
import gzip
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import socketserver
import sqlite3
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import arrivals, calibre, extensions, family, language, books, notifications, storage, fixes, releases, tracking, titles, transfers
from .database import Database
from .language import T
from .services import WithKey, Jellyfin, QBit, Refusal, Seerr, open_url

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
DURATION = 180 * 86400
TMDB = "https://image.tmdb.org/t/p/"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' https://image.tmdb.org%s; "
       "connect-src 'self'; manifest-src 'self'; worker-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".webmanifest": "application/manifest+json"}
# a member is only entitled to this: any address missing from these lists is closed, except to administrators
MEMBER_GET = {"/api/state", "/api/notifications", "/api/search", "/api/details", "/api/ratings", "/poster", "/api/book", "/api/book/reviews", "/api/books", "/cover", "/epub", "/icon"}
MEMBER_POST = {"/api/sign_out", "/api/notifications", "/api/ask", "/api/password", "/api/link", "/api/rate", "/api/book/ask", "/api/book/request", "/api/book/send", "/api/kindle"}
BOOKS = {"/cover", "/epub", "/api/books", "/api/book", "/api/kindle"}  # and everything starting with /api/book/


def listing(nums):
    nums = sorted(set(nums))
    if len(nums) == 1:
        return T("Episode {0}", nums[0])
    if len(nums) == 2:
        return T("Episodes {0} and {1}", nums[0], nums[1])
    if nums == list(range(nums[0], nums[-1] + 1)):
        return T("Episodes {0} to {1}", nums[0], nums[-1])
    return T("{0} episodes", len(nums))


def image(path, size):
    return f"{TMDB}{size}{path}" if path else None


def details_link(kind, tmdb, season=None):
    return f"#details/{kind}/{tmdb}" + (f"/{season}" if season is not None else "")


def requested_title(kind, i):
    if kind not in ("movie", "tv") or not re.fullmatch(r"\d{1,9}", str(i)):
        raise Refusal(T("Unknown title."))
    return kind, int(i)


def answers(url):
    """An app nothing is known about: it works if it answers, even to ask for a password."""
    try:
        with open_url(urllib.request.Request(url + ("" if url.startswith("unix:") else "/")), 8):
            pass
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            raise


def sha(x):
    return hashlib.sha256(x.encode()).hexdigest()


class Application:
    """Everything that makes an installation. Nothing is shared between two objects: tests start as many as they like."""

    def __init__(self, settings):
        self.r = settings
        os.makedirs(settings["data"], mode=0o700, exist_ok=True)
        language.choose(settings.get("server_language", "en"))
        self.db = Database(os.path.join(settings["data"], "pantouflarr.sqlite"))
        before = self.db.one("SELECT content FROM cache WHERE kind='app' AND key='language'")
        if (before["content"] if before else "en") != language.code:  # what is kept in the database is in the old language
            self.db.write("DELETE FROM title")
            self.db.write("DELETE FROM cache WHERE kind='search'")
        self.db.write("INSERT OR REPLACE INTO cache VALUES('app','language',?,?)", language.code, time.time())
        self.jellyfin, self.seerr = Jellyfin(settings["jellyfin_url"], settings["jellyfin_key"]), Seerr(settings["seerr_url"], settings["seerr_key"])
        self.family = family.Family(self.db, self.jellyfin, self.seerr)
        self.titles = titles.Titles(self.db, self.jellyfin, self.seerr)
        self.notifications = notifications.Notifications(self.db, os.path.join(settings["data"], "vapid.pem"), lambda s: self.family.valid(s), lambda jf: self.family.number(jf))
        self.about_me, self.extra_ratings, self.wanted = [], [], []  # what extensions add: about the person, on the page of a title, to the titles to keep
        self.setup(settings)
        self.extensions, failed = extensions.load(self, settings["extensions_folder"], settings["extensions"])
        self.family.forgotten += [m.forget for m in (self.tracking, self.books) if m]
        self.shortcuts = [dict(x, icon=self.icon(x["name"]) and f"icon/{family.slug(x['name'])}") for x in settings["shortcuts"]]
        self.arrivals = arrivals.Arrivals(self.db, self.notifications.send, self.videos, self.accepted_requests, lambda g, i: self.titles.brief(g, i)["title"], self.books and self.books.arrivals)
        # name: (read, seconds kept, for members too)
        self.blocks = {"arrived": (self.arrived_block, 60, True), "requests": (self.requests_block, 25, True),
                      "watching": (self.watching_block, 10, False), "family": (lambda me: self.family.overview(), 15, False)}
        if self.sonarr or self.radarr:
            self.blocks["releases"] = self.releases_block, 900, True
            self.blocks["storage"] = lambda me: dict(self.storage.page(), wanted=bool(self.wanted)), 3, False
            self.blocks["disk"] = lambda me: self.storage.disk(), 300, False
        if self.fixes:
            self.blocks["fixes"] = lambda me: self.fixes.listing(), 3, False
            self.blocks["apps"] = lambda me: self.fixes.apps(), 3, False
        if self.qbit:
            self.blocks["transfers"] = lambda me: transfers.read(self.qbit), 4, False
        if self.tracking:
            self.blocks["rate"] = lambda me: self.tracking.overview(me["jf"]), 10, True
        if self.books:
            self.blocks["books"] = lambda me: self.books.summary(me), 4, True
        self.cache, self.locks, self.lock = {}, {}, threading.Lock()
        self.workers = ThreadPoolExecutor(12, "block")
        self.failures = []
        for p in self.extensions.values():
            self.blocks |= p.blocks
        if self.fixes:
            self.fixes.extensions = self.extensions
            for name, reason in failed.items():
                self.fixes.permanent.append({"key": f"extension:{name}", "kind": "outage", "title": T("Extension {0}", name), "reason": reason, "choices": []})

    def setup(self, r):
        """The optional services. Without its setting, a module does not exist: no block, no address, no screen."""
        a = {n: WithKey(n, r[f"{n}_url"], r[f"{n}_key"], v) if r[f"{n}_url"] else None for n, v in (("sonarr", "/api/v3"), ("radarr", "/api/v3"), ("prowlarr", "/api/v1"), ("shelfmark", "/api"))}
        self.sonarr, self.radarr, self.shelfmark = a["sonarr"], a["radarr"], a["shelfmark"]
        self.qbit = QBit(r["qbittorrent_url"], r["qbittorrent_name"], r["qbittorrent_password"]) if r["qbittorrent_url"] else None
        self.services = {"Jellyfin": lambda: self.jellyfin("GET", "/System/Info", timeout=8), "Seerr": lambda: self.seerr("GET", "/settings/public", timeout=8)}
        for n in ("sonarr", "radarr", "prowlarr"):
            if a[n]:
                self.services[n.capitalize()] = lambda s=a[n]: s("GET", "/system/status", timeout=8)
        if self.qbit:
            self.services["qBittorrent"] = lambda: self.qbit("app/version", timeout=8)
        if self.shelfmark:
            self.services["Shelfmark"] = lambda: self.shelfmark("GET", "/status", timeout=8)
        for x in r["apps"]:
            self.services[x["name"]] = lambda u=x["url"]: answers(u)
        self.jobs, mapping = fixes.Jobs(), lambda: self.titles.mapping()[1]
        self.fixes = fixes.Fixes(self.jobs, self.services, self.sonarr, self.radarr, a["prowlarr"], r["restarts"], self.cutoff) if len(self.services) > 2 or r["restarts"] or r["extensions"] else None
        self.storage = storage.Storage(self.db, self.jellyfin, mapping, self.accepted_requests, self.jobs, self.sonarr, self.radarr, self.qbit, r["qbittorrent_days"], r["storage_measure"], self.wanted_titles) if self.sonarr or self.radarr else None
        def english(tmdb):
            x = self.seerr("GET", f"/movie/{tmdb}?language=en")
            return x.get("title") or x.get("originalTitle")
        self.tracking = tracking.Tracking(self.db, self.jellyfin, r["timezone"], mapping, self.playing, self.titles.brief, listing, self.notifications.send, english) if r["display_ratings"] else None
        mail = {k: r[f"mail_{k}"] for k in ("server", "port", "name", "password", "from")} if r["mail_server"] else None
        self.books = books.Books(self.db, r["books_calibre"], self.shelfmark, mail, lambda jf: self.family.automatic(jf)) if r["books_calibre"] else None
        self.csp = CSP % (" https://*.mzstatic.com" if self.books else "")
        self.modules = {"releases": bool(self.storage), "fixes": bool(self.fixes), "apps": bool(self.fixes), "transfers": bool(self.qbit), "storage": bool(self.storage), "ratings": bool(self.tracking), "books": bool(self.books),
                        "book_requests": bool(self.books and self.shelfmark), "kindle": bool(self.books and mail)}

    def start(self):
        """What runs in the background."""
        self.arrivals.start()
        if self.fixes:
            self.notifications.start(self.fixes.problems)
        if self.tracking:
            self.tracking.start()
        for p in self.extensions.values():
            for f in p.starters:
                threading.Thread(target=f, daemon=True).start()
        if self.books and self.books.shelfmark:
            self.books.start()
        if self.storage:
            def measure():  # one point a day, even if nobody opens the page
                while True:
                    try:
                        self.storage.disk()
                    except Exception as e:
                        print(f"disk size: {type(e).__name__} {e}", flush=True)
                    time.sleep(6 * 3600)
            threading.Thread(target=measure, daemon=True).start()

    def cutoff(self, name):
        """Who would be interrupted by stopping this app."""
        l = self.block("watching", {"jf": "", "admin": True}) or [] if name == "Jellyfin" else []
        return ", ".join(T("{0} is watching {1}", x["who"], x["title"]) for x in l) + T(" right now, playback will be cut off.") if l else ""

    def playing(self):
        """{(name, kind, tmdb)} of what is playing right now"""
        return {(x["who"], x["link"].split("/")[1], int(x["link"].split("/")[2])) for x in self.block("watching", {"jf": "", "admin": True}) or [] if x["link"]}

    def me(self, me):
        """What the page must know about the person."""
        m = {"name": me["name"], "admin": bool(me["admin"])}
        if self.tracking:
            m["tracking"] = self.tracking.summary(me["jf"])
        if self.modules["kindle"]:
            m["kindle"], m["sender"] = self.books.mail(me["jf"]), self.r["mail_from"]
        for f in self.about_me:
            try:
                d = f(me)
                m |= {**d, "shortcuts": m.get("shortcuts", []) + d.get("shortcuts", [])}  # several extensions may add some
            except Exception as e:
                print(f"extension, profile: {type(e).__name__} {e}", flush=True)
        return m

    def open_modules(self, me):
        """The modules for this person: a book library may be closed to them."""
        return self.modules if not self.books or self.books.open(me) else dict(self.modules, books=False, book_requests=False, kindle=False)

    def wanted_titles(self):
        return set().union(*(f() for f in self.wanted))

    def icon(self, name):
        """The drawing of an app, dropped by the administrator in the data folder: icons/sonarr.svg or .png."""
        base = os.path.join(self.r["data"], "icons", family.slug(name))
        return next((base + x for x in (".svg", ".png") if os.path.isfile(base + x)), None)

    # ---------------------------------------------------------------- blocks of the page
    def releases_block(self, me):
        if not me["admin"] and not self.family.open(me["jf"]):
            return []
        return [{"title": title, "detail": detail, "at": at, "background": image(f.get("background"), "w1280"), "link": details_link(kind, tmdb) if tmdb else "#home"}
                for at, kind, tmdb, title, detail, f in releases.next(self.sonarr, self.radarr, self.r["timezone"], self.titles.brief)]

    def arrived_block(self, me):
        """The latest arrivals, in the libraries open to this person."""
        r = self.jellyfin("GET", f"/Items?userId={me['jf']}&SortBy=DateCreated&SortOrder=Descending&Recursive=true&IncludeItemTypes=Movie,Episode&Limit=250&Fields=DateCreated")
        g = {}
        for x in r["Items"]:
            if x.get("LocationType") == "Virtual":
                continue
            show = x["Type"] == "Episode"
            key = (x.get("SeriesId"), x.get("ParentIndexNumber")) if show else x["Id"]
            e = g.setdefault(key, {"title": x.get("SeriesName") if show else x["Name"], "id": x.get("SeriesId") if show else x["Id"],
                                   "at": x["DateCreated"], "season": x.get("ParentIndexNumber") if show else None, "nums": []})
            # one arrival = what came in within two days of the latest episode
            if show and x.get("IndexNumber") is not None and x["DateCreated"][:10] >= (datetime.fromisoformat(e["at"][:10]) - timedelta(days=2)).date().isoformat():
                e["nums"].append(x["IndexNumber"])
        out, inv = [], self.titles.mapping()[1]
        for e in list(g.values())[:12]:
            n, key = len(set(e["nums"])), inv.get(e["id"])
            public = self.r["jellyfin_public"]
            out.append({"title": e["title"], "at": e["at"][:19] + "Z", "detail": None if e["season"] is None else T("Season {0}", e['season']) if n > 3 else listing(e["nums"]) if n else None,
                        "poster": f"poster/{e['id']}", "background": None,
                        "link": details_link(*key, e["season"]) if key else f"{public}/web/#/details?id={e['id']}" if public else "#home"})
            if len(out) == 1 and key:  # the first one is shown large
                try:
                    out[0]["background"] = image(self.titles.brief(*key)["background"], "w1280")
                except (OSError, ValueError) as x:
                    print(f"title {key}: {x}", flush=True)
        return out

    def watching_block(self, me):
        """What is playing on Jellyfin, on every device."""
        out, inv, limit = [], None, (datetime.now(timezone.utc) - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S")
        for s in self.jellyfin("GET", "/Sessions"):
            x = s.get("NowPlayingItem")
            if not x or not s.get("UserName") or max(s.get("LastPlaybackCheckIn") or "", s.get("LastActivityDate") or "") < limit:
                continue  # no news for ten minutes: the device went off without warning
            show = x.get("Type") == "Episode"
            inv = self.titles.mapping()[1] if inv is None else inv
            key, title = inv.get(x.get("SeriesId") if show else x["Id"]), x.get("SeriesName") if show else x["Name"]
            try:
                title = self.titles.brief(*key)["title"] if key else title
            except (OSError, ValueError) as e:
                print(f"title {key}: {e}", flush=True)
            n = x.get("ParentIndexNumber"), x.get("IndexNumber")
            out.append({"who": s["UserName"], "title": title, "detail": T("S{0} E{1}", n[0], n[1]) if show and None not in n else None,
                        "pause": bool((s.get("PlayState") or {}).get("IsPaused")), "link": details_link(*key, n[0] if show else None) if key else None})
        return [x for i, x in enumerate(out) if x not in out[:i]]

    def requests_block(self, me):
        """Every request for an administrator, only their own for a member."""
        if me["admin"]:
            l = self.seerr("GET", "/request?take=50&sort=added&filter=pending")["results"] + self.seerr("GET", "/request?take=25&sort=added&filter=all")["results"]
        else:
            i = self.family.number(me["jf"])
            # checked again here: what goes out does not depend on Seerr's filter alone
            l = [x for x in self.seerr("GET", f"/request?take=50&sort=added&filter=all&requestedBy={int(i)}")["results"] if x["requestedBy"]["id"] == i] if i else []
        watched, out = set(), []
        for x in l:
            if x["id"] in watched:
                continue
            watched.add(x["id"])
            kind, tmdb = x["type"], x["media"]["tmdbId"]
            try:
                f = self.titles.brief(kind, tmdb)
            except (OSError, ValueError):
                f = {"title": T("Title unavailable")}
            sort, word = titles.request_state(x)
            if sort == "waiting" and not me["admin"]:
                sort, word = "neutral", T("Awaiting approval")
            seasons = sorted(s["seasonNumber"] for s in x.get("seasons") or [])
            out.append({"id": x["id"], "title": f["title"], "poster": image(f.get("poster"), "w185"), "who": x["requestedBy"]["displayName"],
                        "at": x["createdAt"], "kind": sort, "state": word, "raw": x["status"],
                        "seasons": "" if kind != "tv" or not seasons else T("season {0}", seasons[0]) if len(seasons) == 1 else language.plural(len(seasons), "season"), "link": details_link(kind, tmdb)})
        return out

    def block(self, name, me):
        """A service that is down only empties its own block."""
        f, ttl, _ = self.blocks[name]
        key = (name, me["jf"], bool(me["admin"]))
        with self.lock:
            if len(self.locks) > 2000:
                self.locks, self.cache = {}, {}
            v = self.locks.setdefault(key, threading.Lock())
        with v:
            c = self.cache.get(key)
            if c and time.time() - c[0] < (ttl if c[1] is not None else min(ttl, 15)):
                return c[1]
            start = time.time()
            try:
                r = f(me)
            except Exception as e:
                print(f"{name}: {type(e).__name__} {e}", flush=True)
                r = None
            self.cache[key] = (start, r)
            return r

    def forget(self, name):
        for k in [k for k in list(self.cache) if k[0] == name]:
            self.cache.pop(k, None)

    def state(self, names, me):
        names = [n for n in names if n in self.blocks and (me["admin"] or self.blocks[n][2]) and (n != "books" or self.books.open(me))]
        return dict(zip(names, self.workers.map(lambda n: self.block(n, me), names)))

    def details(self, kind, i, me):
        f = self.titles.read(kind, i)
        if me["admin"]:
            return f
        # a member sees neither what the others watched nor what they requested
        watched, n = [v for v in f.get("watched") or [] if v["id"] == me["jf"]], self.family.number(me["jf"])
        f = dict(f, watched=watched, requests=[dict(d, kind="neutral", state=T("Awaiting approval")) if d["kind"] == "waiting" else d for d in f["requests"] if d["number"] == n])
        if f["present"] and not watched:  # in a library that is not open to them
            f.update(closed=True, item=None, file=None, arrived=None)
        return f

    # ---------------------------------------------------------------- for the arrivals
    def videos(self):
        """Keys of everything on Jellyfin. A title not identified yet waits for the next pass."""
        inv, out = self.titles.mapping()[1], []
        for x in self.jellyfin("GET", "/Items?Recursive=true&IncludeItemTypes=Movie,Episode&EnableImages=false&EnableUserData=false", timeout=60)["Items"]:
            show = x["Type"] == "Episode"
            key, n = inv.get(x.get("SeriesId") if show else x["Id"]), (x.get("ParentIndexNumber"), x.get("IndexNumber"))
            if key and x.get("LocationType") != "Virtual" and not (show and None in n):
                out.append("/".join(map(str, key + n if show else key)))
        return out

    def accepted_requests(self):
        return [{"kind": x["type"], "tmdb": x["media"]["tmdbId"], "seasons": {s["seasonNumber"] for s in x.get("seasons") or []}, "number": x["requestedBy"]["id"], "name": x["requestedBy"]["displayName"]}
                for x in self.seerr("GET", "/request?take=200&sort=added&filter=all")["results"] if x["status"] not in (1, 3)]

    # ---------------------------------------------------------------- sign-in
    def count(self, what, where=""):
        """Limits the attempts. By name from one address, and by address: someone trying passwords only closes the door on themselves. By name from everywhere, against
        someone changing address. Counted in advance: simultaneous attempts do not slip under the limit."""
        t = (time.time(), what, where)
        with self.lock:
            self.failures[:] = [x for x in self.failures if t[0] - x[0] < 600]
            if sum(x[1:] == t[1:] for x in self.failures) >= 12 or sum(x[2] == where for x in self.failures) >= 60 or sum(x[1] == what for x in self.failures) >= 40 or len(self.failures) >= 5000:
                raise Refusal(T("Too many attempts. Wait a few minutes."))
            self.failures.append(t)
        return t

    def succeeded(self, t):
        with self.lock:
            if t in self.failures:
                self.failures.remove(t)

    def open(self, x):
        j = secrets.token_urlsafe(32)
        self.family.close("last_seen<?", time.time() - DURATION)
        self.db.write("INSERT INTO session(token,last_seen,name,jf,key,admin) VALUES(?,?,?,?,?,?)", sha(j), time.time(), x["name"], x["jf"], x["key"], int(x["admin"]))
        return j

    def login(self, name, password, where=""):
        name = name.strip()[:60]
        t = self.count(family.slug(name), where)
        x = self.family.identifier(name, password[:200])
        if not x:
            raise Refusal(T("Wrong name or password."))
        self.succeeded(t)
        return self.open(x)

    def session(self, token):
        j = sha(token)
        s = self.db.one("SELECT * FROM session WHERE token=? AND last_seen>?", j, time.time() - DURATION)
        if not s:
            return None
        if not self.family.valid(s):
            self.family.close("token=?", j)
            return None
        if time.time() - s["last_seen"] > 86400:
            self.db.write("UPDATE session SET last_seen=? WHERE token=?", time.time(), j)
        return s


class Query(BaseHTTPRequestHandler):
    protocol_version, server_version, sys_version = "HTTP/1.1", "Pantouflarr", ""
    timeout = 10  # an idle connection holds a thread, and a shared machine gives few of them

    @property
    def a(self):
        return self.server.application

    def log_message(self, *a):
        pass

    def respond(self, code, body=b"", ctype="application/json; charset=utf-8", **h):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        if isinstance(body, str):
            body = body.encode()
        if len(body) > 2000 and "gzip" in self.headers.get("Accept-Encoding", "") and ctype.startswith(("application/json", "text/")):
            body, h["Content_Encoding"], h["Vary"] = gzip.compress(body, 5), "gzip", "Accept-Encoding"
        self.send_response(code)
        if self.close_connection:
            h["Connection"] = "close"
        h = {"Cache_Control": "no-store", "Content_Type": ctype, "Content_Length": len(body), "X_Content_Type_Options": "nosniff",
             "Referrer_Policy": "no-referrer", "Content_Security_Policy": self.a.csp, **h}
        for k, v in h.items():
            self.send_header(k.replace("_", "-"), str(v))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def cookie(self, v, duration=DURATION):
        return f"pantouflarr={v}; Path={self.a.r['path']}; Max-Age={duration}; HttpOnly; SameSite=Lax" + ("; Secure" if self.a.r["https"] else "")

    def address(self):
        """Where the request comes from, according to the proxy: it appends the address it sees, what comes before may be made up. Empty if the proxy says nothing.
        In IPv6, everyone has a whole /64 network: it counts as one address."""
        try:
            i = ipaddress.ip_address((self.headers.get_all("X-Forwarded-For") or [""])[-1].split(",")[-1].strip())
        except ValueError:
            return ""
        return str(ipaddress.ip_network((i, 64), False) if i.version == 6 else i)

    def allowed(self, p, allowed):
        """Signed in, and for a member, only what is in `allowed`: everything else is closed by default."""
        c = dict(x.strip().split("=", 1) for x in self.headers.get("Cookie", "").split(";") if "=" in x)
        self.me = self.a.session(c.get("pantouflarr", ""))
        if not self.me:
            self.respond(401, {"error": T("Sign in first.")})
        elif not self.me["admin"] and p not in allowed:
            self.respond(403, {"error": T("Administrators only.")})
        elif (p in BOOKS or p.startswith("/api/book/")) and self.a.books and not self.a.books.open(self.me):
            self.respond(403, {"error": T("Books are not open to you.")})
        else:
            return True

    def keep(self, f):
        u = urllib.parse.urlsplit(self.path)
        self.q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            f(u.path)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Refusal as e:
            self.respond(400, {"error": str(e)})
        except urllib.error.HTTPError as e:
            print(f"{u.path}: HTTP {e.code} {e.url}", flush=True)
            self.respond(502, {"error": T("Jellyfin or Seerr refused, try again.")})
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"{u.path}: {type(e).__name__} {e}", flush=True)
            self.respond(502, {"error": T("Jellyfin or Seerr is not responding right now.")})
        except Exception:
            traceback.print_exc()
            self.respond(500, {"error": T("Unexpected problem, try again.")})

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        # a body makes no sense here, and is not read: the connection closes, otherwise it would pass for the next request
        if self.headers.get("Transfer-Encoding") or self.headers.get_all("Content-Length", ["0"]) != ["0"]:
            self.close_connection = True
        self.keep(self.get)

    def do_POST(self):
        self.keep(self.post)

    def static(self, p):
        """A file of `static`, by its exact name: no path coming from the address is followed."""
        name = "index.html" if p == "/" else p[1:]
        if name == "language.js":
            self.respond(200, language.script(), TYPES[".js"], Cache_Control="public, max-age=31536000, immutable" if "v" in self.q else "no-cache")
            return True
        if not re.fullmatch(r"(fonts/)?[a-z-]+\.(html|css|js|svg|png|woff2|webmanifest)", name) or not os.path.isfile(os.path.join(STATIC, name)):
            return False
        with open(os.path.join(STATIC, name), "rb") as f:
            raw = f.read()
        if name == "index.html":
            html = raw.decode().replace('lang="en"', f'lang="{language.code}"').replace("language.js?v=", f"language.js?v={language.code}{language.fingerprint()}").replace("This page needs JavaScript.", T("This page needs JavaScript."))
            raw = extensions.page(html, self.a.extensions).encode()
        self.respond(200, raw, TYPES[os.path.splitext(name)[1]], Cache_Control="public, max-age=31536000, immutable" if "v" in self.q or name.endswith(".woff2") else "no-cache")
        return True

    def get(self, p):
        if p == "/healthz":
            return self.respond(200, "ok", "text/plain")
        if self.static(p):
            return
        more = re.fullmatch(r"/ext/([a-z0-9_]+)/(page\.(?:js|css))", p)
        if more and more[1] in self.a.extensions and more[2] in dict(self.a.extensions[more[1]].files()):
            with open(os.path.join(self.a.extensions[more[1]].folder, more[2]), "rb") as f:
                return self.respond(200, f.read(), TYPES[os.path.splitext(more[2])[1]], Cache_Control="public, max-age=31536000, immutable" if "v" in self.q else "no-cache")
        redirect = re.fullmatch(r"/redirect/([a-z0-9_]+)/([a-z_]+)", p)
        redirect = redirect and redirect[1] in self.a.extensions and self.a.extensions[redirect[1]].redirects.get(redirect[2])
        if redirect:
            return self.allowed(p, {p} if redirect[1] else ()) and self.respond(302, b"", "text/plain", Location=redirect[0](self.me, self.q))
        icon = re.fullmatch(r"/icon/([a-z0-9-]+)", p)
        poster = re.fullmatch(r"/poster/([0-9a-f]{32})", p)
        book = re.fullmatch(r"/(cover|epub)/(\d{1,9})", p) if self.a.books else None
        if not p.startswith("/api/") and not poster and not book and not icon:
            return self.respond(404, {"error": T("Not found.")})
        if not self.allowed("/poster" if poster else "/icon" if icon else f"/{book[1]}" if book else p, MEMBER_GET):
            return
        a, me = self.a, self.me
        if icon:
            f = a.icon(icon[1])
            if not f:
                return self.respond(404, {"error": T("Not found.")})
            with open(f, "rb") as x:
                return self.respond(200, x.read(), TYPES[os.path.splitext(f)[1]], Cache_Control="private, max-age=86400")
        if poster:
            try:
                i = a.jellyfin.poster(poster[1])
            except urllib.error.HTTPError:
                i = None
            return self.respond(200, i[1], i[0], Cache_Control="private, max-age=86400") if i else self.respond(404, {"error": T("Not found.")})
        if book:
            return self.book_file(book[1], a.books.calibre.book(int(book[2])))
        if p == "/api/state":
            names = self.q.get("blocks", "").split(",") if self.q.get("blocks") else ["arrived", "releases", "requests", "watching", "fixes", "rate", "books", "disk", "transfers", "apps"]
            return self.respond(200, dict(a.state(names, me), me=a.me(me), modules=a.open_modules(me), links={"jellyfin": a.r["jellyfin_public"], "infuse": a.r["display_infuse"],
                                                                                                              "apps": [x for x in a.shortcuts if me["admin"] or x["members"]]}))
        if p == "/api/notifications":
            return self.respond(200, {"key": a.notifications.public})
        if p == "/api/search":
            return self.respond(200, {"titles": a.titles.search(requested_title(self.q.get("kind"), 0)[0], self.q.get("q", ""))})
        if p in ("/api/details", "/api/ratings"):
            kind, i = requested_title(self.q.get("kind"), self.q.get("id"))
            if p == "/api/ratings":
                n = a.titles.ratings(kind, i, a.extra_ratings)
                if a.tracking:
                    n["rate"] = a.tracking.for_details(me["jf"], kind, i, bool(self.q.get("reread")))
                return self.respond(200, n)
            try:
                return self.respond(200, a.details(kind, i, me))
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                raise Refusal(T("This title cannot be found."))
        if a.books and p == "/api/books":
            return self.respond(200, a.books.search(str(self.q.get("q", ""))[:100]))
        if a.books and p == "/api/book":
            return self.respond(200, a.books.folder(a.books.find(self.q), me))
        if a.books and p == "/api/book/reviews":
            return self.respond(200, a.books.reviews(a.books.find(self.q)))
        self.respond(404, {"error": T("Not found.")})

    def book_file(self, what, l):
        c = self.a.books.calibre
        path = l and (c.cover(l) if what == "cover" else c.file(l, "EPUB"))
        if not path:
            return self.respond(404, {"error": T("Not found.")})
        with open(path, "rb") as f:
            bytes = f.read()
        if what == "cover":
            return self.respond(200, bytes, "image/jpeg", Cache_Control="private, max-age=31536000, immutable")
        self.respond(200, bytes, "application/epub+zip", Content_Disposition=f'attachment; filename="{self.a.books.file_name(l, "EPUB")}"')

    def post_module(self, p, d, me):
        """The actions of the optional services. Returns false if the address does not exist here."""
        a = self.a
        if a.tracking and p in ("/api/link", "/api/rate"):
            try:
                (a.tracking.link if p == "/api/link" else a.tracking.act)(me["jf"], d)
            finally:
                a.forget("rate")
            self.respond(200, dict(a.state(["rate"], me), tracking=a.tracking.summary(me["jf"])))
        elif a.fixes and p == "/api/fixes":
            a.fixes.act(str(d.get("key")), str(d.get("what")), lambda: a.forget("fixes"))
            a.forget("fixes")
            self.respond(200, a.state(["fixes"], me))
        elif a.fixes and p == "/api/restart":
            a.fixes.ask_restart(str(d.get("name")), lambda: [a.forget(n) for n in ("apps", "fixes")])
            a.forget("apps")
            self.respond(200, a.state(["apps"], me))
        elif a.storage and p == "/api/storage":
            a.storage.ask(d.get("names"), lambda: [a.forget(n) for n in ("storage", "arrived", "disk")])
            a.forget("storage")
            self.respond(200, {"ok": True})
        elif a.books and p == "/api/kindle" and a.modules["kindle"]:
            a.books.set_mail(me["jf"], d.get("mail"))
            self.respond(200, {"me": a.me(me)})
        elif a.books and p.startswith("/api/book/"):
            more = {}
            try:
                if p == "/api/book/ask":
                    more["waiting"] = a.books.ask(me, a.books.find(d), d.get("language"), d.get("auto") is True)
                elif p == "/api/book/send":
                    x = a.books.find(d)
                    if not x.get("path"):
                        raise Refusal(T("This book is not here yet."))
                    a.books.send(me["jf"], x)
                elif p == "/api/book/request" and type(d.get("id")) is int:
                    a.books.answer(me, d["id"], d.get("what"))
                else:
                    return False
            finally:
                a.forget("books")
            self.respond(200, {**a.state(["books"], me), **more})
        else:
            return False
        return True

    def post(self, p):
        l = self.headers.get_all("Content-Length", ["0"])
        n = l[0]
        if len(l) > 1 or not re.fullmatch(r"[0-9]{1,9}", n) or int(n) > 5000 or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return self.respond(413, {"error": T("Request too large.")})
        raw = self.rfile.read(int(n))
        # the JSON type and the origin prevent another site from acting in the person's place
        if self.headers.get_content_type() != "application/json" or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return self.respond(403, {"error": T("Request refused.")})
        try:
            d = json.loads(raw)
        except (ValueError, RecursionError):
            d = None
        if not isinstance(d, dict):
            return self.respond(400, {"error": T("Unreadable request.")})
        a = self.a
        if p == "/api/login":
            return self.respond(200, {"ok": True}, Set_Cookie=self.cookie(a.login(str(d.get("name", "")), str(d.get("password", "")), self.address())))
        if p in ("/api/invitation", "/api/signup"):
            t = a.count("invitation", self.address())
            a.family.invitation(d.get("code"))
            a.succeeded(t)
            if p == "/api/invitation":
                return self.respond(200, {"ok": True})
            name = a.family.sign_up(d.get("code"), d.get("name"), d.get("password"))
            a.forget("family")
            x = a.family.identifier(name, d["password"])
            if not x:
                raise Refusal(T("Your account is created, sign in with it."))
            return self.respond(200, {"ok": True}, Set_Cookie=self.cookie(a.open(x)))
        ext = re.fullmatch(r"/api/ext/([a-z0-9_]+)/([a-z_]+)", p)
        ext = ext and a.extensions.get(ext[1]) and (a.extensions[ext[1]], ext[2])
        if not self.allowed(p, MEMBER_POST | {p} if ext and ext[0].actions.get(ext[1], (0, False))[1] else MEMBER_POST):
            return
        me = self.me
        if ext:
            try:
                r = ext[0].act(ext[1], me, d)
            finally:
                for n in ext[0].blocks:
                    a.forget(n)
            return self.respond(404, {"error": T("Not found.")}) if r is None else self.respond(200, r)
        if p == "/api/sign_out":
            a.family.sign_out(me["key"])
            a.family.close("token=?", me["token"])
            return self.respond(200, {"ok": True}, Set_Cookie=self.cookie("", 0))
        if p == "/api/password":
            if me["admin"]:
                raise Refusal(T("An administrator's password is changed in Jellyfin."))
            t = a.count(family.slug(me["name"]), self.address())
            key = a.family.change_password(me, str(d.get("current", ""))[:200], d.get("new"))
            a.succeeded(t)
            a.db.write("UPDATE session SET key=? WHERE token=?", key, me["token"])
            a.family.close("jf=? AND token!=?", me["jf"], me["token"])
            return self.respond(200, {"ok": True})
        if p == "/api/notifications":
            if d.get("stop"):
                a.notifications.forget(d["stop"], me["token"])
                return self.respond(200, {"ok": True})
            ab = d.get("subscription") if isinstance(d.get("subscription"), dict) else {}
            requests = a.notifications.subscribe(dict(ab, requests=d.get("requests")), me["token"], me["admin"])
            if not requests:
                raise Refusal(T("This browser is not supported."))
            if d.get("trial") and not a.notifications.send(T("Notifications turned on"), T("You will be told here when a request arrives."), "trial", ab["endpoint"]):
                raise Refusal(T("The test notification was not sent, try again in a moment."))
            return self.respond(200, {"ok": True, "requests": requests})
        if p == "/api/ask":
            kind, i = requested_title(d.get("kind"), d.get("id"))
            seasons = d.get("seasons") or []
            if not isinstance(seasons, list) or not all(type(x) is int and 0 < x < 1000 for x in seasons) or (kind == "tv") != bool(seasons):
                raise Refusal(T("Choose at least one season."))
            on_behalf = a.family.number(me["jf"])
            if not on_behalf:
                raise Refusal(T("Your account is not linked to Seerr: sign in to Seerr once with this account.") if me["admin"] else T("Your account is not linked to requests yet, tell the administrator."))
            try:
                return self.respond(200, {"ok": True, "waiting": a.titles.ask(kind, i, seasons, on_behalf)})
            finally:
                a.forget("requests")
        if p == "/api/request" and type(d.get("id")) is int and d.get("response") in ("approve", "decline"):
            try:
                if a.seerr("GET", f"/request/{d['id']}")["status"] != 1:
                    raise Refusal(T("This request has already been answered."))
                a.seerr("POST", f"/request/{d['id']}/{d['response']}", timeout=40)
                print(f"request {d['id']}: {d['response']} by {me['name']}", flush=True)
            finally:
                a.forget("requests")
            return self.respond(200, a.state(["requests"], me))
        if p == "/api/family":
            try:
                more = a.family.act(d)
            finally:
                a.forget("family")
            return self.respond(200, {**a.state(["family"], me), **more})
        if self.post_module(p, d, me):
            return
        self.respond(404, {"error": T("Not found.")})


class Server(ThreadingHTTPServer):
    daemon_threads, request_queue_size = True, 64

    def __init__(self, application):
        self.application, where = application, application.r["server_listen"]
        self.unix = where.startswith("unix:")
        if self.unix:
            self.address_family, address = socket.AF_UNIX, where[5:]
        else:
            host, port = where.rsplit(":", 1)
            address = host.strip("[]"), int(port)
            self.address_family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        super().__init__(address, Query)

    def server_bind(self):
        if not self.unix:
            return super().server_bind()
        if os.path.exists(self.server_address):
            os.unlink(self.server_address)
        socketserver.TCPServer.server_bind(self)
        os.chmod(self.server_address, 0o600)
        self.server_name, self.server_port = "pantouflarr", 0

    def get_request(self):
        s, who = self.socket.accept()
        return s, who or ("local", 0)


def check(r):
    """Tries every service and says plainly what is wrong."""
    def trial(name, f):
        try:
            print(T("{0}: {1}", name, f()))
            return True
        except urllib.error.HTTPError as e:
            print(T("{0}: the key is refused", name) if e.code in (401, 403) else T("{0}: answer {1}, is the address complete?", name, e.code))
        except PermissionError as e:
            print(e)
        except OSError as e:
            print(T("{0}: unreachable ({1})", name, getattr(e, "reason", e)))
        except (ValueError, LookupError, TypeError, sqlite3.Error):
            print(T("{0}: what answers at this address is not {0}", name))
        return False
    j, s = Jellyfin(r["jellyfin_url"], r["jellyfin_key"]), Seerr(r["seerr_url"], r["seerr_key"])
    good = [trial("Jellyfin", lambda: "ok, " + language.plural(len([u["Name"] for u in j.people()]), "account")),
            trial("Seerr", lambda: "ok, " + language.plural(len([u["id"] for u in s("GET", "/user?take=1000")["results"]]), "account"))]
    for n, v, path in (("sonarr", "/api/v3", "/system/status"), ("radarr", "/api/v3", "/system/status"), ("prowlarr", "/api/v1", "/system/status"), ("shelfmark", "/api", "/status")):
        if r[f"{n}_url"]:
            good.append(trial(n.capitalize(), lambda n=n, v=v, path=path: "ok" if isinstance(WithKey(n, r[f"{n}_url"], r[f"{n}_key"], v)("GET", path), dict) else [][0]))
    if r["qbittorrent_url"]:
        good.append(trial("qBittorrent", lambda: f"ok, {len(QBit(r['qbittorrent_url'], r['qbittorrent_name'], r['qbittorrent_password']).torrents())} torrents"))
    for x in r["apps"]:
        good.append(trial(x["name"], lambda u=x["url"]: answers(u) or "ok"))
    if r["books_calibre"]:
        good.append(trial("Calibre", lambda: "ok, " + language.plural(len(calibre.Calibre(r["books_calibre"], lambda *a, **k: "").read()), "book")))
    return all(good)


def serve(a):
    s = Server(a)
    a.start()
    print(T("Pantouflarr is listening on {0}", a.r["server_listen"]), flush=True)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        sys.exit()
