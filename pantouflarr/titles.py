"""Titles: search, the full details of a film or show (TMDB and requests through Seerr, file and viewings through Jellyfin), and sending a request."""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor

from . import language
from .language import T
from .services import Refusal

LANGUAGES = {"fra": "French", "fre": "French", "eng": "English", "jpn": "Japanese", "kor": "Korean", "spa": "Spanish", "deu": "German", "ger": "German",
           "ita": "Italian", "por": "Portuguese", "zho": "Chinese", "chi": "Chinese", "rus": "Russian", "ara": "Arabic", "swe": "Swedish", "dan": "Danish", "nor": "Norwegian",
           "nld": "Dutch", "dut": "Dutch", "pol": "Polish", "hin": "Hindi", "tur": "Turkish"}
WEEK = 7 * 86400


def file(sources):
    """Sums up one or several video files."""
    if not sources:
        return None
    tracks = [[p for p in s.get("MediaStreams") or []] for s in sources]
    video = Counter(next((p.get("DisplayTitle") for p in l if p["Type"] == "Video"), None) for l in tracks).most_common(1)[0][0]

    def languages(kind):
        c = Counter(T(LANGUAGES.get(x, x)) for l in tracks for x in {p.get("Language") for p in l if p["Type"] == kind} if x and x != "und")
        return [k for k, _ in c.most_common(6)]
    return {"video": video, "audio": languages("Audio"), "under": languages("Subtitle"), "size": sum(s.get("Size") or 0 for s in sources), "nb": len(sources)}


def request_state(r):
    m = r.get("media") or {}
    if r["status"] == 1:
        return "waiting", T("To approve")
    if r["status"] == 3:
        return "neutral", T("Declined")
    if r["status"] == 4:
        return "trouble", T("Failed")
    if r["status"] == 5 or m.get("status") == 5:
        return "ok", T("Here")
    if m.get("downloadStatus"):
        return "neutral", T("Downloading")
    return "neutral", T("Partly here") if m.get("status") == 4 else T("Searching")


