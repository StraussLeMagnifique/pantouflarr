"""The optional services, from the web address down to the fake services."""
import contextlib
import email
import io
import os
import tempfile
import threading
import time

from tests import test_app
from tests.fake import ident, iso
from tests.fake_extras import GO, FullWorld, add_book, complete
from tests.test_app import Case
from pantouflarr import catalog, storage, fixes, server, text
from pantouflarr import settings as r
from pantouflarr.services import WithKey


class More(Case):
    rules = {}

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        release = contextlib.redirect_stdout(io.StringIO())
        self.logged = release.__enter__()
        self.addCleanup(release.__exit__, None, None, None)
        self.folder, self.m = d.name, FullWorld(d.name)
        catalog._latest_ones.clear()
        self.a = server.Application(complete(self.m, d.name, **self.rules))
        self.addCleanup(self.a.db.c.close)
        self.s = server.Server(self.a)
        threading.Thread(target=self.s.serve_forever, args=(.02,), daemon=True).start()
        for x in (self.s, *self.m.servers):
            self.addCleanup(x.server_close)
            self.addCleanup(x.shutdown)
        self.announced = []
        self.a.notifications.send = self.a.arrivals.send = lambda title, text, topic, *a, **k: self.announced.append((title, text, k)) or True
        if self.a.tracking:
            self.a.tracking.send = self.a.notifications.send

    def wait(self, f, what="nothing"):
        ends = time.time() + 8
        while time.time() < ends:
            if v := f():
                return v
            time.sleep(.03)
        self.fail(f"still not: {what}\n{self.logged.getvalue()[-1500:]}")

    def block(self, name, who):
        self.a.forget(name)
        return self.req(f"/api/state?blocks={name}", who=who)[1].get(name)


class Releases(More):
    def test_releases(self):
        l = self.block("releases", self.sign_in("admin"))
        self.assertEqual([(x["title"], x["detail"]) for x in l], [("The Tides", "Season 3, episode 1"), ("Snow Tomorrow", "Digital release")])  # once per title, without what is already there
        self.assertEqual(l[0]["link"], "#details/tv/10")

    def test_members(self):
        """Léo sees every library, Camille does not: they do not learn what arrives there."""
        self.assertEqual(self.block("releases", self.sign_in("Camille")), [])
        self.assertEqual(len(self.block("releases", self.sign_in("Léo"))), 2)
        self.m.people[ident(3)]["Policy"]["MaxParentalRating"] = 10  # an age limit counts too
        self.assertEqual(self.block("releases", self.sign_in("Léo")), [])

    def test_one_of_two(self):
        self.m.sonarr.cut = True
        self.assertEqual(len(self.block("releases", self.sign_in("admin"))), 1)
        self.m.radarr.cut = True
        self.assertIsNone(self.block("releases", self.sign_in("admin")))


