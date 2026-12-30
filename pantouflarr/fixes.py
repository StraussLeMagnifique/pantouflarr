""""Needs attention", for the administrator: what calls for a decision, with the button that settles it.

Services that no longer answer, with their restart if a command is given, trackers Prowlarr has set aside, downloads Sonarr or Radarr cannot file.
The page only sends a key and a choice; what is run is decided here, from the current list.
"""
import json
import re
import subprocess
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import language
from .language import T
from .services import Refusal

KEEP = 30  # seconds between two surveys
RESTART = 150  # seconds left for an app to come back
OUTAGE = 6 * 3600  # a shorter tracker cutoff settles by itself
MONTHS = "January February March April May June July August September October November December".split()
STUCK = {"importPending", "importBlocked", "failedPending", "failed"}
SEASON = re.compile(r"\bS(\d{1,2})(?:\s?E(\d{1,3}))?\b", re.I)
CUT = re.compile(r"\b(?:19|20)\d\d\b|\b(?:multi|french|truefrench|vostfr|vff|vfq|vf2|proper|repack|integrale?|1080p|2160p|720p|bluray|web|webrip|x264|x265)\b", re.I)


def tidy(name):
    """"New.Girl.S02.Multi.WEBRip…" becomes "New Girl, season 2"."""
    n = re.sub(r"\.(mkv|mp4|avi|iso|zip)$", "", name, flags=re.I)
    n = re.sub(r"[._\s]+", " ", re.sub(r"^\s*\[[^\]]*\]\s*", "", n))
    s, c = SEASON.search(n), CUT.search(n, 1)
    t = n[:min([m.start() for m in (s, c) if m and m.start() > 0] or [len(n)])].strip(" -([") or name
    if s and s.start() > 0:
        t += T(", season {0}", int(s[1])) + (T(", episode {0}", int(s[2])) if s[2] else "")
    return t


def day(d):
    return f"{d.day}{'er' * (d.day == 1 and language.code == 'fr')} {T(MONTHS[d.month - 1])}"