class Titles:
    def __init__(self, db, jellyfin, seerr):
        self.db, self.seerr, self.jf = db, seerr, jellyfin
        self.workers = ThreadPoolExecutor(10, "title")
        self.ratings_workers = ThreadPoolExecutor(3, "rating")
        self.mapping_lock, self._mapping = threading.Lock(), (0, {}, {})

    def jellyfin(self, path):
        return self.jf("GET", path)

    def brief(self, kind, tmdb):
        """Title, poster and wide image, kept for a week."""
        key = f"{kind}/{tmdb}"
        r = self.db.one("SELECT content, at FROM title WHERE key=?", key)
        if r and time.time() - r["at"] < WEEK:
            return json.loads(r["content"])
        try:
            x = self.seerr("GET", f"/{kind}/{tmdb}?language={language.code}")
        except (OSError, ValueError):
            if r:
                return json.loads(r["content"])
            raise
        f = {"title": x.get("title") or x.get("name") or T("Untitled"), "poster": x.get("posterPath"), "background": x.get("backdropPath")}
        self.db.write("INSERT OR REPLACE INTO title VALUES(?,?,?)", key, json.dumps(f, ensure_ascii=False), time.time())
        return f

    # --- Jellyfin
    def mapping(self):
        """(kind, tmdb) -> Jellyfin identifier, and the reverse."""
        with self.mapping_lock:
            if time.time() - self._mapping[0] > 60:
                available, inv = {}, {}
                for x in self.jellyfin("/Items?Recursive=true&IncludeItemTypes=Movie,Series&Fields=ProviderIds&EnableImages=false")["Items"]:
                    t = (x.get("ProviderIds") or {}).get("Tmdb")
                    if t and t.isdigit():
                        key = ("tv" if x["Type"] == "Series" else "movie", int(t))
                        available.setdefault(key, x["Id"])
                        inv[x["Id"]] = key
                self._mapping = (time.time(), available, inv)
            return self._mapping[1], self._mapping[2]

    def viewer(self, u, item, show):
        i = self.jellyfin(f"/Items?userId={u['Id']}&ids={item}&Fields=RecursiveItemCount")["Items"]
        if not i:
            return None  # library closed to this person
        d = i[0]["UserData"]
        v = {"id": u["Id"], "name": u["Name"], "state": "no", "at": d.get("LastPlayedDate")}
        if not show:
            pct = round(d.get("PlayedPercentage") or 0)
            if d.get("PlaybackPositionTicks") and pct:
                v.update(state="busy", pct=pct)
            elif d.get("Played"):
                v["state"] = "seen"
            return v
        total = i[0].get("RecursiveItemCount") or 0
        watched = max(0, total - (d.get("UnplayedItemCount") or 0)) if not d.get("Played") else total
        r = self.jellyfin(f"/Items?userId={u['Id']}&ParentId={item}&Recursive=true&IncludeItemTypes=Episode&SortBy=DatePlayed&SortOrder=Descending&Limit=1")["Items"]
        x = r[0] if r and r[0]["UserData"].get("LastPlayedDate") else None
        if watched or x:
            v.update(state="seen" if total and watched >= total else "busy", watched=watched, total=total, at=x and x["UserData"]["LastPlayedDate"],
                     latest=x and T("S{0} E{1}", x.get('ParentIndexNumber'), x.get('IndexNumber')))
        return v

    def on_jellyfin(self, kind, tmdb):
        item = self.mapping()[0].get((kind, tmdb))
        if not item:
            return {"present": False}
        show = kind == "tv"
        people = [u for u in self.jellyfin("/Users") if not u["Policy"]["IsDisabled"]]
        watched = list(self.workers.map(lambda u: self.viewer(u, item, show), people))
        q = f"ParentId={item}&Recursive=true&IncludeItemTypes=Episode" if show else f"ids={item}"
        eps = self.jellyfin(f"/Items?{q}&Fields=MediaSources,DateCreated")["Items"]
        eps = [x for x in eps if x.get("MediaSources")]
        seasons = Counter(x.get("ParentIndexNumber") for x in eps) if show else {}
        return {"present": bool(eps), "item": item, "arrived": max((x["DateCreated"] for x in eps), default=None), "file": file([x["MediaSources"][0] for x in eps]),
                "available": {str(k): n for k, n in seasons.items() if k is not None}, "watched": [v for v in watched if v]}

    # --- details
    def search(self, kind, q):
        """Films or shows from TMDB, through Seerr, with what is already there."""
        q = re.sub(r"\s+", " ", q).strip()[:100]
        if len(q) < 2:
            return []
        # Seerr's search mixes films, shows and people: three pages to keep enough of the right kind
        with ThreadPoolExecutor(3) as ex:
            pages = list(ex.map(lambda n: self.seerr("GET", f"/search?language={language.code}&page={n}&query={urllib.parse.quote(q, safe='')}")["results"], (1, 2, 3)))
        try:
            available = self.mapping()[0]
        except Exception as e:  # without Jellyfin, the state comes from Seerr
            print(f"search, jellyfin: {e}", flush=True)
            available = {}
        out = {}
        for x in (x for p in pages for x in p):
            if x.get("mediaType") != kind or x["id"] in out:
                continue
            s = (x.get("mediaInfo") or {}).get("status")
            state = "partial" if s == 4 else "available" if (kind, x["id"]) in available or s == 5 else "request" if s in (2, 3) else ""
            out[x["id"]] = {"kind": kind, "tmdb": x["id"], "title": x.get("title") or x.get("name") or T("Untitled"), "year": (x.get("releaseDate") or x.get("firstAirDate") or "")[:4],
                            "poster": x.get("posterPath"), "state": state}
        # a title without a poster is almost always an empty entry: to the end
        return sorted(out.values(), key=lambda x: not x["poster"])[:30]

    def read(self, kind, tmdb):
        j = self.viewer_workers(self.on_jellyfin, kind, tmdb)
        x = self.seerr("GET", f"/{kind}/{tmdb}?language={language.code}")
        info = x.get("mediaInfo") or {}
        requests = []
        for r in sorted(info.get("requests") or [], key=lambda r: r["createdAt"], reverse=True):
            r = {**r, "media": info}
            requests.append({"number": r["requestedBy"]["id"], "who": r["requestedBy"]["displayName"], "at": r["createdAt"], "kind": request_state(r)[0], "state": request_state(r)[1],
                             "status": r["status"], "seasons": sorted(s["seasonNumber"] for s in r.get("seasons") or [])})
        try:
            jf = j.result(25)
        except Exception as e:
            print(f"details {kind}/{tmdb}, jellyfin: {type(e).__name__} {e}", flush=True)
            jf = {"present": None}
        date = x.get("releaseDate") or x.get("firstAirDate") or ""
        cr = x.get("credits") or {}
        videos = [v for v in x.get("relatedVideos") or [] if v.get("site") == "YouTube" and v.get("type") == "Trailer"]
        f = {"kind": kind, "tmdb": tmdb, "title": x.get("title") or x.get("name"), "original": x.get("originalTitle") or x.get("originalName"), "release": date, "year": date[:4],
             "duration": x.get("runtime") or (x.get("episodeRunTime") or [None])[0], "genres": [g["name"] for g in x.get("genres") or []][:4], "summary": x.get("overview") or "",
             "background": x.get("backdropPath"), "poster": x.get("posterPath"),
             "by": [c["name"] for c in cr.get("crew") or [] if c.get("job") == "Director"][:3] if kind == "movie" else [c["name"] for c in x.get("createdBy") or []][:3],
             "cast": [{"name": c["name"], "role": c.get("character") or "", "photo": c.get("profilePath")} for c in (cr.get("cast") or [])[:12]],
             "trailer": f"https://www.youtube.com/watch?v={videos[0]['key']}" if videos and re.fullmatch(r"[\w-]{5,20}", videos[0].get("key") or "") else None,
             "tmdb_rating": round(x["voteAverage"], 1) if x.get("voteCount") else None, "requests": requests, **jf}
        busy = {s for d in requests if d["status"] in (1, 2) for s in d["seasons"]}
        f["request"] = any(d["status"] in (1, 2) for d in requests)
        if kind == "tv":
            f["finished"] = x.get("status") in ("Ended", "Canceled")
            available, tracking = jf.get("available") or {}, {s["seasonNumber"]: s["status"] for s in info.get("seasons") or []}
            f["seasons"] = []
            for s in x.get("seasons") or []:
                n, nb, here = s["seasonNumber"], s.get("episodeCount") or 0, available.get(str(s["seasonNumber"]), 0)
                if n == 0:
                    continue
                state = "available" if here and (here >= nb or tracking.get(n) == 5) else "requested" if n in busy or tracking.get(n) in (2, 3) else "partial" if here else "missing"
                f["seasons"].append({"n": n, "episodes": nb, "here": here, "state": state, "year": (s.get("airDate") or "")[:4]})
        return f

    def viewer_workers(self, f, *a):
        """A separate thread: the details already use the workers for the viewers."""
        r = Future()

        def make():
            try:
                r.set_result(f(*a))
            except Exception as e:
                r.set_exception(e)
        threading.Thread(target=make, daemon=True).start()
        return r

    # --- ratings
    def ratings(self, kind, tmdb, others=()):
        """The ratings Seerr gathers, and those of extensions (others: functions of (kind, tmdb)). A mute source does not hide the others."""
        def on(f, *a):
            try:
                return f(*a)
            except Exception as e:
                print(f"ratings {kind}/{tmdb}: {type(e).__name__} {e}", flush=True)
                return None
        film = kind == "movie"
        more = [self.ratings_workers.submit(on, f, kind, tmdb) for f in others]
        r = on(self.seerr, "GET", f"/movie/{tmdb}/ratingscombined" if film else f"/tv/{tmdb}/ratings") or {}
        rt, im = (r.get("rt") or {}, r.get("imdb") or {}) if film else (r, {})
        out = {"imdb": im.get("criticsScore"), "critics": rt.get("criticsScore"), "public": rt.get("audienceScore")}
        out["more"] = []
        for x in more:
            try:
                d = x.result(25) or {}
            except TimeoutError:  # it drags on: the rating will be there next time
                d = {}
            out["more"] += d.pop("more", [])
            out |= d
        return out

    # --- request
    def tvdb(self, tmdb):
        """The TVDB number to attach when TMDB does not give it yet: without it, Seerr deletes the request.
        None if TMDB already gives it, 0 if no match is certain."""
        x = self.seerr("GET", f"/tv/{tmdb}?language={language.code}")
        if (x.get("externalIds") or {}).get("tvdbId") or (x.get("mediaInfo") or {}).get("tvdbId"):
            return None
        n = {z["tvdbId"] for z in self.seerr("GET", f"/service/sonarr/lookup/{tmdb}", timeout=40) if z.get("tmdbId") == tmdb and z.get("tvdbId")}
        return n.pop() if len(n) == 1 else 0

    def ask(self, kind, tmdb, seasons, on_behalf):
        """Requests with the rights of member number `on_behalf`. Returns true if it awaits an approval."""
        body = {"mediaType": kind, "mediaId": tmdb}
        if kind == "tv":
            body["seasons"] = seasons
        try:
            if kind == "tv" and (n := self.tvdb(tmdb)) is not None:
                if not n:
                    raise Refusal(T("This show is too recent to be recognised: nothing was requested. Request it in Seerr, which will let you pick the right one."))
                body["tvdbId"] = n
            r = self.seerr("POST", "/request", body, on_behalf=on_behalf, timeout=40)
        except urllib.error.HTTPError as e:
            if e.code == 409:
                raise Refusal(T("This title is already requested."))
            if e.code == 403:  # no right to request, or quota reached
                raise Refusal(T("Seerr does not accept your request: your account is not allowed to, or you have reached your limit."))
            print(f"request {kind}/{tmdb}: HTTP {e.code} {e.read()[:200]}", flush=True)
            raise Refusal(T("Seerr refused the request."))
        if not isinstance(r, dict) or not r.get("id"):
            raise Refusal(T("Nothing new to request: it is already on its way."))
        print(f"requested: {kind}/{tmdb} {seasons or ''} by {on_behalf}", flush=True)
        return r.get("status") == 1