class Fixes(More):
    def stuck_item(self, **k):
        return {"id": 5, "downloadId": "ZZ", "title": "The.Long.Voyage.2024.MULTi.1080p.WEB", "trackedDownloadState": "importBlocked", "trackedDownloadStatus": "warning", "size": 10, "sizeleft": 0,
                "outputPath": "/t/x", "statusMessages": [{"title": "x", "messages": ["Not an upgrade for existing movie file"]}], **k}

    def read(self):
        self.a.fixes.forget()
        return self.block("fixes", self.admin)["listing"]

    def act(self, key, what):
        st, d = self.req("/api/fixes", {"key": key, "what": what}, who=self.admin)
        self.assertEqual(st, 200, d)
        return self.wait(lambda: self.a.jobs.results and not self.a.jobs.busy and self.a.jobs.results[-1], "l'action")

    def setUp(self):
        super().setUp()
        self.admin = self.sign_in("admin")

    def test_nothing(self):
        self.assertEqual(self.read(), [])
        self.assertEqual(self.req("/api/fixes", {"key": "app:Sonarr", "what": "other"}, who=self.admin)[0], 400)

    def test_service(self):
        self.m.radarr.cut = True
        self.assertEqual(self.read(), [])  # a single miss means nothing
        l = self.read()
        self.assertEqual([(x["title"], x["choices"]) for x in l], [("Radarr", [])])
        self.m.radarr.cut = False
        self.assertEqual(self.read(), [])

    def test_tracker(self):
        self.m.down = {1: 2, 2: .1}
        l = self.read()
        self.assertEqual([x["title"] for x in l], ["A tracker"])  # the other has only been cut for two hours
        self.m.back = False
        f = self.act(l[0]["key"], "retry")
        self.assertFalse(f["ok"])
        self.assertIn("access denied", f["text"])
        self.m.back = True
        self.assertEqual(self.act(l[0]["key"], "retry")["text"], "A tracker is back")
        self.assertTrue(any(p == "/api/v3/indexer/test" for _, p, *_ in self.m.sonarr.received))  # Sonarr finds it again too
        self.assertEqual(self.read(), [])

    def test_not_better(self):
        self.m.file["Radarr"] = [self.stuck_item()]
        x = self.read()[0]
        self.assertEqual((x["title"], x["reason"], [c["what"] for c in x["choices"]]), ("The Long Voyage", "No better than the version already here", ["leave", "do_import"]))
        self.act(x["key"], "leave")
        q = [q for m, p, q, *_ in self.m.radarr.received if m == "DELETE"][0]
        self.assertEqual((q["removeFromClient"], q["blocklist"]), ("false", "false"))  # the files and the sharing stay
        self.assertEqual(self.read(), [])

    def test_import(self):
        self.m.file["Radarr"] = [self.stuck_item(statusMessages=[{"messages": ["Movie title mismatch"]}])]
        x = self.read()[0]
        self.assertEqual(x["choices"][0]["what"], "do_import")
        self.assertIn("not recognised", self.act(x["key"], "do_import")["text"])
        self.m.imported["ZZ"] = [{"path": "/t/x/film.mkv", "quality": {}, "languages": [], "movie": {"id": 1001}}]
        x = self.read()[0]
        self.assertTrue(self.act(x["key"], "do_import")["ok"])
        self.assertEqual((self.m.commands[0]["importMode"], self.m.commands[0]["files"][0]["movieId"]), ("copy", 1001))

    def test_other_version(self):
        self.m.file["Sonarr"] = [self.stuck_item(id=n, title="The.Tides.S02.FRENCH", sizeleft=5, errorMessage="The download is stalled with no connections", statusMessages=[]) for n in (7, 8)]
        l = self.read()
        self.assertEqual([(x["title"], x["reason"]) for x in l], [("The Tides, season 2", "The download is stuck")])  # a season counts as one
        self.act(l[0]["key"], "other")
        d = [q for m, p, q, *_ in self.m.sonarr.received if m == "DELETE"]
        self.assertEqual([(q["removeFromClient"], q["blocklist"], q["skipRedownload"]) for q in d], [("true", "true", "false")] * 2)

    def test_alerts(self):
        self.a.jellyfin("GET", "/Users")
        p = lambda key, title: {"key": key, "title": title, "reason": "Not responding"}
        t, everything = time.time(), {"app:Sonarr", "app:Radarr", "tracker", "file:Sonarr"}
        n = self.a.notifications
        n.follow([p("app:Radarr", "Radarr")], everything - {"app:Radarr"}, t)
        self.assertEqual(self.announced, [])
        n.follow([p("app:Radarr", "Radarr")], everything - {"app:Radarr"}, t + 301)
        self.assertEqual([a[0] for a in self.announced], ["Radarr is not working"])
        self.assertTrue(self.announced[0][2]["admins"])
        n.follow([], everything - {"app:Radarr"}, t + 400)  # unknown state: say nothing
        self.assertEqual(len(self.announced), 1)
        n.follow([], everything, t + 500)
        self.assertEqual(self.announced[-1][0], "Radarr is back")
        n.follow([p(f"tracker:{i}", f"T{i}") for i in range(5)], everything, t + 600)
        self.assertEqual(self.announced[-1][0], "5 problems on the server")

    def test_recipients(self):
        """An outage only goes to administrators, a title to rate only to the person."""
        del self.a.notifications.send  # the real one, except the last step to the phone
        gone = []
        self.a.notifications.post = lambda a, body, topic: gone.append(a["endpoint"][-1])
        for i, n in enumerate(("admin", "Camille", "Léo"), 1):
            self.assertEqual(test_app.Notifications.subscribe(self, self.sign_in(n), i)[0], 200)
        self.a.notifications.follow([{"key": "tracker:1", "title": "A tracker", "reason": "Down"}], {"tracker"}, time.time())
        self.assertEqual(gone, ["1"])
        self.a.notifications.send("The Tides", "To rate", "seen", jf=ident(2))
        self.assertEqual(gone, ["1", "2"])

    def test_tidy(self):
        for a, b in (("New.Girl.S02.Multi.WEBRip", "New Girl, season 2"), ("[X] A.Film.2019.1080p", "A Film"), ("1917.2019.MULTi", "1917"), ("Series.S01E04.FRENCH", "Series, season 1, episode 4")):
            self.assertEqual(fixes.tidy(a), b)


