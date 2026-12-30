"""What everyone has just watched, to log and rate in Letterboxd or Refract.

Letterboxd: only a link to its iPhone app, opened with everything already filled in (https://github.com/Letterboxd/letterboxd-ios-x-callback-url). The server
reads nothing there; the person says when it is done. Refract has an API open to all: everyone creates a key there, kept here and never sent back to the page.
An extension can add another diary: a class inheriting from `Tracking` that changes `toward`, `summary`, `link`, `reread`, `already`, `for_details` and `complete`.
`who`: the person's Jellyfin identifier.
"""
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from .language import T
from .services import Refusal

PAUSE = 60
RECENT = 7 * 86400  # on the first pass, what was watched this week is suggested, silently
KEEP = 21 * 86400  # beyond that, stop suggesting
REWATCH = 3 * 3600  # reopening a title just watched is not watching it again
QUIET = {"movie": 60, "tv": 600}  # an evening of episodes rings only once
IN_BULK = 12  # this many episodes at once: ticked by hand as watched, not actually watched
ZERO = "00000000-0000-0000-0000-000000000000"


def instant(s):
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", s or "")
    return datetime.fromisoformat(m[1]).replace(tzinfo=timezone.utc).timestamp() if m else 0


class Tracking:
    refract_url, names = "https://getrefract.app/v1", {"letterboxd": "Letterboxd", "refract": "Refract"}

    def __init__(self, db, jellyfin, timezone, mapping, playing, title, listing, send, english):
        """mapping(): Jellyfin identifier -> (kind, tmdb); playing(): {(name, kind, tmdb)} playing right now; title(kind, tmdb): short details;
        listing([1, 2]): "Episodes 1 and 2"; english(tmdb): the title of the film Letterboxd knows."""
        self.db, self.jellyfin, self.timezone, self.mapping, self.playing, self.title = db, jellyfin, timezone, mapping, playing, title
        self.listing, self.send, self.english, self.english_titles, self.only_one = listing, send, english, {}, threading.Lock()

    def day(self, t):
        """Day of the viewing. A film finished at 1 am belongs to the evening before."""
        return (datetime.fromtimestamp(t, self.timezone) - timedelta(hours=4)).date().isoformat()

    # --- linked accounts
    def account(self, who):
        return self.db.one("SELECT * FROM account WHERE who=?", who) or {"who": who, "letterboxd": None, "refract": None, "reminder": 1, "start": None}

    def summary(self, who):
        c = self.account(who)
        return {"letterboxd": bool(c["letterboxd"]), "refract": bool(c["refract"]), "reminder": bool(c["reminder"])}

    def set(self, who, field, value):
        assert field.isalpha()
        with self.db.lock, self.db.c:
            self.db.c.execute("INSERT OR IGNORE INTO account(who) VALUES(?)", (who,))
            self.db.c.execute(f"UPDATE account SET {field}=? WHERE who=?", (value, who))

    def forget(self, who):
        for t in ("account", "seen", "given"):
            self.db.write(f"DELETE FROM {t} WHERE who=?", who)

    def link(self, who, d):
        what = d.get("what")
        if what == "reminder":
            return self.set(who, "reminder", int(d.get("on") is True))
        v = str(d.get("value") or "").strip()
        if what == "letterboxd":
            return self.set(who, "letterboxd", "-" if v else None)
        if what == "refract":
            if not v:
                self.db.write("DELETE FROM given WHERE who=?", who)
                return self.set(who, "refract", None)
            if not re.fullmatch(r"rfk_[\w-]{4,200}", v, re.A):
                raise Refusal(T("The Refract key starts with “rfk_”. Copy it in full."))
            # deletions without a target: they touch nothing, and tell whether the key may write
            for method, path, right in (("GET", "/search/tmdb/603?type=movie", "library:read"), ("DELETE", f"/history/movies/{ZERO}", "history:write"), ("DELETE", f"/ratings/movies/{ZERO}", "ratings:write")):
                try:
                    self.refract(v, method, path)
                except urllib.error.HTTPError as e:
                    if e.code == 401:
                        raise Refusal(T("Refract does not recognise this key. Copy it in full, or create a new one."))
                    if e.code == 403:
                        raise Refusal(T("This key is missing the “{0}” permission. Create a new one with all three permissions.", right))
                    if e.code != 404:
                        raise Refusal(T("Refract is not responding right now, try again later."))
                except OSError:
                    raise Refusal(T("Refract is not responding right now, try again later."))
            self.set(who, "refract", v)
            threading.Thread(target=self.attempt, args=(self.step,), daemon=True).start()
            return
        raise Refusal(T("Unknown account."))

    def attempt(self, f, *a):
        try:
            return f(*a)
        except Exception as e:
            print(f"tracking, {f.__name__}: {type(e).__name__} {e}", flush=True)

    # --- what another diary can change
    def toward(self, c, kind):
        """Where this kind is rated for this account, a key of `names`, or None."""
        return "letterboxd" if kind == "movie" and c["letterboxd"] else "refract" if c["refract"] else None

    def reread(self, who, force=False):
        """Reads the person's diary again, if it is kept elsewhere."""

    def already(self, who, tmdb):
        """Is this film already in their diary?"""
        return False

    def complete(self, who, l):
        """Last touch on the list of titles to rate: the name under which Letterboxd looks for the film."""
        return [x | {"name": self.english_name(x["tmdb"]) or x["title"]} if x["toward"] == "letterboxd" else x for x in l]

    def english_name(self, tmdb):
        if tmdb not in self.english_titles and (n := self.attempt(self.english, tmdb)):
            self.english_titles[tmdb] = n
        return self.english_titles.get(tmdb)

    def finish(self, who, keys, state, at=None):
        for c in keys:
            self.db.write("UPDATE seen SET state=?, finished=?, said=COALESCE(said,?) WHERE who=? AND key=? AND at=COALESCE(?,at)", state, time.time(), time.time(), who, c, at)

    # --- Refract
    def refract(self, key, method, path, body=None, **headers):
        h = {"Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": "pantouflarr/1", **{k.replace("_", "-"): v for k, v in headers.items()}}
        if body is not None:
            h["Content-Type"] = "application/json"
        r = urllib.request.Request(self.refract_url + path, None if body is None else json.dumps(body).encode(), h, method=method)
        with urllib.request.urlopen(r, timeout=15) as f:
            raw = f.read()
        return json.loads(raw) if raw else None

    def episode(self, key, tmdb, s, n):
        """(show identifier, season, episode) at Refract, which counts like TMDB; Sonarr counts like TheTVDB."""
        for order in ("tvdb", "tmdb"):
            d = self.refract(key, "GET", f"/search/tmdb/{tmdb}?" + urllib.parse.urlencode({"type": "episode", "season": s, "number": n, "numbering": order}))["data"]
            if d:
                return d[0]["show"]["ids"]["refract"], d[0]["episode"]["season"], d[0]["episode"]["number"]
        raise Refusal(T("Refract does not know episode {0} of season {1} yet.", n, s))

    def send_refract(self, who, key, ratings):
        """Logs the viewing, then the rating. ratings: {"2/4": 7} per episode, "show" for the show, "film" for a film."""
        token, (kind, tmdb) = self.account(who)["refract"], key.split("/")
        l = [x for x in self.to_rate(who) if "/".join(x["key"].split("/")[:2]) == key]
        if not token or not l:
            raise Refusal(T("There is nothing left to log for this title."))
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            if kind == "movie":
                d = self.refract(token, "GET", f"/search/tmdb/{tmdb}?type=movie")["data"]
                if not d:
                    raise Refusal(T("Refract does not know this film yet."))
                i, x = d[0]["ids"]["refract"], l[0]
                # same viewing, same key: a new attempt after a cutoff does not log it twice
                self.refract(token, "POST", "/history/movies", {"movie_id": i, "watched_at": iso(x["at"])}, Idempotency_Key='"%s"' % hashlib.sha256(f"{who}|{key}|{x['at']}".encode()).hexdigest()[:36])
                if ratings.get("film"):
                    self.refract(token, "PUT", f"/ratings/movies/{i}", {"value": ratings["film"]})
                    self.remember(who, key, ratings["film"])
                return self.finish(who, [x["key"]], "done", x["at"])
            show = None
            for x in l:
                s, n = x["key"].split("/")[2:]
                show, s2, n2 = self.episode(token, tmdb, s, n)
                self.refract(token, "PUT", f"/history/episodes/{show}/{s2}/{n2}", {"watched_at": iso(x["at"])})
                if ratings.get(f"{s}/{n}"):
                    self.refract(token, "PUT", f"/ratings/episodes/{show}/{s2}/{n2}", {"value": ratings[f"{s}/{n}"]})
                if x is not l[-1]:
                    self.finish(who, [x["key"]], "done", x["at"])
            if ratings.get("show"):
                self.refract(token, "PUT", f"/ratings/shows/{show}", {"value": ratings["show"]})
                self.remember(who, key, ratings["show"])
            self.finish(who, [l[-1]["key"]], "done", l[-1]["at"])
        except urllib.error.HTTPError as e:
            print(f"refract {key}: HTTP {e.code} {e.read()[:200]}", flush=True)
            raise Refusal(T("Refract refuses your key. Create a new one and add it again in your profile.") if e.code in (401, 403) else T("Refract did not log everything, try again in a moment."))
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"refract {key}: {type(e).__name__} {e}", flush=True)
            raise Refusal(T("Refract did not log everything, try again in a moment."))

    # --- from the title's page: something watched long ago, here or elsewhere
    def remember(self, who, key, rating):
        self.db.write("INSERT OR REPLACE INTO given VALUES(?,?,?)", who, key, rating)

    def for_details(self, who, kind, tmdb, reread=False):
        """Where this title is rated, and the last rating given from here (out of 10)."""
        toward = self.toward(self.account(who), kind)
        d = self.db.one("SELECT rating FROM given WHERE who=? AND key=?", who, f"{kind}/{tmdb}") if toward == "refract" else None
        return {"toward": toward, "rating": d and d["rating"], **({"name": self.english_name(tmdb)} if toward == "letterboxd" else {})}

    def rate_only(self, who, key, rating):
        """The rating without touching the history: the title was already watched, perhaps already logged."""
        token, (kind, tmdb) = self.account(who)["refract"], key.split("/")
        if self.toward(self.account(who), kind) != "refract":
            raise Refusal(T("Connect Refract in your profile to rate this title."))
        if type(rating) is not int or not 1 <= rating <= 10:
            raise Refusal(T("Choose a rating."))
        try:
            d = self.refract(token, "GET", f"/search/tmdb/{tmdb}?type={'movie' if kind == 'movie' else 'show'}")["data"]
            if not d:
                raise Refusal(T("Refract does not know this title yet."))
            self.refract(token, "PUT", f"/ratings/{'movies' if kind == 'movie' else 'shows'}/{d[0]['ids']['refract']}", {"value": rating})
        except urllib.error.HTTPError as e:
            print(f"refract {key}: HTTP {e.code} {e.read()[:200]}", flush=True)
            raise Refusal(T("Refract refuses your key. Create a new one and add it again in your profile.") if e.code in (401, 403) else T("The rating did not go through, try again in a moment."))
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"refract {key}: {type(e).__name__} {e}", flush=True)
            raise Refusal(T("The rating did not go through, try again in a moment."))
        self.remember(who, key, rating)

    # --- what has just been watched
    def survey(self, c, u, t):
        who, start = c["who"], c["start"]
        l = self.jellyfin("GET", f"/Items?userId={u['Id']}&Recursive=true&IncludeItemTypes=Movie,Episode&Filters=IsPlayed&SortBy=DatePlayed&SortOrder=Descending&Limit=100&EnableImages=false")["Items"]
        inv, known, fresh = self.mapping(), {x["key"]: x for x in self.db.all("SELECT * FROM seen WHERE who=?", who)}, []
        for x in l:
            at, show = instant(x["UserData"].get("LastPlayedDate")), x["Type"] == "Episode"
            key, n = inv.get(x.get("SeriesId") if show else x["Id"]), (x.get("ParentIndexNumber"), x.get("IndexNumber"))
            if not key or not at or show and None in n:
                continue
            key = "/".join(map(str, key + n if show else key))
            k = known.get(key)
            if k and at <= k["at"] + REWATCH or key in {y[0] for y in fresh}:
                continue
            fresh.append((key, at, bool(k)))
        groups = {}
        for key, *_ in fresh:
            g = "/".join(key.split("/")[:2])
            groups[g] = groups.get(g, 0) + 1
        for key, at, rewatch in fresh:
            g = "/".join(key.split("/")[:2])
            old = at < (start or t) - RECENT or start and groups[g] > IN_BULK and key.startswith("tv/")
            rewatch = rewatch or bool(key.startswith("movie/") and self.already(who, int(key.split("/")[1])))
            self.db.write("INSERT OR REPLACE INTO seen VALUES(?,?,?,?,?,?,?,NULL)", who, key, at, t, None if start and not old else t, "former" if old else "rate", int(rewatch))
        if not start:
            self.set(who, "start", t)
        return any(c.startswith("movie/") for c, *_ in fresh)

    def to_rate(self, who):
        """From the most recent title to the oldest; episodes in order."""
        c = self.account(who)
        l = [x for x in self.db.all("SELECT * FROM seen WHERE who=? AND state IN ('rate','open') AND at>? ORDER BY at", who, time.time() - KEEP) if self.toward(c, x["key"].split("/")[0])]
        return sorted(l, key=lambda x: [int(n) for n in x["key"].split("/")[1:]])

    def announce(self, c, name, playing, t):
        g = {}
        for x in self.db.all("SELECT * FROM seen WHERE who=? AND said IS NULL AND state='rate' ORDER BY at", c["who"]):
            g.setdefault(tuple(x["key"].split("/")[:2]), []).append(x)
        for (kind, tmdb), l in g.items():
            toward = self.toward(c, kind)
            if toward and c["reminder"] and t - l[0]["detected"] < 86400:
                if (name, kind, int(tmdb)) in playing:
                    for x in l:  # always ahead: the quiet time counts from the end
                        self.db.write("UPDATE seen SET detected=? WHERE who=? AND key=?", t, c["who"], x["key"])
                    continue
                if t - max(x["detected"] for x in l) < QUIET[kind]:
                    continue
                where = self.names[toward]
                if kind == "movie":
                    text = T("You just watched it. Log it and rate it in {0}.", where)
                else:
                    s = {}
                    for x in l:
                        s.setdefault(int(x["key"].split("/")[2]), []).append(int(x["key"].split("/")[3]))
                    text = " ".join(T("Season {0}, {1}{2}.", k, self.listing(v)[0].lower(), self.listing(v)[1:]) for k, v in sorted(s.items())) + T(" Log and rate in {0}.", where)
                if not self.send(self.title(kind, int(tmdb))["title"], text, f"seen:{kind}/{tmdb}", link="#rate", jf=c["who"]):
                    continue
            for x in l:
                self.db.write("UPDATE seen SET said=? WHERE who=? AND key=? AND at=?", t, c["who"], x["key"], x["at"])

    def step(self, t=None):
        with self.only_one:
            t = t or time.time()
            accounts = [c for c in self.db.all("SELECT * FROM account") if self.toward(c, "movie") or self.toward(c, "tv")]
            if not accounts:
                return
            people, playing = self.jellyfin("GET", "/Users"), self.playing()
            for c in accounts:
                u = next((u for u in people if u["Id"] == c["who"]), None)
                if not u:
                    if people:  # account deleted: its key and history go with it
                        self.forget(c["who"])
                    continue
                try:
                    film = self.survey(c, u, t)
                    self.attempt(self.reread, c["who"], film)  # already logged by the person: do not ring
                    self.announce(c, u["Name"], playing, t)
                except Exception as e:
                    print(f"tracking of {u['Name']}: {type(e).__name__} {e}", flush=True)

    # --- page
    def results(self, who, c):
        """What has just been logged and still shows for a moment."""
        return []

    def overview(self, who):
        c = self.account(who)
        g = {}
        for x in self.to_rate(who) + self.results(who, c):
            g.setdefault("/".join(x["key"].split("/")[:2]), []).append(x)
        out = []
        for key, l in g.items():
            kind, tmdb = key.split("/")
            f = self.attempt(self.title, kind, int(tmdb)) or {"title": T("Title unavailable"), "poster": None}
            at, toward = max(x["at"] for x in l), self.toward(c, kind)
            x = {"key": key, "kind": kind, "tmdb": int(tmdb), "title": f["title"], "poster": f["poster"], "at": datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "day": self.day(at),
                 "toward": toward, "rewatch": bool(l[0]["rewatch"]), "open": l[0]["state"] == "open", "done": l[0]["state"] == "done"}
            if kind == "tv":
                x["episodes"] = [[int(n) for n in y["key"].split("/")[2:]] for y in l]
            out.append(x)
        return sorted(sorted(self.complete(who, out), key=lambda x: x["at"], reverse=True), key=lambda x: x["done"])

    def act(self, who, d):
        key, what = str(d.get("key")), d.get("what")
        if not re.fullmatch(r"(movie|tv)/\d{1,9}", key):
            raise Refusal(T("Unknown title."))
        mine = [x["key"] for x in self.to_rate(who) if "/".join(x["key"].split("/")[:2]) == key]
        if what == "open":
            self.db.write("UPDATE seen SET state='open' WHERE who=? AND key=? AND state='rate'", who, key)
        elif what in ("done", "ignore"):
            self.finish(who, mine, "ignore")
        elif what == "refract":
            ratings = d.get("ratings") if isinstance(d.get("ratings"), dict) else {}
            if not all(type(v) is int and 0 <= v <= 10 for v in ratings.values()):
                raise Refusal(T("Unreadable rating."))
            self.send_refract(who, key, ratings)
        elif what == "rating":
            self.rate_only(who, key, d.get("rating"))
        else:
            raise Refusal(T("Unknown action."))

    def start(self):
        def f():
            time.sleep(40)
            while True:
                self.attempt(self.step)
                time.sleep(PAUSE)
        threading.Thread(target=f, daemon=True).start()
