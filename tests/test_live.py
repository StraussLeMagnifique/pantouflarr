"""Live transfers, state of the apps, restart, extensions."""
import os

import time


from tests.fake_extras import GO, complete
from tests.test_modules import More
from tests.test_app import Case
from pantouflarr import settings as r
from pantouflarr import server

EXT = '''
from pantouflarr.services import Refusal
def setup(p):
    p.block("listing", lambda me: {"word": p.settings["word"]})
    p.block("open", lambda me: me["name"], members=True)
    def act(me, d):
        if d.get("no"): raise Refusal("Not that.")
        if d.get("breaks"): raise OSError("cut")
        return {"done": d["x"]}
    p.action("make", act)
    p.action("all", lambda me, d: {"who": me["name"]}, members=True)
    p.fixes(lambda: [{"key": "a", "kind": "info", "title": "Some info", "reason": "To see", "choices": [("ok", "Fix", None, "One moment", lambda: "Fixed")]},
                      {"key": "b", "kind": "outage", "title": "Some outage", "reason": "To see"}])
'''


class Transfers(More):
    def test_live(self):
        t = lambda **k: {"name": "One.Film.2024.MULTi.1080p", "state": "downloading", "progress": .425, "dlspeed": 3000000, "upspeed": 0, "eta": 600, "size": 4 * GO, "completion_on": -1, **k}
        self.m.direct = [t(), t(name="Other.S01.FRENCH", dlspeed=0, eta=8640000), t(state="stoppedDL"), t(name="Finished.2020.VFF", state="uploading", progress=1, upspeed=90000, completion_on=int(time.time()) - 90)]
        d = self.block("transfers", self.sign_in("admin"))
        self.assertEqual([(x["title"], x["pct"], x["left"]) for x in d["incoming"]], [("One Film", 42, 600), ("Other, season 1", 42, None)])
        self.assertEqual(([x["title"] for x in d["outgoing"]], [x["title"] for x in d["finished"]], d["connected"]), (["Finished"], ["Finished"], True))

    def test_member(self):
        d = self.req("/api/state?blocks=transfers,apps", who=self.sign_in("Camille"))[1]
        self.assertFalse({"transfers", "apps"} & set(d))
        self.assertEqual(self.req("/api/restart", {"name": "Sonarr"}, who=self.sign_in("Camille"))[0], 403)


class Apps(More):
    def setUp(self):
        super().setUp()
        self.admin, self.witness = self.sign_in("admin"), os.path.join(self.folder, "restarted")

    def state(self, fresh=True):
        if fresh:
            self.a.fixes.forget()
        return {x["name"]: x for x in self.block("apps", self.admin)["listing"]}

    def test_restart(self):
        self.a.fixes.restarts |= {"Sonarr": ["touch", self.witness + " ; x"], "Radarr": ["false"]}
        self.assertEqual({x["state"] for x in self.state().values()}, {"ok"})
        self.assertEqual(self.state()["qBittorrent"]["version"], "5")
        self.assertIsNone(self.state()["Prowlarr"]["question"])
        self.m.sonarr.cut = True
        self.assertEqual(self.state()["Sonarr"]["state"], "waiting")
        self.assertEqual(self.state()["Sonarr"]["state"], "outage")
        l = self.block("fixes", self.admin)["listing"]
        self.assertEqual([(x["title"], [c["what"] for c in x["choices"]]) for x in l], [("Sonarr", ["restart"])])
        self.assertEqual(self.req("/api/restart", {"name": "Sonarr"}, who=self.admin)[0], 200)
        self.wait(lambda: self.a.jobs.results and not self.a.jobs.busy, "the restart")
        self.assertTrue(os.path.exists(self.witness + " ; x"))  # no shell: a single name, as it is
        self.assertEqual((self.state()["Sonarr"]["state"], self.state()["Sonarr"]["reason"]), ("waiting", "Restarted, waiting"))
        self.m.sonarr.cut = False
        self.assertEqual(self.state()["Sonarr"]["state"], "ok")
        self.req("/api/restart", {"name": "Radarr"}, who=self.admin)
        self.wait(lambda: len(self.a.jobs.results) == 2, "the failure")
        self.assertFalse(self.a.jobs.results[-1]["ok"])
        for n in ("Prowlarr", "other", None):
            self.assertEqual(self.req("/api/restart", {"name": n}, who=self.admin)[0], 400)

    def test_cutoff(self):
        self.a.fixes.restarts["Jellyfin"] = ["true"]
        self.a.blocks["watching"] = lambda me: [{"who": "Léo", "title": "A film", "link": None}], 10, False
        self.assertIn("Léo is watching A film", self.state()["Jellyfin"]["question"])