class Storage(More):
    def setUp(self):
        super().setUp()
        self.admin = self.sign_in("admin")

    def read(self):
        self.a.storage.forget()
        return self.block("storage", self.admin)

    def names(self):
        return {x["name"]: x["cause"] for x in self.read()["listing"]}

    def test_listing(self):
        p = self.read()
        # neither the favourite (22), nor the sharing too recent (23), nor the diptych tied to a recent film (24), nor what has just been watched
        self.assertEqual({x["name"]: x["cause"] for x in p["listing"]}, {"movie/20": "never", "movie/21": "seen", "tv/30/1 tv/30/2": "never"})
        self.assertEqual(p["disk"], {"used": 750 * GO, "total": 1000 * GO})  # the disk of the library, not the system's
        vallee = next(x for x in p["listing"] if x["name"].startswith("tv"))
        self.assertEqual((vallee["size"], vallee["seasons"]), (18 * GO, 2))
        self.assertFalse([k for x in p["listing"] for k in x if k[0] == "_"])
        self.assertEqual(self.req("/api/state?blocks=storage", who=self.sign_in("Camille"))[1].get("storage"), None)

    def test_doubt(self):
        """A film Jellyfin does not know, a followed show, a mute service: nothing is suggested."""
        self.m.AGES = {k: v for k, v in self.m.AGES.items() if k != 20}
        self.m.views[3, ident(1301)] = {"Played": True, "LastPlayedDate": iso(5)}
        self.assertEqual(self.names(), {"movie/21": "seen"})
        self.m.qbit.cut = True
        self.assertIsNone(self.read())

    def test_forgotten_torrent(self):
        """Radarr no longer knows where the film comes from: suggested only if its file is linked to nothing else."""
        f = self.folder + "/film.mkv"
        open(f, "w").close()
        self.m.story = [x for x in self.m.story if x[1] != 20]
        self.assertNotIn("movie/20", self.names())  # file out of reach, no history
        self.m.films[20]["movieFile"] = {"path": f}
        self.assertIn("movie/20", self.names())
        os.link(f, f + ".share")
        self.assertNotIn("movie/20", self.names())

    def test_torrent_too_big(self):
        self.m.torrents["a" * 40]["size"] = 12 * GO
        self.assertIn("movie/20", self.names())
        self.m.torrents["a" * 40]["size"] = 30 * GO
        self.assertNotIn("movie/20", self.names())

    def test_loose_torrent(self):
        """Two torrents without a folder of their own have the same address: neither is suggested, and one does not take the other away."""
        for h in "ab":
            self.m.torrents[h * 40]["content_path"] = "/t/"
        self.assertEqual(set(self.names()), {"tv/30/1 tv/30/2"})

    def test_shared_elsewhere(self):
        """The same file on another tracker, where sharing is not over: the title stays."""
        self.m.torrents["f" * 40]["seeding_time"] = 86400
        self.assertNotIn("movie/20", self.names())

    def delete(self, *names):
        st, d = self.req("/api/storage", {"names": list(names)}, who=self.admin)
        self.assertEqual(st, 200, d)
        return self.wait(lambda: self.a.jobs.results and not self.a.jobs.busy and self.a.jobs.results[-1], "the deletion")

    def test_film(self):
        f = self.delete("movie/20", "movie/22", "movie/999")  # the favourite and the unknown one are ignored
        self.assertEqual(f["text"], "1 title deleted, 10.0 GB, 2 failed")
        self.assertNotIn(20, self.m.films)
        self.assertIn(22, self.m.films)
        self.assertEqual(sorted(k[0] for k in self.m.torrents), ["b", "c", "d", "e"])  # both sharings of the same file

    def test_seasons(self):
        self.assertTrue(self.delete("tv/30/1 tv/30/2")["ok"])
        self.assertEqual((self.m.seasons, self.m.monitored), ({1: [], 2: []}, {1: False, 2: False}))
        self.assertNotIn("e" * 40, self.m.torrents)

    def test_changed_meanwhile(self):
        self.read()
        self.m.views[3, ident(120)] = {"PlaybackPositionTicks": 5, "LastPlayedDate": iso(0)}  # someone has just started it
        f = self.delete("movie/20")
        self.assertFalse(f["ok"])
        self.assertIn(20, self.m.films)
        self.assertIn("a" * 40, self.m.torrents)

    def test_radarr_refused(self):
        """Radarr down at the time of deletion: the torrents stay."""
        x = next(x for x in self.a.storage.read()["listing"] if x["name"] == "movie/20")
        self.m.radarr.cut = True
        with self.assertRaises(OSError):
            self.a.storage.clear(x)
        self.assertIn("a" * 40, self.m.torrents)

    def test_bad_request(self):
        for d in ({}, {"names": []}, {"names": "movie/20"}, {"names": [1]}, {"names": ["x"] * 51}):
            self.assertEqual(self.req("/api/storage", d, who=self.admin)[0], 400, d)
        self.assertEqual(self.req("/api/storage", {"names": ["movie/20"]}, who=self.sign_in("Camille"))[0], 403)

    def test_reason(self):
        t, j = time.time(), 86400
        for views, age, expected in (([], 100, "never"), ([], 10, None), ([(True, False, t - 70 * j)], 100, "seen"), ([(True, False, t - 5 * j)], 100, None),
                                   ([(False, True, t - 95 * j)], 100, "abandoned"), ([(False, True, t - 70 * j)], 100, None), ([(True, False, t - 95 * j), (False, True, t - 95 * j)], 100, "abandoned")):
            self.assertEqual(storage.reason(views, t, age), expected, (views, age))

    def test_projection(self):
        day = lambda n: time.strftime("%Y-%m-%d", time.localtime(time.time() - n * 86400))
        self.assertEqual(storage.project([(day(1), 5), (day(0), 6)], 100), ("short", None))
        self.assertEqual(storage.project([(day(n), 50) for n in (2, 1, 0)], 100), ("stable", None))
        state, d = storage.project([(day(n), 90 - n) for n in (3, 2, 1, 0)], 100)
        self.assertEqual((state, d), ("filling", day(-10)))


