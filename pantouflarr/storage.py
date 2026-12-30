"""Making room: when the disk will be full, and what can go according to what everyone has watched.

Sizes and deletions go through Sonarr and Radarr, plays come from Jellyfin. With qBittorrent, a title is only suggested once its mandatory
sharing is over, and its torrents go with it; without it, only the library is touched.
When in doubt (Jellyfin does not know everything, a service does not answer), nothing is suggested.
"""
import os
import shutil
import subprocess
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import language
from .language import T
from .services import Refusal

RECENT = 60  # days: a title played, or a show followed, more recently than this is not suggested
ABANDONED = 90  # days without coming back before a started title counts as abandoned
KEEP = 900
LIMIT = 200  # suggestions per kind
REASONS = ("never", "seen", "abandoned")


def at(iso):
    return datetime.fromisoformat(iso[:19] + "+00:00").timestamp() if iso else 0


def go(o):
    if o >= 2**30:
        n = f"{o / 2**30:.1f}"
        return f"{n.replace('.', ',') if language.code == 'fr' else n} {T('GB')}"
    return f"{max(1, round(o / 2**20))} {T('MB')}"


def reason(views, t, age):
    """views: [(finished, started, last play)] per person. Returns "never", "seen", "abandoned" or None."""
    active = [v for v in views if v[0] or v[1]]
    latest = max((v[2] for v in active), default=0)
    if age < RECENT:  # even when watched right away, a recent title may still be useful to others
        return None
    if not active:
        return "never"
    if t - latest < RECENT * 86400:
        return None
    if all(v[0] for v in active):
        return "seen"
    return "abandoned" if t - latest >= ABANDONED * 86400 else None


def project(points, total):
    """points: [(day, bytes used)]. Average line of the last 60 days. Returns ("filling", "stable" or "short", date of the full disk or None)."""
    pts = [(time.mktime(time.strptime(j, "%Y-%m-%d")) / 86400, p) for j, p in points[-60:]]
    if len(pts) < 3:
        return "short", None
    mx, my = sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts)
    slope = sum((x - mx) * (y - my) for x, y in pts) / sum((x - mx) ** 2 for x, _ in pts)
    if slope <= 0:
        return "stable", None
    left = max(0, total - pts[-1][1]) / slope
    return "filling", time.strftime("%Y-%m-%d", time.localtime((pts[-1][0] + left) * 86400)) if left < 3 * 365 else None