class LiveSettings(More):
    def write(self, text):
        with open(self.folder + "/settings.toml", "w") as f:
            f.write(text)
        return complete(self.m, self.folder)

    def test_apps(self):
        x = self.write(f'[sonarr]\nrestart = "systemctl --user restart \'my sonarr\'"\n[[app]]\nname = "Bazarr"\nurl = "{self.m.sonarr.url}"\nrestart = "docker restart bazarr"\n')
        self.assertEqual(x["restarts"], {"Sonarr": ["systemctl", "--user", "restart", "my sonarr"], "Bazarr": ["docker", "restart", "bazarr"]})
        server.answers(x["apps"][0]["url"])  # 401: it is there
        self.m.sonarr.cut = True
        with self.assertRaises(OSError):
            server.answers(x["apps"][0]["url"])
        for t in ('[[app]]\nname = "Sonarr"\nurl = "http://a"\n', '[[app]]\nname = "x"\n', '[[app]]\nname = "a:b"\nurl = "http://a"\n', '[[app]]\nname = "x"\nurl = "http://a"\nkey = "b"\n', '[sonarr]\nrestart = "a \'b"\n',
                  '[extensions.a]\nb = 1\n', '[extensions]\nfolder = "x"\n[extensions."../a"]\n', 'app = "x"\n'):
            with self.assertRaises(r.SettingsError, msg=t):
                self.write(t)


class Extensions(Case):
    def setup(self, **ext):
        d = os.path.join(self.data_folder(), "ext")
        for name, code in ext.items():
            os.makedirs(f"{d}/{name}")
            for f, c in (("__init__.py", code), ("page.js", "extend({where: 'home', view: () => ''});"), ("secret.txt", "x")):
                with open(f"{d}/{name}/{f}", "w") as s:
                    s.write(c)
        self.a.r |= {"extensions_folder": d, "extensions": {n: {"word": "hello"} for n in ext}, "apps": [], "restarts": {}}
        a = server.Application(self.a.r)
        self.addCleanup(a.db.c.close)
        self.s.application = a
        return a

    def data_folder(self):
        return os.path.dirname(self.a.db.c.execute("PRAGMA database_list").fetchone()[2])

    def test_app(self):
        a = self.setup(try_one=EXT, broken="1 / 0")
        admin, cam = self.sign_in("admin"), self.sign_in("Camille")
        state = lambda who: self.req("/api/state?blocks=try_one/listing,try_one/open,fixes", who=who)[1]
        d = state(admin)
        self.assertEqual((d["try_one/listing"], d["try_one/open"]), ({"word": "hello"}, "admin"))
        self.assertEqual([x["title"] for x in d["fixes"]["listing"]], ["Extension broken", "Some info", "Some outage"])
        self.assertEqual({k for k in state(cam) if "try_one" in k}, {"try_one/open"})
        self.assertEqual([x["title"] for x in a.fixes.problems()[0]], ["Extension broken", "Some outage"])  # plain information does not ring
        act = lambda who, d, what="make": self.req(f"/api/ext/try_one/{what}", d, who=who)
        self.assertEqual(act(admin, {"x": 3}), (200, {"done": 3}))
        self.assertEqual(act(admin, {"no": 1}), (400, {"error": "Not that."}))
        self.assertEqual(act(admin, {"breaks": 1})[0], 400)
        self.assertEqual(act(cam, {"x": 3})[0], 403)
        self.assertEqual(act(None, {"x": 3})[0], 401)
        self.assertEqual(act(cam, {}, "all"), (200, {"who": "Camille"}))
        self.assertEqual((act(admin, {}, "nothing")[0], act(cam, {}, "nothing")[0]), (404, 403))
        page = self.req("/")[1].decode()
        self.assertLess(page.index("ext/try_one/page.js"), page.index('src="app.js'))
        self.assertNotIn("broken", page)
        self.assertEqual(self.req("/ext/try_one/page.js")[0], 200)
        for p in ("/ext/try_one/__init__.py", "/ext/try_one/secret.txt", "/ext/try_one/page.css", "/ext/other/page.js", "/ext/try_one/../try_one/secret.txt"):
            self.assertEqual(self.req(p)[0], 404, p)
        self.assertEqual(self.req("/api/fixes", {"key": "ext-try_one:a", "what": "ok"}, who=admin)[0], 200)

    def test_open_to_all(self):
        self.setup(trial=EXT)
        os.chmod(self.a.r["extensions_folder"] + "/trial/__init__.py", 0o666)
        a = server.Application(self.a.r)
        self.addCleanup(a.db.c.close)
        self.assertEqual(a.extensions, {})