class WithoutQbit(More):
    rules = {"PANTOUFLARR_QBITTORRENT_URL": "", "PANTOUFLARR_RADARR_URL": "", "PANTOUFLARR_RADARR_KEY": ""}

    def test_sonarr_alone(self):
        admin = self.sign_in("admin")
        self.assertEqual({x["name"] for x in self.block("storage", admin)["listing"]}, {"tv/30/1", "tv/30/2"})  # without torrents, every season is free
        self.assertEqual(self.block("releases", admin)[0]["title"], "The Tides")
        self.assertEqual(self.req("/api/storage", {"names": ["tv/30/1"]}, who=admin)[0], 200)
        self.wait(lambda: self.m.seasons[1] == [], "the deletion")
        self.assertEqual((self.m.seasons[2], self.m.monitored), ([3], {1: False, 2: True}))


class Rate(More):
    def link(self, who, what, value):
        return self.req("/api/link", {"what": what, "value": value}, who=who)

    def test_letterboxd(self):
        """Only a link: the person says when it is done."""
        cam = self.sign_in("Camille")
        st, d = self.link(cam, "letterboxd", "yes")
        self.assertEqual((st, d["tracking"]["letterboxd"]), (200, True), d)
        self.a.tracking.step()
        l = self.block("rate", cam)
        self.assertEqual([(x["key"], x["toward"], x["name"]) for x in l if x["kind"] == "movie"], [("movie/1", "letterboxd", "The Long Voyage")])
        self.assertEqual(self.req("/api/ratings?kind=movie&id=1", who=cam)[1]["rate"], {"toward": "letterboxd", "rating": None, "name": "The Long Voyage"})
        self.assertEqual(self.req("/api/rate", {"key": "movie/1", "what": "open"}, who=cam)[0], 200)
        self.assertTrue(self.block("rate", cam)[0]["open"])
        self.assertEqual(self.req("/api/rate", {"key": "movie/1", "what": "done"}, who=cam)[0], 200)
        self.assertEqual(self.block("rate", cam), [])

    def test_refract(self):
        cam = self.sign_in("Camille")
        self.assertEqual(self.link(cam, "refract", "abc")[0], 400)
        self.assertIn("recognise", self.link(cam, "refract", "rfk_fake")[1]["error"])
        st, d = self.link(cam, "refract", "rfk_good")
        self.assertEqual((st, d["tracking"]["refract"]), (200, True), d)
        self.assertNotIn("rfk_good", str(self.req("/api/state", who=cam)[1]))  # the key never comes out
        self.wait(lambda: self.block("rate", cam), "the film")
        self.assertEqual(self.req("/api/rate", {"key": "movie/1", "what": "refract", "ratings": {"film": 11}}, who=cam)[0], 400)
        self.assertEqual(self.req("/api/rate", {"key": "movie/1", "what": "refract", "ratings": {"film": 8}}, who=cam)[0], 200)
        self.assertEqual([(m, c) for m, c, d in self.m.refracts if m in ("POST", "PUT")], [("POST", "/history/movies"), ("PUT", "/ratings/movies/r1")])
        self.assertNotIn("movie/1", [x["key"] for x in self.block("rate", cam)])

    def test_reminder(self):
        cam = self.sign_in("Camille")
        self.m.episodes = [1, 2, 3]
        self.link(cam, "refract", "rfk_good")
        self.wait(lambda: self.a.tracking.account(ident(2))["start"], "the first survey")
        self.m.views[2, ident(1101)] = {"Played": True, "LastPlayedDate": iso(0)}
        t = time.time()
        self.a.tracking.step(t)
        self.a.tracking.step(t + 7200)
        a = [x for x in self.announced if x[0] == "The Tides"]
        self.assertEqual(len(a), 1, self.announced)
        self.assertEqual(a[0][2]["jf"], ident(2))
        self.assertIn("Season 1, episode 1", a[0][1])

    def test_deleted_account(self):
        cam = self.sign_in("Camille")
        self.link(cam, "refract", "rfk_good")
        self.req("/api/kindle", {"mail": "cam@kindle.com"}, who=cam)
        self.assertEqual(self.req("/api/family", {"what": "delete", "id": ident(2)}, who=self.sign_in("admin"))[0], 200)
        self.assertEqual((self.a.db.all("SELECT * FROM account"), self.a.db.all("SELECT * FROM ereader")), ([], []))


