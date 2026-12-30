"""Books: the Calibre library, requests downloaded by Shelfmark, delivery to a Kindle by mail.

Calibre files by itself what Shelfmark downloads (its "automatic adding"). Here the arrival of the book is only spotted.
`who`: the person's Jellyfin identifier.
"""
import json
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from .language import T
from . import catalog, language, text
from .calibre import Calibre
from .services import Refusal

ACTIVE = ("search", "downloading", "import")
STATES = {"waiting": ("waiting", "To approve"), "search": ("neutral", "Searching"), "downloading": ("neutral", "Downloading"), "import": ("neutral", "Filing"),
         "not_found": ("trouble", "Not found"), "error": ("trouble", "Failed"), "refusal": ("neutral", "Declined"), "ready": ("ok", "Here")}
LANGUAGES = {"fr": "French", "en": "English"}
MONTHS, WEEK = 30 * 86400, 7 * 86400
KINDLE = re.compile(r"[\w.+-]{1,64}@(free\.)?kindle\.com", re.A | re.I)
WEIGHT = 40 << 20  # Amazon and most mail servers refuse anything beyond


def log(m):
    print(f"books: {m}", flush=True)


def iso(x):
    """Dates in seconds, or text from Calibre, in a form every browser can read."""
    if not x:
        return None
    return datetime.fromtimestamp(x, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(x, (int, float)) else str(x)[:19].replace(" ", "T") + "Z"


def item_language(x):
    """Language of a catalog entry, from its summary."""
    return "en" if text.english(x["summary"]) == 1 else "fr"


def looks_like(l, x):
    a, b = set(text.words(l["title"])), set(text.words(x["title"].split(", tome ")[0]))
    return text.surname(l["author"]) == text.surname(x["author"]) and (a <= b or b <= a) or len(a & b) >= max(1, .7 * len(b))


def next_night():
    n = datetime.now()
    c = n.replace(hour=3, minute=secrets.randbelow(50), second=0)
    return (c if c > n + timedelta(hours=1) else c + timedelta(days=1)).timestamp()


class Books:
    def __init__(self, db, folder, shelfmark=None, smtp=None, automatic=lambda who: False):
        """mail: {server, port, name, password, from}, or None; automatic(who): are their requests accepted without waiting?"""
        self.db, self.shelfmark, self.smtp, self.automatic = db, shelfmark, smtp, automatic
        self.calibre = Calibre(folder, self.cache)
        self.wake, self.busy, self.searchers, self.background = threading.Event(), set(), ThreadPoolExecutor(2, "book"), ThreadPoolExecutor(1, "cycle")

    def cache(self, kind, key, duration, f, empty=None, past=True):
        """Keeps the result of f. empty: duration when the result is empty. past: on failure, return the old result."""
        r, t = self.db.one("SELECT * FROM cache WHERE kind=? AND key=?", kind, key), time.time()
        if r and t - r["at"] < (duration if empty is None or json.loads(r["content"]) else empty):
            return json.loads(r["content"])
        try:
            v = f()
        except Refusal:
            if r and past:
                return json.loads(r["content"])
            raise
        self.db.write("INSERT OR REPLACE INTO cache VALUES(?,?,?,?)", kind, key, json.dumps(v, ensure_ascii=False), t)
        return v

    # --- catalog
    def arrange(self, items):
        self.db.write_all("INSERT OR REPLACE INTO catalog(id,title,author,series,volume,summary,kind,image) VALUES(?,?,?,?,?,?,?,?)",
                            [[x[k] for k in ("id", "title", "author", "series", "volume", "summary", "kind", "image")] for x in items])

    def item(self, i):
        return self.db.one("SELECT * FROM catalog WHERE id=?", i)

    def look_up(self, q, attribute=None):
        q = re.sub(r"\s+", " ", q).strip()[:100]

        def f():
            l = catalog.catalog(q, attribute, language.country())
            self.arrange(l)
            return [x["id"] for x in l]
        return [x for x in map(self.item, self.cache("search", (attribute or "") + ":" + text.norm(q), WEEK, f)) if x]

    def owned(self, x, language=None):
        language, k, all = language or item_language(x), text.keys(x["title"], x["author"]), self.calibre.books()
        l = next((l for l in all if l["language"] == language and text.key(l["title"], l["author"]) in k), None)
        if not l and x.get("id"):  # filed under another title, but arrived through a request for this entry
            own = {r["book"] for r in self.db.all("SELECT book FROM book_request WHERE item=? AND state='ready'", str(x["id"]))}
            l = next((l for l in all if l["id"] in own and l["language"] == language), None)
        return l

    def version(self, x, language):
        """The entry as it must be searched for in this language."""
        if language == item_language(x):
            return x
        t = self.cache("title", f"{language}|{text.key(x['title'], x['author'])}", 1e10, lambda: catalog.translate_title(x["title"], x["author"], language), empty=WEEK, past=False)
        return dict(x, title=t or x["title"], series=None, volume=None) if t or language == "en" else x

    def search(self, q):
        """Those of the library, then the catalog: titles starting with the search first, unless an author is being searched for."""
        n = text.norm(q)
        if len(n) < 2:
            return {"books": [], "items": []}
        own = [l for l in self.calibre.books() if all(m in text.norm(f"{l['title']} {l['author']} {l['series'] or ''}") for m in n.split())]
        others = [x for x in self.look_up(q) if not self.owned(x)] if self.shelfmark else []
        if sum(set(n.split()) <= set(text.norm(x["author"]).split()) for x in others) * 2 < len(others):
            others.sort(key=lambda x: not f"{text.norm(x['title'])} ".startswith(n + " "))
        return {"books": [self.short(l) for l in own[:40]], "items": [self.short(x) for x in others]}

    # --- series: the order comes from the catalog, otherwise from Wikidata
    def cycle(self, x):
        """{"name", "n", "volumes": [{"n", "id", "t"}]} if already known. Otherwise {} right away, and the computation goes to the background: it takes about ten seconds."""
        language = x.get("language") or item_language(x)
        k = f"{language}|{text.key(x['title'], x['author'])}"
        r = self.db.one("SELECT * FROM cache WHERE kind='cycle' AND key=?", k)
        c = json.loads(r["content"]) if r else {}
        if (not r or time.time() - r["at"] > (MONTHS if c else WEEK)) and k not in self.busy:
            self.busy.add(k)

            def f():
                try:
                    self.cache("cycle", k, MONTHS, lambda: self.compute_cycle(x, language), empty=WEEK)
                except Exception as e:
                    log(f"series of {x['title']}: {type(e).__name__} {e}")
                finally:
                    self.busy.discard(k)
            self.background.submit(f)
        return c

    def compute_cycle(self, x, language):
        d = self.db.one("SELECT item FROM book_request WHERE book=? AND state='ready'", x["id"]) if x.get("path") else None
        d = d and self.item(d["item"])
        titles, who = [x["title"]] + ([d["title"]] if d else []), text.surname(x["author"])
        own = {y["id"]: y for y in self.look_up(f"{x.get('series') or titles[-1]} {who}") + self.look_up(x["author"].split(", ")[0], "authorTerm")
                 if text.surname(y["author"]) == who and (y["kind"] != "Comics" or x.get("kind") == "Comics") and not catalog.COMPANION.search(y["title"])}.values()

        def storage(y):
            return (y["series"], y["volume"]) if y.get("series") and y.get("volume") else text.number(y["title"])

        def details(name):
            n = text.norm(name)
            return next((y for y in own if text.norm(y["title"]) == n), None) or next((y for y in own if n in text.pieces(y["title"])), None)
        name, n = storage(x)
        if not n:
            name, n = next((storage(y) for y in map(details, titles) if y and storage(y)[1]), (None, None))
        volumes = {}
        for y in own if n else ():
            a, b = storage(y)
            if b and text.norm(a) == text.norm(name) and item_language(y) == "fr":
                volumes.setdefault(b, {"n": b, "id": y["id"], "t": y["title"] if language == "fr" else None})
        if not n or n + 1 not in volumes:
            w = catalog.cycle(titles, x["author"])
            if w and len(w["volumes"]) > len(volumes):
                name, n, volumes = w["names"].get(language) or w["names"].get("fr") or w["names"].get("en"), w["n"], {}
                for b, names in sorted(w["volumes"].items()):
                    y = next((y for v in ("fr", "en") if v in names and (y := details(names[v]))), None)
                    if not y and b == n + 1:
                        for v, country in (("fr", "fr"), ("en", "gb")):
                            if not y and v in names and (v == "fr" or language == "en") and (y := catalog.find(names[v], x["author"], country)):
                                self.arrange([y])
                    if y:
                        volumes[b] = {"n": b, "id": y["id"], "t": names.get(language)}
        return {"name": name, "n": n, "volumes": [volumes[b] for b in sorted(volumes) if b != n]} if name and n and set(volumes) - {n} else {}

    def next(self, l):
        """The volume that follows a book of the library, or None."""
        c = self.cycle(l)
        t = next((t for t in c.get("volumes", ()) if t["n"] == c["n"] + 1), None)
        y = t and self.item(t["id"])
        if not y:
            return None
        owned = self.owned(y, l["language"]) or t["t"] and self.owned(dict(y, title=t["t"]), l["language"]) or None
        d = self.db.one("SELECT * FROM book_request WHERE item=? AND language=? ORDER BY id DESC", y["id"], l["language"])
        return {"n": t["n"], "name": c["name"], "t": t["t"] or y["title"], "en": l["language"] == "en", "item": self.short(owned or y), "request": d and self.request(d)}

    def family(self, x):
        """Other volumes of the same series, otherwise other books by the author."""
        c = self.cycle(x)
        if c:
            return T("In the same series"), [y for y in (self.item(t["id"]) for t in c["volumes"]) if y][:14]
        who = text.surname(x["author"])
        return T("By the same author"), [y for y in self.look_up(x["author"], "authorTerm") if text.surname(y["author"]) == who and text.key(y["title"], y["author"]) != text.key(x["title"], x["author"])][:12]

    def reviews(self, x):
        """Readers' reviews, kept for a month (a week when there are none)."""
        return self.cache("reviews", text.key(x["title"], x["author"]), MONTHS, lambda: catalog.reviews(x["title"], x["author"], x.get("language") or item_language(x)), empty=WEEK)

    # --- for the page
    def short(self, x):
        owned = bool(x.get("path"))
        img = (f"cover/{x['id']}?v={x['version']}" if x["version"] else None) if owned else (x["image"] or "").replace("600x900bb", "300x450bb") or None
        return {"id": x["id"], "t": x["title"], "a": x["author"], "img": img, "own": owned, "en": (x["language"] if owned else item_language(x)) == "en", "link": f"#book/{'b' if owned else 'i'}/{x['id']}"}

    def request(self, d):
        x, (kind, word) = self.item(d["item"]), STATES[d["state"]]
        word = T(word)
        if d["state"] == "downloading" and d["pct"]:
            word = T("Downloading, {0}%", d['pct'])
        return {"id": d["id"], "title": x["title"] if x else T("Title unavailable"), "poster": (x["image"] or "").replace("600x900bb", "120x180bb") if x else "", "number": d["who"], "who": d["name"],
                "at": iso(d["created"]), "kind": kind, "state": word, "raw": d["state"], "en": d["language"] == "en", "msg": d["message"],
                "link": f"#book/b/{d['book']}" if d["state"] == "ready" and d["book"] else f"#book/i/{d['item']}"}

    @staticmethod
    def discrete(d, who):
        """A request as seen by a member: one to approve is only pending for them; someone else's does not say who it comes from."""
        d = dict(d, kind="neutral", state=T("Awaiting approval")) if d["kind"] == "waiting" else d
        return d if d["number"] == who else dict(d, number="", who="", msg="")

    def summary(self, me):
        q, a = ("1", ()) if me["admin"] else ("who=?", (me["jf"],))
        l = self.db.all(f"SELECT * FROM book_request WHERE {q} AND state='waiting' ORDER BY id DESC", *a) + self.db.all(f"SELECT * FROM book_request WHERE {q} AND state!='waiting' ORDER BY id DESC LIMIT 30", *a)
        l = [self.request(d) for d in l]
        return {"books": [dict(self.short(b), at=iso(b["addition"])) for b in self.calibre.books()[:12]], "requests": l if me["admin"] else [self.discrete(d, me["jf"]) for d in l]}

    def find(self, q):
        """A book on the shelves (b=23) or a catalog entry (i=a123), which may be owned."""
        b, i = str(q.get("b") or ""), str(q.get("i") or "")
        x = self.calibre.book(int(b)) if re.fullmatch(r"\d{1,9}", b) else self.item(i) if re.fullmatch(r"a\d{1,20}", i) else None
        if not x:
            raise Refusal(T("This book cannot be found."))
        return x if x.get("path") else self.owned(x) or x

    def folder(self, x, me):
        """Everything about a book: who requested it, who received it, the next one, its neighbors. A member only sees what concerns them."""
        owned, admin = bool(x.get("path")), me["admin"]
        d = [self.request(d) for d in self.db.all(f"SELECT * FROM book_request WHERE {'book' if owned else 'item'}=? ORDER BY id DESC", x["id"])]
        names = {s["jf"]: s["name"] for s in self.db.all("SELECT jf, name FROM session")}
        received = [{"who": names.get(e["who"], T("A member")), "at": iso(e["at"]), "me": e["who"] == me["jf"]} for e in self.db.all("SELECT * FROM sending WHERE book=? ORDER BY at DESC", x["id"])] if owned else []
        s = self.next(x) if owned else None
        if s and s["request"] and not admin:
            s["request"] = self.discrete(s["request"], me["jf"])
        try:
            title, l = self.family(x) if self.shelfmark else ("", [])
        except Refusal:  # the online catalog does not answer: the rest of the page is shown anyway
            title, l = "", []
        busy = next((y for y in d if y["raw"] not in ("ready", "refusal")), None)
        return {**self.short(x), "g": x.get("kind"), "d": x["summary"], "s": x["series"], "n": x["volume"], "f": sorted(x["formats"]) if owned else [], "at": iso(x.get("addition")),
                "requests": d if admin else [self.discrete(y, me["jf"]) for y in d if y["number"] == me["jf"]], "request": busy and (busy if admin else self.discrete(busy, me["jf"])),
                "received": received if admin else [r for r in received if r["me"]], "me": any(r["me"] for r in received), "next": s, "ereader": self.ereader(me),
                "neighbors": {"title": title, "items": [self.short(self.owned(y) or y) for y in l]}}

    # --- requests
    def update(self, d, **k):
        k["change"] = time.time()
        self.db.write(f"UPDATE book_request SET {','.join(x + '=?' for x in k)} WHERE id=?", *k.values(), d["id"])
        d.update(k)

    def ask(self, me, x, language, auto):
        if not self.shelfmark:
            raise Refusal(T("Book requests are not turned on here."))
        if language not in LANGUAGES:
            raise Refusal(T("Choose a language."))
        if x.get("path"):  # already there in one language, requested in the other
            if x["language"] == language:
                raise Refusal(T("This book is already in the library."))
            y = catalog.find(x["title"], x["author"], "gb" if x["language"] == "en" else "fr")
            if not y:
                raise Refusal(T("The catalogue does not have this book in the other language."))
            self.arrange([y])
            x = y
        if self.owned(x, language):
            raise Refusal(T("This book is already in the library."))
        d = self.db.one("SELECT * FROM book_request WHERE who=? AND item=? AND language=? AND state NOT IN ('ready','refusal') ORDER BY id DESC", me["jf"], x["id"], language)
        direct, t = bool(me["admin"] or self.automatic(me["jf"])), time.time()
        if d:
            self.update(d, auto=int(auto))
            if d["state"] in ("not_found", "error"):
                self.update(d, state="search", message="", nights=0)
        else:
            if self.db.one("SELECT count(*) n FROM book_request WHERE who=? AND state NOT IN ('ready','refusal')", me["jf"])["n"] >= 30:
                raise Refusal(T("You already have many requests in progress, wait for them to arrive."))
            self.db.write("INSERT INTO book_request(who,name,item,language,state,auto,base,created,change) VALUES(?,?,?,?,?,?,?,?,?)", me["jf"], me["name"], x["id"], language, "search" if direct else "waiting",
                           int(auto), max([l["id"] for l in self.calibre.books()], default=0), t, t)
            log(f"{x['title']} / {x['author']} requested in {LANGUAGES[language]} by {me['name']}")
        self.wake.set()
        return not direct

    def answer(self, me, i, what):
        d = self.db.one("SELECT * FROM book_request WHERE id=?", i)
        if not d or not me["admin"] and d["who"] != me["jf"]:
            raise Refusal(T("This request no longer exists."))
        if what in ("accept", "refuse"):
            if not me["admin"]:
                raise Refusal(T("Administrators only."))
            if d["state"] != "waiting":
                raise Refusal(T("This request has already been answered."))
            self.update(d, state="search" if what == "accept" else "refusal")
        elif what in ("retry", "french") and d["state"] in ("not_found", "error"):
            self.update(d, state="search", message="", nights=0, book=None, **({"language": "fr", "already": "[]"} if what == "french" else {}))
        else:
            raise Refusal(T("This is already sorted, or the list has changed."))
        self.wake.set()

    def download(self, x, language, already, other):
        """Finds the best file and starts its download. Returns its identifier, or None if nothing suits."""
        t, a = x["title"], x["author"]
        who, sig, tests, error, seen = text.surname(a), " ".join(text.words(t)), [], None, False
        for q in (f"{t} {who}", t if len(sig) > 6 else "") if language == "en" else (f"{t} {who}", f"{sig} {who}", t):
            if q and text.norm(q) not in [text.norm(y) for y in tests]:
                tests.append(q)
        for q in tests:
            try:
                l = self.shelfmark("GET", "/releases", provider="manual", book_id="pantouflarr", title=t, author=a, manual_query=q, content_type="ebook", languages=language, timeout=240)["releases"]
            except (OSError, ValueError, KeyError) as e:
                error = e
                continue
            seen, r = True, text.choose(l or [], t, a, x.get("series"), x.get("volume"), already, language, other)
            if r:
                self.shelfmark("POST", "/releases/download", dict(r, content_type="ebook", title=t, author=a, preview=x.get("image")), 60)
                log(f"{t} <- {r.get('indexer') or r.get('source')} “{r.get('title')}”")
                return r["source_id"]
        if not seen:
            raise error
        return None

    def search_step(self, d):
        try:
            x, language = self.item(d["item"]), d["language"]
            twin = self.db.one("SELECT * FROM book_request WHERE item=? AND language=? AND id!=? AND state IN ('downloading','import')", d["item"], language, d["id"])
            if twin:
                return self.update(d, state=twin["state"], task=twin["task"], base=twin["base"])
            y = self.version(x, language)
            if l := self.owned(x, language) or self.owned(y, language):
                return self.update(d, state="import", book=l["id"])
            already = json.loads(d["already"])
            task = self.download(y, language, already, x["title"] if item_language(x) == "fr" else None)
            if not task:
                return self.update(d, state="not_found", next=next_night(), nights=d["nights"] + 1, message="")
            self.update(d, state="downloading", pct=0, task=task, already=json.dumps(already + [task]))
        except Refusal as e:
            self.update(d, state="not_found", next=time.time() + 1800, message=str(e))
        except (OSError, ValueError, KeyError) as e:
            log(f"search: {type(e).__name__} {e}")
            self.update(d, state="not_found", next=time.time() + 1800, message=T("The download service is not responding."))
        except Exception:
            traceback.print_exc()
            self.update(d, state="not_found", next=time.time() + 3600, message=T("Unexpected problem"))
        finally:
            self.busy.discard(d["id"])
            self.wake.set()

    def download_step(self, d, status):
        bucket, t = next(((k, v[d["task"]]) for k, v in status.items() if isinstance(v, dict) and d["task"] in v), (None, None))
        if bucket == "complete":
            self.update(d, state="import", pct=100)
        elif bucket in ("error", "cancelled") or bucket is None and time.time() - d["change"] > 180:
            log(f"download failed (request {d['id']}, {bucket})")
            if len(json.loads(d["already"])) >= 4:
                self.update(d, state="not_found", next=next_night(), nights=d["nights"] + 1, message=T("The files found do not work"))
            else:
                self.update(d, state="search", pct=0)
        elif t:
            p = max(d["pct"], min(99, int(t.get("progress") or 0) if isinstance(t, dict) else 0))
            if p != d["pct"]:
                self.update(d, pct=p)

    def import_step(self, d):
        x, l, language = self.item(d["item"]), d["book"] and self.calibre.book(d["book"]), d["language"]
        if not l:
            try:
                y = self.version(x, language)
            except Refusal:
                y = x
            fresh = [l for l in self.calibre.books() if l["id"] > d["base"]]
            l = next((l for l in fresh if looks_like(l, y)), None)
            used = {r["book"] for r in self.db.all("SELECT book FROM book_request WHERE book IS NOT NULL")}
            free = [l for l in fresh if l["id"] not in used]
            if not l and len(free) == 1 and time.time() - d["change"] > 90:  # very different title in the file
                l = free[0]
            if not l:
                if time.time() - d["change"] > 900:
                    self.update(d, state="error", message=T("Downloaded, but Calibre did not file it"))
                return
        surprise = "" if l["language"] == language else T("The file received is in {0}", T(LANGUAGES[l['language']]))
        self.update(d, state="ready", book=l["id"], message=surprise)
        log(f"arrived: {l['title']} (book {l['id']}, request {d['id']}) {surprise}")
        if d["auto"] and not surprise:
            try:
                self.send(d["who"], l)
            except Refusal as e:
                self.update(d, message=T("Not sent: {0}", e))

    def advance(self):
        """Moves every request one step forward. Returns true if some are still on their way."""
        self.db.write("UPDATE book_request SET state='search' WHERE state='not_found' AND next<? AND nights<=30", time.time())
        l = self.db.all("SELECT * FROM book_request WHERE state IN ('search','downloading','import') ORDER BY id")
        status = self.shelfmark("GET", "/status", timeout=60) if any(d["state"] == "downloading" for d in l) else {}
        for d in l:
            if d["state"] == "search" and d["id"] not in self.busy:
                self.busy.add(d["id"])
                self.searchers.submit(self.search_step, d)
            elif d["state"] == "downloading":
                self.download_step(d, status)
            elif d["state"] == "import":
                self.import_step(d)
        return bool(l)

    def start(self):
        def f():
            while True:
                active = False
                try:
                    active = self.advance()
                except Exception as e:
                    log(f"follow-up: {type(e).__name__} {e}")
                    time.sleep(20)
                self.wake.wait(3 if active else 30)
                self.wake.clear()
        threading.Thread(target=f, daemon=True).start()

    # --- Kindle
    def mail(self, who):
        r = self.db.one("SELECT mail FROM ereader WHERE who=?", who)
        return r and r["mail"]

    def set_mail(self, who, mail):
        """Only a Kindle address: the app must not be able to write to just anyone."""
        mail = str(mail or "").strip()
        if not mail:
            return self.db.write("DELETE FROM ereader WHERE who=?", who)
        if not KINDLE.fullmatch(mail):
            raise Refusal(T("Enter your Kindle address, it ends with @kindle.com."))
        self.db.write("INSERT OR REPLACE INTO ereader VALUES(?,?)", who, mail)

    def send(self, who, l):
        c, mail = self.smtp, self.mail(who)
        if not c or not mail:
            raise Refusal(T("First add your Kindle address in your profile.") if c else T("Sending by email is not set up here."))
        fmt = next((f for f in ("EPUB", "PDF") if self.calibre.file(l, f)), None)
        if not fmt:
            raise Refusal(T("This book is in {0}, a format Amazon refuses by email.", next(iter(l['formats']))))
        p = self.calibre.file(l, fmt)
        if os.path.getsize(p) > WEIGHT:
            raise Refusal(T("This book is too large to send by email."))
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = c["from"], mail, re.sub(r"\s+", " ", l["title"])
        m.set_content(T("Sent by Pantouflarr."))
        with open(p, "rb") as f:
            m.add_attachment(f.read(), maintype="application", subtype="epub+zip" if fmt == "EPUB" else "pdf", filename=self.file_name(l, fmt))
        try:
            with (smtplib.SMTP_SSL(c["server"], c["port"], timeout=60, context=ssl.create_default_context()) if c["port"] == 465 else smtplib.SMTP(c["server"], c["port"], timeout=60)) as s:
                if c["port"] != 465:
                    s.ehlo()
                    if s.has_extn("starttls"):
                        s.starttls(context=ssl.create_default_context())
                    elif c["name"]:
                        raise smtplib.SMTPException(T("connection not encrypted, password not sent"))
                if c["name"]:
                    s.login(c["name"], c["password"])
                s.send_message(m)
        except (OSError, smtplib.SMTPException) as e:
            log(f"sending: {type(e).__name__} {e}")
            raise Refusal(T("The mail server refused to send it."))
        self.db.write("INSERT OR REPLACE INTO sending VALUES(?,?,?)", who, l["id"], time.time())
        log(f"book {l['id']} sent")

    @staticmethod
    def file_name(l, fmt):
        return (text.norm(l["title"]).replace(" ", "-")[:60] or "book") + "." + fmt.lower()

    def open(self, me):
        """Does this person have access to the books?"""
        return True

    def ereader(self, me):
        return "kindle" if self.smtp and self.mail(me["jf"]) else None

    def forget(self, who):
        """Account deleted: its address and requests go with it."""
        for t in ("ereader", "sending", "book_request"):
            self.db.write(f"DELETE FROM {t} WHERE who=?", who)

    # --- for the notifications
    def arrivals(self):
        """[{id, title, who, name, ready, link, at}]"""
        l = [(d, self.request(d)) for d in self.db.all("SELECT * FROM book_request WHERE state NOT IN ('waiting','refusal') ORDER BY id DESC LIMIT 200")]
        return [{"id": d["id"], "title": x["title"], "who": d["who"], "name": d["name"], "ready": d["state"] == "ready", "link": x["link"], "at": d["created"]} for d, x in l]