def since(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()


def cause(e):
    """Why a tracker refuses, from Prowlarr's answer to its test."""
    try:
        m = " ".join(f"{x.get('errorMessage')} {x.get('detailedDescription')}" for x in json.loads(e.read()))
    except (ValueError, AttributeError, TypeError):
        m = ""
    if re.search(r"\b40[13]\b|unauthorized|forbidden|api ?key", m, re.I):
        return T("access denied, the key probably needs renewing in Prowlarr")
    return T("the connection is cut") if re.search(r"HTTP/2|aborted|connect|timed? ?out", m, re.I) else T("it answers with an error")


def version(said):
    v = (said.get("version") or said.get("Version")) if isinstance(said, dict) else said
    m = re.match(r"v?(\d+(?:\.\d+){0,2})", v) if isinstance(v, str) else None
    return m[1] if m else None


class Jobs:
    """Long actions: in the background, one at a time per topic; their result shows at the bottom of the page."""

    def __init__(self):
        self.lock, self.busy, self.results, self.number = threading.Lock(), {}, [], 0

    def launch(self, key, text, f, after=lambda: None):
        with self.lock:
            if key in self.busy:
                raise Refusal(T("This is already in progress."))
            self.busy[key] = text

        def job():
            try:
                ok, said = True, f()
            except Refusal as e:
                ok, said = False, str(e)
            except Exception as e:
                print(f"{key}: {type(e).__name__} {e}", flush=True)
                ok, said = False, T("The action did not finish, try again.")
            print(f"{key}: {said}", flush=True)
            after()
            with self.lock:
                self.busy.pop(key, None)
                if said:
                    self.number += 1
                    self.results = [*self.results[-9:], {"n": f"{int(time.time())}-{self.number}", "ok": ok, "text": said, "at": time.time()}]
        threading.Thread(target=job, daemon=True).start()

    def recents(self):
        return [f for f in self.results if time.time() - f["at"] < 120]


class Fixes:
    def __init__(self, jobs, tests, sonarr=None, radarr=None, prowlarr=None, restarts=None, cutoff=lambda name: ""):
        """tests: {name: function that fails if the service does not answer}. restarts: {name: command}. cutoff(name): who would be interrupted."""
        self.restarts, self.cutoff, self.relaunched, self.states = restarts or {}, cutoff, {}, {}
        self.extensions, self.permanent = {}, []  # permanent: what will not change before a restart
        self.jobs, self.tests, self.prowlarr = jobs, tests, prowlarr
        self.arrs = {n: a for n, a in (("Sonarr", sonarr), ("Radarr", radarr)) if a}
        self.lock, self.seen, self.causes, self.rates = threading.Lock(), (0, [], set()), {}, {}
        self.workers = ThreadPoolExecutor(10, "fixes")

    # --- survey
    def survey(self):
        """(problems, kinds whose state is really known)"""
        with self.lock:
            if time.time() - self.seen[0] > KEEP:
                outages = list(self.workers.map(self.attempt, self.tests))
                mute = {p["title"] for p in outages if p}
                out, known = self.permanent + [p for p in outages if p], {"extension"} | {f"app:{n}" for n in self.tests if n not in self.rates}  # a first miss leaves it in doubt
                sources = [("tracker", self.trackers)] if self.prowlarr and "Prowlarr" not in mute else []
                sources += [(f"file:{n}", lambda n=n: self.stuck(n)) for n in self.arrs if n not in mute]
                sources += [(f"ext-{n}", p.rows) for n, p in self.extensions.items() if p.sources]
                for kind, f in [(g, self.workers.submit(f)) for g, f in sources]:
                    try:
                        out += f.result(40)
                        known.add(kind)
                    except Exception as e:  # an extension can fail in every possible way
                        print(f"fixes, {kind}: {type(e).__name__} {e}", flush=True)
                for p in self.extensions.values():
                    for f in p.adjustments:
                        try:
                            f(out)
                        except Exception as e:
                            print(f"fixes, {p.name}: {type(e).__name__} {e}", flush=True)
                self.seen = (time.time(), out, known)
            return self.seen[1], self.seen[2]

    def forget(self):
        self.seen = (0, *self.seen[1:])

    def attempt(self, name):
        try:
            said = self.tests[name]()
            self.rates.pop(name, None)
            self.relaunched.pop(name, None)
            self.states[name] = {"state": "ok", "version": version(said)}
            return None
        except urllib.error.HTTPError as e:
            reason = T("Refuses the key from the settings") if e.code in (401, 403) else T("Answers with an error")
        except PermissionError:
            reason = T("Refuses the password from the settings")
        except (OSError, ValueError):
            reason = T("Not responding")
        n = self.rates[name] = self.rates.get(name, 0) + 1
        waiting = time.time() - self.relaunched.get(name, 0) < RESTART
        self.states[name] = {"state": "waiting" if waiting or n < 2 else "outage", "reason": T("Restarted, waiting") if waiting else T("Waiting for an answer") if n < 2 else reason}
        if n < 2:  # a single miss means nothing
            return None
        return {"key": f"app:{name}", "kind": "outage", "title": name, "reason": self.states[name]["reason"], "open": name, "choices": [] if waiting or name not in self.restarts else [
            ("restart", T("Restart"), self.question(name, False), T("Restarting"), lambda: self.restart(name))]}

    # --- apps
    def question(self, name, always=True):
        c = self.cutoff(name)
        return T("{0} Restart {1} anyway?", c, name) if c else T("Restart {0}? The app stops for a moment.", name) if always else None

    def restart(self, name):
        c = subprocess.run(self.restarts[name], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=300)
        if c.returncode:
            print(f"restart of {name}: code {c.returncode} {(c.stdout + c.stderr)[-500:]}", flush=True)
            raise Refusal(T("{0} could not be restarted", name))
        self.relaunched[name] = time.time()
        return T("{0} has been restarted", name)

    def apps(self):
        self.survey()
        return {"listing": [{"name": n, **self.states.get(n, {"state": "waiting", "reason": T("Waiting for an answer")}), "busy": self.jobs.busy.get(f"app:{n}"),
                           "question": self.question(n) if n in self.restarts else None} for n in self.tests], "results": self.jobs.recents()}

    def ask_restart(self, name, after):
        if name not in self.restarts or name not in self.tests:
            raise Refusal(T("This app cannot be restarted from here."))

        def finished():
            self.forget()
            after()
        self.jobs.launch(f"app:{name}", T("Restarting"), lambda: self.restart(name), finished)

    def trackers(self):
        """Trackers Prowlarr has set aside: Sonarr and Radarr no longer see what comes out there."""
        states, out = self.prowlarr("GET", "/indexerstatus"), []
        names = {i["id"]: i["name"] for i in self.prowlarr("GET", "/indexer") if i["enable"]} if states else {}
        for x in states:
            i, name = x["indexerId"], names.get(x["indexerId"])
            if not name or not x.get("disabledTill") or not x.get("initialFailure") or time.time() - since(x["initialFailure"]).timestamp() < OUTAGE:
                continue
            d = since(x["initialFailure"])
            out.append({"key": f"tracker:{i}", "kind": "outage", "title": name, "reason": T("Tracker down since {0}", day(d)) + (f" : {self.causes[i]}" if i in self.causes else ""), "open": "Prowlarr",
                        "choices": [("retry", T("Try again"), None, T("Testing"), lambda i=i, n=name: self.retry(i, n))]})
        return out

    def retry(self, i, name):
        """Prowlarr's "Test" button, which puts the tracker back in service if it answers. Sonarr and Radarr keep their own exclusions: same test there."""
        try:
            self.prowlarr("POST", "/indexer/test", self.prowlarr("GET", f"/indexer/{i}"), 60)
        except urllib.error.HTTPError as e:
            self.causes[i] = cause(e)
            raise Refusal(T("{0} still does not work: {1}", name, self.causes[i]))
        self.causes.pop(i, None)
        for n, a in self.arrs.items():
            try:
                for x in a("GET", "/indexer"):
                    if x["name"] == f"{name} (Prowlarr)" and x["enableRss"]:
                        a("POST", "/indexer/test", x, 60)
            except (OSError, ValueError) as e:
                print(f"fixes, {name} in {n}: {type(e).__name__} {e}", flush=True)
        return T("{0} is back", name)

    def stuck(self, service):
        """Downloads Sonarr or Radarr cannot file. A season counts as a single one."""
        g, out = {}, []
        for x in self.arrs[service]("GET", "/queue", page=1, pageSize=500, timeout=30)["records"]:
            if x.get("trackedDownloadState") in STUCK or x.get("trackedDownloadStatus") in ("warning", "error"):
                g.setdefault(x.get("downloadId") or x["id"], []).append(x)
        for ident, l in g.items():
            x, worse = l[0], None
            msg = " ".join(dict.fromkeys(m for y in l for m in [y.get("errorMessage")] + [m for s in y.get("statusMessages") or [] for m in s.get("messages") or [s.get("title")]] if m))
            title, ids = tidy(x.get("title") or T("Download")), [y["id"] for y in l]
            leave = ("leave", T("Stop reporting"), None, T("One moment"), lambda s=service, i=ids, t=title: self.leave(s, i, t))
            if x.get("size") and not x.get("sizeleft") and x.get("outputPath"):
                worse = re.search(r"upgrade for existing", msg, re.I)
                reason = T("No better than the version already here") if worse else T("No video file found") if "no files found" in msg.lower() else msg[:140] or T("Import blocked")
                do_import = ("do_import", T("Import anyway") if worse else T("Import"), T("Import “{0}”?", title) + (T(" It will replace the current version.") if worse else ""), T("Importing"),
                            lambda x=x, s=service, t=title: self.do_import(s, x, t))
                choices = [leave, do_import] if worse else [do_import, leave]
            else:
                reason = T("The download is stuck") if "stalled" in msg.lower() else msg[:140] or T("Download failed")
                choices = [("other", T("Another version"), T("Drop this download of “{0}” and look for another one?", title), T("New search"), lambda s=service, i=ids, t=title: self.other(s, i, t)), leave]
            out.append({"key": f"file:{service}:{ident}", "kind": "file", "title": title, "reason": reason, "choices": choices, "open": service, "ident": str(ident), "worse": bool(worse)})
        return out

    # --- actions
    def remove(self, service, ids, title, abandon):
        for i, n in enumerate(ids):  # the first one removes the download, the other episodes only have to leave the queue
            try:
                self.arrs[service]("DELETE", f"/queue/{n}", removeFromClient=abandon, blocklist=abandon, skipRedownload=not abandon, timeout=60)
            except urllib.error.HTTPError as e:
                if not i and e.code != 404:
                    raise Refusal(T("“{0}” could not be removed", title))

    def other(self, service, ids, title):
        self.remove(service, ids, title, True)
        return T("“{0}”: looking for another version", title)

    def leave(self, service, ids, title):
        """The download leaves the queue, but its files and its sharing stay."""
        self.remove(service, ids, title, False)
        return T("“{0}” is no longer reported", title)

    def do_import(self, service, x, title):
        a, ident = self.arrs[service], x.get("downloadId")
        l = []
        for f in a("GET", "/manualimport", folder=x["outputPath"], filterExistingFiles=True, timeout=120, **({"downloadId": ident} if ident else {})) or []:
            common = {k: f[k] for k in ("path", "quality", "languages", "releaseGroup", "indexerFlags", "releaseType") if f.get(k) is not None}
            if service == "Radarr" and f.get("movie"):
                l.append({**common, "movieId": f["movie"]["id"], "downloadId": ident})
            elif service == "Sonarr" and f.get("series") and f.get("episodes"):
                l.append({**common, "seriesId": f["series"]["id"], "episodeIds": [e["id"] for e in f["episodes"]], "downloadId": ident})
        if not l:
            raise Refusal(T("“{0}” is not recognised, import it from {1}", title, service))
        before = {h["id"] for h in self.imports(a, ident)}
        # "copy": a link to the same file if the setting is on, and sharing goes on
        c = a("POST", "/command", {"name": "ManualImport", "importMode": "copy", "files": l}, 60)
        ends = time.time() + 180
        while c.get("status") not in ("completed", "failed", "aborted", "cancelled") and time.time() < ends:
            time.sleep(1)
            c = a("GET", f"/command/{c['id']}")
        if ident and not {h["id"] for h in self.imports(a, ident)} - before:
            raise Refusal(T("“{0}” was not imported, the reason is in {1}", title, service))
        return T("“{0}” has been imported", title)

    @staticmethod
    def imports(a, ident):
        return [h for h in a("GET", "/history", page=1, pageSize=500, downloadId=ident)["records"] if h["eventType"] == "downloadFolderImported"] if ident else []

    # --- page
    def listing(self):
        l, _ = self.survey()
        return {"listing": [{**{k: x[k] for k in ("key", "kind", "title", "reason")}, "open": x.get("open"), "busy": self.jobs.busy.get(x["key"]) or x.get("busy"),
                           "choices": [{"what": c[0], "text": c[1], "question": c[2]} for c in x["choices"]]} for x in l], "results": self.jobs.recents()}

    def problems(self):
        """What deserves a notification: not the plain information of extensions."""
        l, known = self.survey()
        return [x for x in l if x["kind"] != "info"], known

    def act(self, key, what, after=lambda: None):
        c = next((c for x in self.seen[1] if x["key"] == key for c in x["choices"] if c[0] == what), None)
        if not c:
            raise Refusal(T("This is already sorted, or the list has changed."))

        def finished():
            self.forget()
            after()
        self.jobs.launch(key, c[3], c[4], finished)