class Books(More):
    LIGHTHOUSE = {"source": "trial", "source_id": "s1", "title": "Jeanne Morel - Le Phare des ombres [FRENCH] epub", "indexer": "A tracker", "seeders": 4, "size_bytes": 900000, "format": "epub", "language": "fr"}

    def query(self, who, q):
        st, d = self.req("/api/books?q=" + q.replace(" ", "+"), who=who)
        self.assertEqual(st, 200, d)
        return d

    def request_state(self):
        return self.a.db.one("SELECT * FROM book_request ORDER BY id DESC")

    def advance(self, wanted):
        def f():
            self.a.books.advance()
            return self.request_state()["state"] == wanted
        self.wait(f, wanted)

    def test_library(self):
        cam = self.sign_in("Camille")
        l = self.block("books", cam)["books"]
        self.assertEqual({x["t"]: x["en"] for x in l}, {"Le Départ": False, "The Long Road": True, "Un vieux manuel": False, "Format rare": False})  # the language comes from the text, not from the label
        st, d = self.req("/api/book?b=1", who=cam)
        self.assertEqual((st, d["t"], d["s"], d["n"], d["f"]), (200, "Le Départ", "Les Marins", 1, ["EPUB"]))
        self.assertEqual(self.req("/cover/1", who=cam)[0], 200)
        st, b = self.req("/epub/1", who=cam)
        self.assertEqual((st, b[:2], self.headers["Content-Disposition"]), (200, b"PK", 'attachment; filename="le-depart.epub"'))
        self.assertEqual([self.req(p, who=cam)[0] for p in ("/epub/3", "/epub/99", "/cover/99", "/api/book?b=99", "/api/book?i=zz")], [404, 404, 404, 400, 400])
        self.assertEqual([self.req(p)[0] for p in ("/epub/1", "/cover/1", "/api/book?b=1", "/api/books?q=le")], [401] * 4)

    def test_read_only(self):
        before = {f: os.stat(os.path.join(d, f)).st_mtime_ns for d, _, l in os.walk(self.m.calibre) for f in l}
        cam = self.sign_in("Camille")
        self.block("books", cam)
        self.req("/epub/1", who=cam)
        self.assertEqual(before, {f: os.stat(os.path.join(d, f)).st_mtime_ns for d, _, l in os.walk(self.m.calibre) for f in l})

    def test_outside(self):
        """A forged path in Calibre does not lead outside the library."""
        with open(self.folder + "/secret.epub", "w") as f:
            f.write("secret")
        l = dict(self.a.books.calibre.book(1), path=self.folder, formats={"EPUB": "secret"})
        self.assertIsNone(self.a.books.calibre.file(l, "EPUB"))

    def test_a_request(self):
        """From the search to the Kindle: approval, download, arrival, sending, notification."""
        cam, admin = self.sign_in("Camille"), self.sign_in("admin")
        d = self.query(cam, "phare des ombres")
        self.assertEqual([x["t"] for x in d["items"]], ["Le Phare des ombres"])
        i = d["items"][0]["id"]
        self.assertIn("kindle.com", self.req("/api/kindle", {"mail": "cam@example.com"}, who=cam)[1]["error"])
        self.assertEqual(self.req("/api/kindle", {"mail": "cam@kindle.com"}, who=cam)[1]["me"]["kindle"], "cam@kindle.com")
        st, d = self.req("/api/book/ask", {"i": i, "language": "fr", "auto": True}, who=cam)
        self.assertEqual((st, d["waiting"], d["books"]["requests"][0]["state"]), (200, True, "Awaiting approval"), d)
        self.a.books.advance()
        self.assertEqual(self.request_state()["state"], "waiting")  # nothing leaves without approval
        n = self.request_state()["id"]
        self.assertEqual(self.req("/api/book/request", {"id": n, "what": "accept"}, who=cam)[0], 400)
        self.assertEqual(self.block("books", admin)["requests"][0]["kind"], "waiting")
        self.assertEqual(self.block("books", self.sign_in("Léo"))["requests"], [])
        self.m.sources = [dict(self.LIGHTHOUSE, source_id="s0", title="Jeanne Morel - Trois livres [FRENCH] epub"), self.LIGHTHOUSE]
        self.a.arrivals.step(time.time())
        self.assertEqual(self.req("/api/book/request", {"id": n, "what": "accept"}, who=admin)[0], 200)
        self.advance("downloading")
        self.assertEqual(self.request_state()["task"], "s1")
        self.a.books.advance()
        self.assertEqual(self.request_state()["pct"], 40)
        self.m.book_arrived("s1", "Le Phare des ombres", "Jeanne Morel")
        self.advance("ready")
        self.assertEqual(len(self.m.mailbox.mails), 1)
        a, body = self.m.mailbox.mails[0]
        x = email.message_from_bytes(body)
        self.assertEqual((a, [p.get_filename() for p in x.walk() if p.get_filename()]), ("cam@kindle.com", ["le-phare-des-ombres.epub"]))
        self.announced.clear()
        self.a.arrivals.step(time.time())
        self.a.arrivals.step(time.time() + 900)
        self.assertEqual([(t, y, k["link"], k["owner"][0]) for t, y, k in self.announced if "book" in y], [("Le Phare des ombres", "The book is here.", "#book/b/5", ident(2))])
        d = self.req("/api/book?i=" + i, who=cam)[1]
        self.assertEqual((d["own"], d["me"], len(d["received"])), (True, True, 1))
        self.assertEqual(self.req("/api/book?b=5", who=self.sign_in("Léo"))[1]["received"], [])  # everyone only sees their own deliveries
        self.assertEqual(self.req("/api/book?b=5", who=admin)[1]["received"][0]["who"], "Camille")

    def test_automatic(self):
        cam = self.sign_in("Camille")
        self.m.seerr_people[2]["permissions"] = 32 | 128
        i = self.query(cam, "cote sauvage")["items"][0]["id"]
        self.assertFalse(self.req("/api/book/ask", {"i": i, "language": "fr"}, who=cam)[1]["waiting"])
        self.advance("not_found")
        self.assertEqual(self.req("/api/book/ask", {"i": i, "language": "de"}, who=cam)[0], 400)

    def test_bad_files(self):
        """Another language, an audiobook, no sharing, a batch: never taken."""
        for more in ({"language": "de"}, {"title": "Jeanne Morel - Le Phare des ombres AUDIOBOOK mp3"}, {"seeders": 0}, {"title": "Jeanne Morel - Le Phare des ombres [GERMAN] epub"}, {"title": "Autre auteur - Le Phare des ombres epub"}):
            self.assertIsNone(text.choose([{**self.LIGHTHOUSE, **more}], "Le Phare des ombres", "Jeanne Morel"), more)
        self.assertEqual(text.choose([{k: v for k, v in self.LIGHTHOUSE.items() if k not in ("seeders", "language")}], "Le Phare des ombres", "Jeanne Morel")["source_id"], "s1")  # direct source, with neither sharing nor language
        self.assertIsNone(text.choose([{**self.LIGHTHOUSE, "language": None, "title": "Jeanne Morel - Le Phare des ombres epub"}], "Le Phare des ombres", "Jeanne Morel", language="en", other_title="Le Phare des ombres"))
        self.assertIsNone(text.choose([{**self.LIGHTHOUSE, "language": "fr"}], "Le Phare des ombres", "Jeanne Morel", language="en"))

    def test_titles(self):
        for t, expected in (("Le Phare (Les Marins, tome 2)", ("Le Phare", "Les Marins", 2)), ("Les Marins (Tome 2) - Le Phare", ("Le Phare", "Les Marins", 2)), ("Les Marins, tome 2 : Le Phare", ("Le Phare", "Les Marins", 2)),
                           ("Le Phare (Tome 2)", ("Le Phare, tome 2", "Le Phare", 2)), ("Le Phare (roman)", ("Le Phare", None, None)), ("Le Phare", ("Le Phare", None, None))):
            self.assertEqual(text.split_title(t), expected)

    def test_outage(self):
        cam = self.sign_in("admin")
        i = self.query(cam, "trois hivers")["items"][0]["id"]
        self.m.shelfmark.cut = True
        self.assertEqual(self.req("/api/book/ask", {"i": i, "language": "fr"}, who=cam)[0], 200)
        self.advance("not_found")
        self.assertIn("not responding", self.request_state()["message"])
        self.m.shelfmark.cut = False
        self.m.sources = [dict(self.LIGHTHOUSE, source_id="s2", title="Paul Rivet - Trois hivers FRENCH epub")]
        self.assertEqual(self.req("/api/book/request", {"id": self.request_state()["id"], "what": "retry"}, who=cam)[0], 200)
        self.advance("downloading")
        self.m.buckets = {"error": {"s2": {}}}
        self.advance("not_found")  # the only file failed, it is not taken again

    def test_refused_sending(self):
        cam = self.sign_in("Camille")
        self.assertIn("address", self.req("/api/book/send", {"b": "1"}, who=cam)[1]["error"])
        self.req("/api/kindle", {"mail": "cam@kindle.com"}, who=cam)
        self.assertIn("CBZ", self.req("/api/book/send", {"b": "4"}, who=cam)[1]["error"])
        self.assertEqual(self.req("/api/book/send", {"b": "3"}, who=cam)[0], 200)
        self.assertEqual(len(self.m.mailbox.mails), 1)

    def test_reviews(self):
        cam = self.sign_in("Camille")
        i = self.query(cam, "trois hivers")["items"][0]["id"]
        d = self.req("/api/book/reviews?i=" + i, who=cam)[1]
        self.assertEqual((d["rating"], len(d["reviews"])), (4.5, 5))

    def test_many_books(self):
        """The language of every book is read little by little."""
        for n in range(60):
            add_book(self.m.calibre, f"Book {n}", "Ann Field", "en", formats=("EPUB",))
        c = self.a.books.calibre
        self.assertLess(sum(l["language"] == "en" for l in c.books()), 60)
        self.assertEqual(sum(l["language"] == "en" for l in c.books()), 61)