def read_quota():
    """(used, total) from the `quota` command, the one of shared machines."""
    for row in subprocess.run(["quota", "-w"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL).stdout.splitlines():
        m = row.split()
        if len(m) >= 4 and m[0].startswith("/") and all(x.rstrip("*").isdigit() for x in m[1:4]):
            total = int(m[3]) or int(m[2])
            if total:
                return int(m[1].rstrip("*")) * 1024, total * 1024
    raise OSError(T("the quota command returns nothing here"))


def is_loose(x):
    """A torrent without a folder of its own: its content is mixed with the others', leave it alone."""
    path, folder = ((x.get(k) or "").rstrip("/") for k in ("content_path", "save_path"))
    return not path or path == folder


class Storage:
    def __init__(self, db, jellyfin, mapping, requests, jobs, sonarr=None, radarr=None, qbit=None, days=10, measure="", wanted=set):
        """mapping(): Jellyfin identifier -> (kind, tmdb); requests(): accepted requests; days: sharing to finish before suggesting; wanted(): {(kind, tmdb)} someone wants to watch"""
        self.db, self.jellyfin, self.mapping, self.requests, self.jobs = db, jellyfin, mapping, requests, jobs
        self.sonarr, self.radarr, self.qbit, self.days, self.measure = sonarr, radarr, qbit, days, measure
        self.wanted, self.lock, self.cache = wanted, threading.Lock(), (0, None)

    # --- disk
    def disk(self):
        """(used, total), and one point a day to know how fast it fills up."""
        if self.measure == "quota":
            used, total = read_quota()
        elif self.measure:
            u = shutil.disk_usage(self.measure)
            used, total = u.total - u.free, u.total
        else:
            used, total = self.arr_disk()
        self.db.write("INSERT OR REPLACE INTO measure VALUES(?,?)", time.strftime("%Y-%m-%d"), used)
        return {"used": used, "total": total}

    def arr_disk(self):
        """The disk that holds the library, as seen by Radarr or Sonarr."""
        for a in (self.radarr, self.sonarr):
            if a:
                roots = [x["path"] for x in a("GET", "/rootfolder")]
                l = [d for d in a("GET", "/diskspace") if d.get("totalSpace") and any(r.startswith(d["path"]) for r in roots)]
                if l:
                    d = max(l, key=lambda d: len(d["path"]))
                    return d["totalSpace"] - d["freeSpace"], d["totalSpace"]
        raise OSError(T("neither Sonarr nor Radarr gives the disk size"))

    # --- what can go
    def read(self):
        with self.lock:
            if time.time() - self.cache[0] > KEEP:
                self.cache = (time.time(), self.compute())
            return self.cache[1]

    def forget(self):
        self.cache = (0, None)

    def units(self):
        """Everything Sonarr and Radarr manage: {key: {kind, id, tmdb, season, size, count}}. One key = one film, or one season."""
        out = {}
        for m in self.radarr("GET", "/movie", timeout=60) if self.radarr else ():
            if m.get("hasFile") and m.get("tmdbId"):
                out["movie", m["tmdbId"], None] = {"id": m["id"], "title": m["title"], "size": m.get("sizeOnDisk") or 0, "nb": 1, "path": (m.get("movieFile") or {}).get("path")}
        for s in self.sonarr("GET", "/series", timeout=60) if self.sonarr else ():
            for n in s.get("seasons") or []:
                x = n.get("statistics") or {}
                if x.get("episodeFileCount") and s.get("tmdbId"):
                    out["tv", s["tmdbId"], n["seasonNumber"]] = {"id": s["id"], "title": s["title"], "size": x.get("sizeOnDisk") or 0, "nb": x["episodeFileCount"]}
        return out

    def plays(self):
        """{key: {"item", "title", "arrived", "eps": {episode: {person: (finished, started, last)}}}}, and the keys not to touch (favourites, shows being followed)."""
        inv, people = self.mapping(), [u for u in self.jellyfin("GET", "/Users") if not u["Policy"]["IsDisabled"]]
        with ThreadPoolExecutor(6) as ex:
            lists = list(ex.map(lambda u: self.jellyfin("GET", f"/Items?userId={u['Id']}&Recursive=true&IncludeItemTypes=Movie,Episode,Series&EnableImages=false&Fields=DateCreated", timeout=60)["Items"], people))
        out, liked, followed = {}, set(), {}
        for u, l in zip(people, lists):
            for x in l:
                d, carrier = x.get("UserData") or {}, x["Id"] if x["Type"] != "Episode" else x.get("SeriesId")
                title = inv.get(carrier)
                if not title:
                    continue
                if d.get("IsFavorite"):
                    liked.add(title)
                if x["Type"] == "Series" or x.get("LocationType") == "Virtual":
                    continue
                read = at(d.get("LastPlayedDate"))
                followed[title] = max(followed.get(title, 0), read)
                key = (*title, x.get("ParentIndexNumber") if title[0] == "tv" else None)
                e = out.setdefault(key, {"item": carrier, "title": x.get("SeriesName") or x["Name"], "arrived": 0, "eps": {}, "ids": set()})
                e["arrived"] = max(e["arrived"], at(x.get("DateCreated")))
                e["ids"].add(x["Id"])
                # two files of the same film count as one: watching it once is enough
                v, before = e["eps"].setdefault(x.get("IndexNumber") if title[0] == "tv" else 0, {}), (False, False, 0)
                before = v.get(u["Name"], before)
                v[u["Name"]] = (before[0] or bool(d.get("Played")), before[1] or bool(d.get("PlaybackPositionTicks")), max(before[2], read))
        return out, liked, followed

    def attached(self, keys, units):
        """The torrents of each title and what else each one carries: {key: {hash}}, {hash: {key}}, {hash: torrent}."""
        active = {t["hash"].lower(): t for t in self.qbit.torrents()}
        doubtful = set()
        by_id = {(k[0], u["id"], k[2]): k for k, u in units.items()}

        def imported(a, path, **q):
            l = a("GET", path, timeout=60, **q)
            return [h for h in (l if isinstance(l, list) else l["records"]) if h["eventType"] == "downloadFolderImported" and h.get("downloadId")]

        def own(key):
            i = units[key]["id"]
            l = imported(self.radarr, "/history/movie", movieId=i) if key[0] == "movie" else imported(self.sonarr, "/history/series", seriesId=i, seasonNumber=key[2])
            former = {h["downloadId"].lower() for h in l}
            if not former & active.keys() and self.linked_elsewhere(key, units[key], bool(former)):
                doubtful.add(key)
            return former & active.keys()

        def gate(h):
            """Every title that came from this torrent. A title gone from the library no longer counts."""
            out = {by_id.get(("movie", x["movieId"], None)) for x in (imported(self.radarr, "/history", page=1, pageSize=1000, downloadId=h.upper()) if self.radarr else ())}
            out |= {by_id.get(("tv", x["seriesId"], (x.get("episode") or {}).get("seasonNumber"))) for x in (imported(self.sonarr, "/history", page=1, pageSize=1000, downloadId=h.upper(), includeEpisode=True) if self.sonarr else ())}
            return out - {None}
        with ThreadPoolExecutor(6) as ex:
            links = dict(zip(keys, ex.map(own, keys)))
            hs = sorted(set().union(*links.values()))
            content = dict(zip(hs, ex.map(gate, hs)))
        # the same file shared on several trackers: deleting one would break the others, they go together
        places = {}
        for h, x in active.items():
            if not is_loose(x):
                places.setdefault(x["content_path"], set()).add(h)
        for key, l in links.items():
            for h in list(l):
                for j in set() if is_loose(active[h]) else places[active[h]["content_path"]]:
                    if j not in content:
                        content[j] = gate(j)
                    l.add(j)
        return links, content, active, doubtful

    def linked_elsewhere(self, key, u, known):
        """No torrent found: is the file shared anyway? A file with a second name on the disk probably still is.
        File out of reach from here: trust the history, if there is one."""
        paths = [u.get("path")] if key[0] == "movie" else [f.get("path") for f in self.sonarr("GET", "/episodefile", seriesId=u["id"], timeout=60) if f["seasonNumber"] == key[2]]
        try:
            return any(os.stat(c or "").st_nlink > 1 for c in paths) or not paths
        except OSError:
            return not known

    def compute(self):
        t = time.time()
        units, (read, liked, followed), requests = self.units(), self.plays(), self.requests()
        try:
            disk = self.disk()
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            print(f"storage, disk size: {type(e).__name__} {e}", flush=True)
            disk = None

        def judge(keys):
            """The reason to suggest these titles together, and (finished, started, last play) per person."""
            eps = [v for k in keys for v in read[k]["eps"].values()]
            people = {n for v in eps for n in v}
            views = {n: (all(v.get(n, (0,))[0] for v in eps), any(any(v[n][:2]) for v in eps if n in v), max(v[n][2] for v in eps if n in v)) for n in people}
            return reason(views.values(), t, (t - max(read[k]["arrived"] for k in keys)) / 86400), views
        wanted = self.wanted()
        # everything must be known to Jellyfin: when in doubt, do not suggest
        good = [k for k, u in units.items() if k in read and len(read[k]["ids"]) >= u["nb"] and k[:2] not in liked and t - followed.get(k[:2], 0) >= RECENT * 86400 and judge([k])[0]]
        good = [k for k in good if k[:2] not in wanted or judge([k])[0] != "never"]
        good = [k for g in REASONS for k in sorted((k for k in good if judge([k])[0] == g), key=lambda k: -units[k]["size"])[:LIMIT]]
        links, content, active, doubtful = self.attached(good, units) if self.qbit else ({}, {}, {}, set())
        good = [k for k in good if k not in doubtful]
        # a torrent carrying several seasons ties them: they go together, or not at all
        group = {k: {k} for k in good}
        for k in good:
            for h in links.get(k, ()):
                g = group[k].union(*(group.get(x, {x}) for x in content[h]))
                for x in g:
                    group[x] = g
        out, results = [], set()
        for k in good:
            g = sorted(group[k], key=lambda x: (x[0], x[1], x[2] or 0))
            if k in results:
                continue
            results |= set(g)
            hs = set().union(*(links.get(x, set()) for x in g))
            if not set(g) <= set(good) or any(is_loose(active[h]) or (active[h].get("seeding_time") or 0) < self.days * 86400 for h in hs):
                continue
            # a torrent much bigger than the title carries something else the history does not mention
            if any((active[h].get("size") or 0) > 1.3 * sum(units[x]["size"] for x in g) for h in hs):
                continue
            cause, views = judge(g)
            if not cause:
                continue
            titles, seasons = {x[:2] for x in g}, [x[2] for x in g if x[0] == "tv"]
            x = read[g[0]]
            out.append({"name": " ".join("/".join(str(y) for y in x if y is not None) for x in g), "title": x["title"] if len(titles) == 1 else T("{0} and {1} others", x["title"], len(titles) - 1) if len(titles) > 2 else T("{0} and 1 other", x["title"]),
                        "size": sum(units[y]["size"] for y in g), "cause": cause, "age": int((t - max(read[y]["arrived"] for y in g)) / 86400), "season": seasons[0] if len(seasons) == 1 else None, "seasons": len(seasons),
                        "image": f"poster/{x['item']}", "seen": sorted(n for n, v in views.items() if v[0]), "started": sorted(n for n, v in views.items() if v[1] and not v[0]),
                        "latest": max((v[2] for v in views.values()), default=0) or None,
                        "who": next((d["name"] for d in requests if (d["kind"], d["tmdb"]) == g[0][:2] and (not seasons or d["seasons"] & set(seasons))), None),
                        "link": f"#details/{g[0][0]}/{g[0][1]}" if len(titles) == 1 else None, "only": bool(hs) and all((active[h].get("num_complete") or 0) <= 1 for h in hs),
                        "_keys": g, "_hashes": sorted(hs)})
        out.sort(key=lambda x: -x["size"])
        films, series = (sum(u["size"] for k, u in units.items() if k[0] == g) for g in ("movie", "tv"))
        parts = [(T("Films"), films), (T("Shows"), series), (T("Everything else"), disk["used"] - films - series if disk else 0)]
        state, full = project([(x["day"], x["used"]) for x in self.db.all("SELECT * FROM measure ORDER BY day")], disk["total"]) if disk else ("short", None)
        return {"disk": disk, "full": full, "state": state, "parts": [{"name": n, "size": x} for n, x in parts if x > 2 ** 30], "torrents": bool(self.qbit),
                "since": min((v[2] for x in read.values() for e in x["eps"].values() for v in e.values() if v[2]), default=None), "listing": out, "at": t}

    def page(self):
        r = self.read()
        return {**r, "busy": self.jobs.busy.get("storage"), "results": self.jobs.recents(), "listing": [{k: v for k, v in x.items() if k[0] != "_"} for x in r["listing"]]}

    # --- deletion
    def clear(self, x):
        """Sonarr and Radarr first, which also stop monitoring the title; the torrents afterwards."""
        ids = self.units()
        for k in x["_keys"]:
            u = ids.get(k)
            if not u:
                raise Refusal(T("this title has changed in the meantime"))
            if k[0] == "movie":
                self.radarr("DELETE", f"/movie/{u['id']}", deleteFiles=True, addImportExclusion=False, timeout=120)
                continue
            # stop monitoring before deleting: otherwise Sonarr downloads it again at once
            s = self.sonarr("GET", f"/series/{u['id']}")
            for n in s["seasons"]:
                if n["seasonNumber"] == k[2]:
                    n["monitored"] = False
            self.sonarr("PUT", f"/series/{u['id']}", s, 60)
            eps = self.sonarr("GET", "/episode", seriesId=u["id"], seasonNumber=k[2])
            self.sonarr("PUT", "/episode/monitor", {"episodeIds": [e["id"] for e in eps], "monitored": False}, 60)
            files = [f["id"] for f in self.sonarr("GET", "/episodefile", seriesId=u["id"]) if f["seasonNumber"] == k[2]]
            if files:
                self.sonarr("DELETE", "/episodefile/bulk", {"episodeFileIds": files}, 120)
        if x["_hashes"]:
            self.qbit.delete(x["_hashes"])

    def free(self, names):
        """Does the whole computation again: only what is still suggested is deleted. One by one: a failure does not stop the others."""
        self.forget()
        current, results = {x["name"]: x for x in self.read()["listing"]}, []
        for n in dict.fromkeys(names):
            if n not in current:
                continue
            try:
                self.clear(current[n])
                results.append(current[n])
                print(f"storage: {current[n]['title']} ({n}) deleted, {go(current[n]['size'])}", flush=True)
            except (OSError, ValueError, KeyError, Refusal) as e:
                print(f"storage, {n}: {type(e).__name__} {e} {e.read()[:200] if isinstance(e, urllib.error.HTTPError) else ''}", flush=True)
        self.forget()
        rates, said = len(set(names)) - len(results), go(sum(x["size"] for x in results))
        if not results:
            raise Refusal(T("Nothing was deleted: these titles are no longer suggested, or a service refused."))
        return (T("{0} titles deleted, {1}", len(results), said) if len(results) > 1 else T("1 title deleted, {0}", said)) + (T(", {0} failed", rates) if rates else "")

    def ask(self, names, after=lambda: None):
        if not isinstance(names, list) or not 0 < len(names) <= 50 or not all(isinstance(x, str) for x in names):
            raise Refusal(T("Choose at least one title."))
        self.jobs.launch("storage", T("Deleting {0}", language.plural(len(names), "title")), lambda: self.free(names), after)