HOOKS = '''
from pantouflarr import tracking
class Tracking(tracking.Tracking):
    names = {**tracking.Tracking.names, "notebook": "Notebook"}
    def __init__(self, before): self.__dict__.update(before.__dict__)
    def toward(self, c, kind): return "notebook" if kind == "movie" else super().toward(c, kind)
    def already(self, who, tmdb): return True
    def complete(self, who, l): return [x | {"name": "Title of the notebook"} for x in l]
def setup(p):
    p.replace("tracking", Tracking(p.app.tracking))
    p.protect(lambda: {tuple(x) for x in p.settings["wanted"]})
    p.ratings(lambda kind, tmdb: {"more": [("Notebook", 4.1, "/ 5")], "page": "x"})
    p.ratings(lambda kind, tmdb: 1 / 0)
'''


class Hooks(More):
    """What an extension can plug in: another diary, ratings, titles to keep."""
    def setup(self, wanted=()):
        d = self.folder + "/ext/notebook"
        os.makedirs(d)
        with open(d + "/__init__.py", "w") as f:
            f.write(HOOKS)
        send = self.a.notifications.send
        self.a = self.s.application = server.Application(self.a.r | {"extensions_folder": self.folder + "/ext", "extensions": {"notebook": {"wanted": wanted}}})
        self.addCleanup(self.a.db.c.close)
        self.a.tracking.send = send

    def test_diary_and_ratings(self):
        self.setup()
        cam = self.sign_in("Camille")
        n = self.req("/api/ratings?kind=movie&id=1", who=cam)[1]
        self.assertEqual((n["more"], n["page"], n["imdb"], n["rate"]["toward"]), ([["Notebook", 4.1, "/ 5"]], "x", 7.6, "notebook"))
        self.a.tracking.set(self.a.jellyfin.people()[1]["Id"], "reminder", 1)
        self.a.tracking.step()
        l = self.block("rate", cam)
        self.assertTrue(l)
        self.assertEqual({(x["toward"], x["name"], x["rewatch"]) for x in l}, {("notebook", "Title of the notebook", True)})

    def test_storage(self):
        """Nobody has watched it, but someone wants to: it does not go."""
        admin = self.sign_in("admin")
        never = lambda d: [x["title"] for x in d["listing"] if x["cause"] == "never"]
        d = self.block("storage", admin)
        l = never(d)
        self.assertTrue(l)
        self.assertFalse(d["wanted"])
        self.setup([list(k) for k, t in self.m.TITLES.items() if t == l[0]])
        d = self.block("storage", admin)
        self.assertEqual((never(d), d["wanted"]), (l[1:], True))


class Shortcuts(More):
    rules = {"PANTOUFLARR_SONARR_PUBLIC": "https://home.example/sonarr/"}

    def test_links(self):
        os.makedirs(self.a.r["data"] + "/icons", exist_ok=True)
        with open(self.a.r["data"] + "/icons/sonarr.svg", "w") as f:
            f.write("<svg/>")
        admin, cam = self.sign_in("admin"), self.sign_in("Camille")
        l = self.req("/api/state?blocks=disk", who=admin)[1]
        self.assertIn({"name": "Sonarr", "url": "https://home.example/sonarr/", "group": "Films and shows", "members": False, "icon": None}, l["links"]["apps"])
        self.assertGreater(l["disk"]["total"], l["disk"]["used"])
        d = self.req("/api/state?blocks=disk", who=cam)[1]
        self.assertFalse([x for x in d["links"]["apps"] if x["name"] == "Sonarr"] or "disk" in d)
        self.assertEqual((self.req("/icon/sonarr", who=cam)[0], self.req("/icon/radarr", who=cam)[0], self.req("/icon/sonarr")[0]), (200, 404, 401))