class WithoutRequests(More):
    rules = {"PANTOUFLARR_SHELFMARK_URL": "", "PANTOUFLARR_SHELFMARK_KEY": "", "PANTOUFLARR_MAIL_SERVER": ""}

    def test_library_only(self):
        cam = self.sign_in("Camille")
        d = self.req("/api/state", who=cam)[1]
        self.assertEqual((d["modules"]["books"], d["modules"]["book_requests"], d["modules"]["kindle"]), (True, False, False))
        self.assertEqual(self.req("/api/books?q=start", who=cam)[1]["items"], [])
        self.assertEqual(self.req("/api/book/ask", {"b": "1", "language": "en"}, who=cam)[0], 400)
        self.assertEqual(self.req("/api/kindle", {"mail": "a@kindle.com"}, who=cam)[0], 404)


class WithoutModules(Case):
    def test_nothing_extra(self):
        """With only Jellyfin and Seerr, the addresses of the other screens do not exist."""
        admin = self.sign_in("admin")
        self.assertEqual({k for k, v in self.req("/api/state", who=admin)[1]["modules"].items() if v}, {"ratings"})
        for p, d in (("/api/fixes", {"key": "x", "what": "y"}), ("/api/storage", {"names": ["x"]}), ("/api/kindle", {"mail": ""}), ("/api/book/ask", {"i": "a1"})):
            self.assertEqual(self.req(p, d, who=admin)[0], 404, p)
        for p in ("/api/books?q=abc", "/api/book?b=1", "/cover/1", "/epub/1"):
            self.assertEqual(self.req(p, who=admin)[0], 404, p)


