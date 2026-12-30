"""Tells people when a request has arrived.

Every Jellyfin video is remembered once and for all (table `arrival`): a file replaced by a better version stays silent.
On the first pass, everything already there is remembered without a word.
"""
import threading
import time

from .language import T

PAUSE = 60
QUIET = 180  # wait until nothing more arrives, to announce a whole season at once
AT_MOST = 900
ABANDON = 86400  # a notification that could not be sent for a day no longer interests anyone
START = "start"  # remembered once the first pass is done
GONE_FOR = 3600  # missing for that long = really deleted: requested again, it will notify again


def episodes(nums):
    nums = sorted(set(nums))
    if len(nums) == 1:
        return T("episode {0} is here", nums[0])
    if len(nums) == 2:
        return T("episodes {0} and {1} are here", nums[0], nums[1])
    if nums == list(range(nums[0], nums[-1] + 1)):
        return T("episodes {0} to {1} are here", nums[0], nums[-1])
    return T("{0} episodes are here", len(nums))


class Arrivals:
    def __init__(self, db, send, videos, requests, title, books=None):
        """videos(): keys "movie/12" or "tv/12/season/episode"; requests(): accepted [{kind, tmdb, seasons, number, name}]; books(): [{id, title, who, name, ready, link, at}]"""
        self.db, self.send, self.videos, self.requests, self.title, self.books = db, send, videos, requests, title, books
        self.missing = {}

    def record(self, l):
        self.db.write_all("INSERT OR REPLACE INTO arrival VALUES(?,?,?,?,?)", l)

    def survey_videos(self, t):
        current = set(self.videos())
        if not current:
            return
        known = {x["key"] for x in self.db.all("SELECT key FROM arrival WHERE key NOT LIKE 'book/%'")}
        if START not in known:
            return self.record([(c, t, t, None, None) for c in current] + [(START, t, t, None, None)])
        fresh = current - known
        if fresh:
            who = {}
            for d in self.requests():
                for c in fresh:
                    p = c.split("/")
                    if p[0] == d["kind"] and int(p[1]) == d["tmdb"] and (p[0] == "movie" or int(p[2]) in d["seasons"]):
                        who.setdefault(c, (d["number"], d["name"]))
            self.record([(c, t, None if c in who else t, *who.get(c, (None, None))) for c in fresh])
        gone = {c for c in known if c not in current and c != START}
        self.missing = {c: self.missing.get(c, t) for c in gone}
        old = [c for c, at in self.missing.items() if t - at > GONE_FOR]
        if len(gone) <= max(50, len(known) // 10):  # beyond that, the library is only unreadable for a moment
            for c in old:
                self.db.write("DELETE FROM arrival WHERE key=?", c)

    def survey_books(self, t):
        """A book requested here notifies once, when it is ready."""
        l = self.books()  # first: the source may record what was already there
        known = {x["key"] for x in self.db.all("SELECT key FROM arrival WHERE key LIKE 'book/%'")}
        self.record([(f"book/{x['id']}", t, None, x["who"], x["name"]) for x in l if x["ready"] and f"book/{x['id']}" not in known])

    def announce(self, t):
        g = {}
        for x in self.db.all("SELECT * FROM arrival WHERE said IS NULL ORDER BY seen"):
            p = x["key"].split("/")
            g.setdefault(((x["who"], x["name"]), "/".join(p[:3]) if p[0] == "tv" else x["key"]), []).append(x)
        ready = {}
        for (who, group), l in g.items():
            if group.startswith("book/") or t - l[-1]["seen"] >= QUIET or t - l[0]["seen"] >= AT_MOST:
                ready.setdefault(who, []).append((group, l))
        for who, groups in ready.items():
            words = [self.tell(group, l) for group, l in groups]
            if len(words) > 3:
                ok = self.send(T("{0} requests have arrived", len(words)), ", ".join(dict.fromkeys(m[0] for m in words)) + ".", "arrivals", link="#requests", owner=who)
                good = [ok] * len(words)
            else:
                good = [self.send(title, text, l[0]["key"], link=link, owner=who) for (title, text, link), (_, l) in zip(words, groups)]
            for ok, (_, l) in zip(good, groups):
                if ok or t - l[0]["seen"] > ABANDON:
                    self.record([(x["key"], x["seen"], t, *who) for x in l])

    def tell(self, group, l):
        p = group.split("/")
        if p[0] == "book":
            x = next((x for x in self.books() if str(x["id"]) == p[1]), None)
            return (x["title"], T("The book is here."), x["link"]) if x else (T("Book"), T("A book you requested is here."), "#requests")
        title = self.title(p[0], int(p[1]))
        if p[0] == "movie":
            return title, T("The film is here."), f"#details/movie/{p[1]}"
        return title, T("Season {0}: {1}.", p[2], episodes([int(x['key'].split('/')[3]) for x in l])), f"#details/tv/{p[1]}/{p[2]}"

    def step(self, t):
        for f in (self.survey_videos, *([self.survey_books] if self.books else []), self.announce):  # a stopped Jellyfin does not prevent announcing a book
            try:
                f(t)
            except Exception as e:
                print(f"arrivals, {f.__name__}: {type(e).__name__} {e}", flush=True)

    def start(self):
        def f():
            time.sleep(20)  # time for everything to be up
            while True:
                self.step(time.time())
                time.sleep(PAUSE)
        threading.Thread(target=f, daemon=True).start()