class MoreSettings(More):
    def test_errors(self):
        for more, word in (({"PANTOUFLARR_SONARR_KEY": ""}, "sonarr"), ({"PANTOUFLARR_BOOKS_CALIBRE": "/nulle/part"}, "calibre"), ({"PANTOUFLARR_BOOKS_CALIBRE": ""}, "shelfmark"),
                          ({"PANTOUFLARR_MAIL_FROM": "maison"}, "mail"), ({"PANTOUFLARR_MAIL_PORT": "abc"}, "number"), ({"PANTOUFLARR_DISPLAY_TIMEZONE": "Mars/Database"}, "timezone"),
                          ({"PANTOUFLARR_STORAGE_MEASURE": "disk"}, "measure"), ({"PANTOUFLARR_RADARR_URL": "radarr"}, "radarr")):
            with self.assertRaises(r.SettingsError) as c:
                complete(self.m, self.folder, **more)
            self.assertIn(word, str(c.exception))

    def test_socket(self):
        """A service reached through a Unix socket, with a prefix."""
        import socketserver

        from tests.fake import Response

        class Hook(socketserver.UnixStreamServer):
            answer, received, cut = staticmethod(lambda m, p, q, d, h: (200, {"p": p, "q": q, "d": d}) if h.get("X-Api-Key") == "k" else (401, None)), [], False
            finish_request = lambda s, req, addr: Response(req, ("local", 0), s)
        path = self.folder + "/x.sock"
        with Hook(path, Response) as s:
            threading.Thread(target=s.serve_forever, args=(.02,), daemon=True).start()
            url = r.address("shelfmark.url", f"unix:{path}:/books/", True)
            self.assertEqual(WithKey("x", url, "k", "/api")("POST", "/a", {"b": 1}, c=True), {"p": "/books/api/a", "q": {"c": "true"}, "d": {"b": 1}})
            with self.assertRaises(OSError):
                WithKey("x", url, "fake", "/api")("GET", "/a")
            s.shutdown()
        with self.assertRaises(r.SettingsError):
            r.address("jellyfin.url", f"unix:{path}")

    def test_check(self):
        self.assertTrue(server.check(self.a.r))
        self.m.sonarr.cut = True
        self.assertFalse(server.check(self.a.r))
        self.assertFalse(server.check({**self.a.r, "qbittorrent_password": "fake"}))
        self.assertIn("qBittorrent refuses this name or password", self.logged.getvalue())
