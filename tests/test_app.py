"""python3 -m unittest: the whole app, from the web address down to the fake services."""
import base64
import contextlib
import http.client
import io
import json
import os
import tempfile
import threading
import time
import tomllib
import unittest

from cryptography.hazmat.primitives.asymmetric import ec

from tests.fake import PASSWORD, World, ident, settings
from pantouflarr import arrivals, language, notifications, server
from pantouflarr import settings as r


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        release = contextlib.redirect_stdout(io.StringIO())  # the app's logs
        self.logged = release.__enter__()
        self.addCleanup(release.__exit__, None, None, None)
        self.m = World()
        self.a = server.Application(settings(self.m, d.name))
        self.addCleanup(self.a.db.c.close)
        self.s = server.Server(self.a)
        threading.Thread(target=self.s.serve_forever, args=(.02,), daemon=True).start()
        for x in (self.s, self.m.jf, self.m.seerr):
            self.addCleanup(x.server_close)
            self.addCleanup(x.shutdown)

    def req(self, path, body=None, who=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=20)
        h = {"Content-Type": "application/json", **({"Cookie": "pantouflarr=" + who} if who else {}), **(headers or {})}
        c.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), h)
        x = c.getresponse()
        self.headers, b = x.headers, x.read()
        c.close()
        return x.status, json.loads(b) if x.headers.get_content_type() == "application/json" and b else b

    def sign_in(self, name, password=PASSWORD):
        st, d = self.req("/api/login", {"name": name, "password": password})
        self.assertEqual(st, 200, d)
        return self.headers["Set-Cookie"].split(";")[0].partition("=")[2]


class Login(Case):
    def test_login(self):
        for name, password in (("Camille", "fake"), ("Camille", ""), ("person", PASSWORD), ("", PASSWORD), ("", "")):
            self.assertEqual(self.req("/api/login", {"name": name, "password": password})[0], 400, (name, password))
        self.assertEqual(self.req("/api/state")[0], 401)
        leo, admin = self.sign_in("leo"), self.sign_in("ADMIN")  # no accent and no capitals
        self.assertEqual(self.req("/api/state", who=leo)[1]["me"], {"name": "Léo", "admin": False, "tracking": {"letterboxd": False, "refract": False, "reminder": True}})
        self.assertEqual(self.req("/api/state", who=admin)[1]["me"]["admin"], True)

    def test_cookie(self):
        self.sign_in("Camille")
        self.assertIn("HttpOnly; SameSite=Lax", self.headers["Set-Cookie"])
        self.assertNotIn("Secure", self.headers["Set-Cookie"])
        self.a.r.update(https=True, path="/app/")
        self.sign_in("Camille")
        self.assertIn("Path=/app/;", self.headers["Set-Cookie"])
        self.assertIn("Secure", self.headers["Set-Cookie"])

    def test_too_many_attempts(self):
        for _ in range(12):
            self.req("/api/login", {"name": "Camille", "password": "fake"})
        self.assertIn("Too many attempts", self.req("/api/login", {"name": "Camille", "password": PASSWORD})[1]["error"])
        self.sign_in("Léo")  # the others are not blocked

    def test_closed_account_and_removed_rights(self):
        cam, admin = self.sign_in("Camille"), self.sign_in("admin")
        self.m.people[ident(1)]["Policy"]["IsAdministrator"] = False
        self.a.family.checked.clear()
        self.assertEqual(self.req("/api/state?blocks=family", who=admin)[1]["me"]["admin"], False)
        self.m.people[ident(2)]["Policy"]["IsDisabled"] = True
        self.a.family.checked.clear()
        self.assertEqual(self.req("/api/state", who=cam)[0], 401)

    def test_sign_out(self):
        cam = self.sign_in("Camille")
        self.assertEqual(self.req("/api/sign_out", {}, cam)[0], 200)
        self.assertEqual(self.req("/api/state", who=cam)[0], 401)
        self.assertFalse(self.m.tokens)

    def test_password(self):
        cam, other = self.sign_in("Camille"), self.sign_in("Camille")
        for current, new in (("fake", "brand-new"), (PASSWORD, "short"), (PASSWORD, PASSWORD), (PASSWORD, None)):
            self.assertEqual(self.req("/api/password", {"current": current, "new": new}, cam)[0], 400)
        self.assertEqual(self.req("/api/password", {"current": PASSWORD, "new": "brand-new"}, cam)[0], 200)
        self.a.family.checked.clear()
        self.assertEqual((self.req("/api/state", who=cam)[0], self.req("/api/state", who=other)[0]), (200, 401))
        self.assertEqual(self.req("/api/password", {"current": PASSWORD, "new": "brand-new"}, self.sign_in("admin"))[0], 400)


class Rights(Case):
    def test_member(self):
        """A member reaches nothing of the administration, and only sees what concerns them."""
        cam = self.sign_in("Camille")
        for p in ("/api/family", "/api/request", "/api/nimporte"):
            self.assertEqual((self.req(p, {"id": 1, "what": "delete"}, cam)[0], self.req(p, {})[0]), (403, 401), p)
        self.assertEqual(self.req("/api/nimporte", who=cam)[0], 403)
        d = self.req("/api/state?blocks=arrived,requests,watching,family", who=cam)[1]
        self.assertEqual(set(d), {"arrived", "requests", "me", "links", "modules"})
        self.assertEqual({x["who"] for x in d["requests"]}, {"Camille"})
        self.assertEqual({x["state"] for x in d["requests"]}, {"Awaiting approval", "Here"})
        self.assertNotIn("Private Evening", [x["title"] for x in d["arrived"]])
        f = self.req("/api/details?kind=movie&id=2", who=cam)[1]  # requested by Léo
        self.assertEqual((f["requests"], f["watched"], f["request"]), ([], [], True))
        f = self.req("/api/details?kind=movie&id=3", who=cam)[1]
        self.assertEqual((f["present"], f["closed"], f["item"], f["file"]), (True, True, None, None))
        f = self.req("/api/details?kind=movie&id=1", who=cam)[1]
        self.assertEqual([v["name"] for v in f["watched"]], ["Camille"])
        self.assertNotIn("closed", f)

    def test_administrator(self):
        admin = self.sign_in("admin")
        self.m.plays = [{"UserName": "Camille", "LastActivityDate": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "NowPlayingItem": {"Id": ident(101), "Type": "Movie", "Name": "x"}}]
        d = self.req("/api/state", who=admin)[1]
        self.assertEqual([(x["who"], x["title"]) for x in d["watching"]], [("Camille", "The Long Voyage")])
        self.assertEqual([x["title"] for x in d["arrived"]], ["The Long Voyage", "Private Evening", "The Tides"])
        self.assertEqual(d["arrived"][2]["detail"], "Episodes 1 to 3")
        self.assertEqual(len(d["requests"]), 3)
        f = self.req("/api/details?kind=movie&id=1", who=admin)[1]
        self.assertEqual({v["name"]: v["state"] for v in f["watched"]}, {"admin": "no", "Camille": "seen", "Léo": "no"})

    def test_refused_requests(self):
        admin = self.sign_in("admin")
        self.assertEqual(self.req("/api/family", {"what": "invite"}, admin, {"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.req("/api/family", {"what": "invite"}, admin, {"Content-Type": "text/plain"})[0], 403)
        self.assertEqual(self.req("/api/family", {"x": "y" * 6000}, admin)[0], 413)
        self.assertEqual(self.req("/api/family", [1], admin)[0], 400)

    def test_files(self):
        for p, code in (("/", 200), ("/app.js?v=1", 200), ("/fonts/geist-latin.woff2", 200), ("/pantouflarr.webmanifest", 200), ("/../server.py", 404), ("/fonts/../../server.py", 404), ("/%2e%2e/server.py", 404), ("/fonts/", 404), ("/absent.js", 404)):
            self.assertEqual(self.req(p)[0], code, p)
        self.assertIn("frame-ancestors 'none'", self.req("/") and self.headers["Content-Security-Policy"])

    def test_poster(self):
        self.assertEqual(self.req(f"/poster/{ident(101)}")[0], 401)
        cam = self.sign_in("Camille")
        st, b = self.req(f"/poster/{ident(101)}", who=cam)
        self.assertEqual((st, b[:4], self.headers["Content-Type"]), (200, b"\x89PNG", "image/png"))
        self.assertEqual((self.req(f"/poster/{ident(5000)}", who=cam)[0], self.req("/poster/../Users", who=cam)[0]), (404, 404))


class Requests(Case):
    def test_search(self):
        cam = self.sign_in("Camille")
        self.assertEqual([(x["title"], x["state"]) for x in self.req("/api/search?kind=movie&q=voyage", who=cam)[1]["titles"]], [("The Long Voyage", "available")])
        self.assertEqual(self.req("/api/search?kind=movie&q=x", who=cam)[1]["titles"], [])
        self.assertEqual(self.req("/api/search?kind=person&q=voyage", who=cam)[0], 400)
        self.assertEqual(self.req("/api/details?kind=movie&id=999", who=cam)[1]["error"], "This title cannot be found.")
        self.assertEqual(self.req("/api/ratings?kind=movie&id=1", who=cam)[1], {"imdb": 7.6, "critics": 91, "public": 84, "more": [], "rate": {"toward": None, "rating": None}})

    def test_seasons(self):
        f = self.req("/api/details?kind=tv&id=10", who=self.sign_in("Camille"))[1]
        self.assertEqual([(s["n"], s["state"]) for s in f["seasons"]], [(1, "available"), (2, "requested"), (3, "missing")])

    def test_requesting(self):
        """Everyone requests in their own name, with their own rights."""
        cam, admin = self.sign_in("Camille"), self.sign_in("admin")
        self.m.requests.clear()
        self.assertEqual(self.req("/api/ask", {"kind": "movie", "id": 2}, cam)[1], {"ok": True, "waiting": True})
        self.assertEqual((self.m.requests[-1]["requestedBy"]["displayName"], self.m.seerr.received[-1][4]), ("Camille", "2"))
        self.assertIn("already requested", self.req("/api/ask", {"kind": "movie", "id": 2}, admin)[1]["error"])
        self.assertEqual(self.req("/api/ask", {"kind": "tv", "id": 10, "seasons": [3]}, admin)[1]["waiting"], False)
        self.assertIn("Nothing new", self.req("/api/ask", {"kind": "tv", "id": 10, "seasons": [3]}, cam)[1]["error"])
        for d in ({"kind": "tv", "id": 10}, {"kind": "movie", "id": 1, "seasons": [1]}, {"kind": "tv", "id": 10, "seasons": ["1"]}, {"kind": "x", "id": 1}, {"kind": "movie", "id": "1/../2"}):
            self.assertEqual(self.req("/api/ask", d, cam)[0], 400, d)
        self.m.seerr_people[3]["permissions"] = 0
        self.assertIn("not allowed", self.req("/api/ask", {"kind": "movie", "id": 1}, self.sign_in("Léo"))[1]["error"])

    def test_no_seerr_account(self):
        del self.m.seerr_people[2]
        cam = self.sign_in("Camille")
        self.assertIn("not linked", self.req("/api/ask", {"kind": "movie", "id": 2}, cam)[1]["error"])
        self.assertEqual(self.req("/api/state?blocks=requests", who=cam)[1]["requests"], [])

    def test_approve(self):
        admin = self.sign_in("admin")
        d = self.req("/api/request", {"id": 1, "response": "approve"}, admin)[1]["requests"]
        self.assertEqual({x["id"]: x["state"] for x in d}[1], "Searching")
        self.assertIn("already", self.req("/api/request", {"id": 1, "response": "decline"}, admin)[1]["error"])
        self.assertEqual(self.req("/api/request", {"id": 2, "response": "../x"}, admin)[0], 404)

    def test_outages(self):
        """A stopped service only empties its own block, and the session goes on."""
        cam = self.sign_in("Camille")
        self.m.seerr.cut = True
        d = self.req("/api/state", who=cam)[1]
        self.assertIsNone(d["requests"])
        self.assertTrue(d["arrived"])
        self.assertEqual(self.req("/api/search?kind=movie&q=voyage", who=cam)[0], 502)
        self.m.seerr.cut, self.m.jf.cut = False, True
        self.a.cache.clear()
        self.a.family.checked.clear()
        d = self.req("/api/state", who=cam)[1]
        self.assertIsNone(d["arrived"])
        self.assertTrue(d["requests"])


class Family(Case):
    def test_invitation(self):
        admin = self.sign_in("admin")
        code = self.req("/api/family", {"what": "invite", "auto": False}, admin)[1]["code"]
        self.assertEqual((self.req("/api/invitation", {"code": f"{code[:4]}-{code[4:].lower()}"})[0], self.req("/api/invitation", {"code": "AAAA"})[0]), (200, 400))
        for name, password in (("Léo", "long-enough"), ("leo", "long-enough"), ("ADMIN", "long-enough"), ("<b>", "long-enough"), ("", "long-enough"), ("Zoé", "short"), ("Zoé", None)):
            self.assertEqual(self.req("/api/signup", {"code": code, "name": name, "password": password})[0], 400, name)
        res = []
        threads = [threading.Thread(target=lambda n=n: res.append(self.a.family.sign_up(code, n, "long-enough"))) for n in ("Zoé", "Max", "Tom")]
        threading.excepthook, before = lambda x: None, threading.excepthook
        [f.start() for f in threads], [f.join() for f in threads]
        threading.excepthook = before
        self.assertEqual((len(res), len(self.m.people)), (1, 4))  # three people, a single code
        self.assertEqual(self.m.seerr_people[4]["permissions"], 32)
        self.assertEqual(self.req("/api/state", who=self.sign_in(res[0], "long-enough"))[1]["me"]["admin"], False)

    def test_signup_opens_the_session(self):
        code = self.a.family.invite(True)
        self.assertEqual(self.req("/api/signup", {"code": code, "name": " Zoé  B ", "password": "long-enough"})[0], 200)
        self.assertEqual(self.req("/api/state", who=self.headers["Set-Cookie"].split(";")[0].partition("=")[2])[1]["me"]["name"], "Zoé B")
        self.assertEqual(self.m.seerr_people[4]["permissions"], 32 | 128)

    def test_code_given_back_if_jellyfin_refuses(self):
        code = self.a.family.invite(True)
        self.m.jf.cut = True
        self.assertNotEqual(self.req("/api/signup", {"code": code, "name": "Zoé", "password": "long-enough"})[0], 200)
        self.m.jf.cut = False
        self.assertEqual(self.req("/api/signup", {"code": code, "name": "Zoé", "password": "long-enough"})[0], 200)

    def test_code_expired_or_cancelled(self):
        admin, code = self.sign_in("admin"), self.a.family.invite(True)
        self.a.db.write("UPDATE invitation SET ends=1")
        self.assertEqual(self.req("/api/invitation", {"code": code})[0], 400)
        code = self.a.family.invite(True)
        self.assertEqual(self.req("/api/family", {"what": "cancel", "code": code}, admin)[1]["family"]["invitations"], [])
        self.assertEqual(self.req("/api/invitation", {"code": code})[0], 400)

    def test_admin(self):
        admin, cam = self.sign_in("admin"), self.sign_in("Camille")
        for what in ("delete", "password", "auto"):  # never an administrator
            self.assertEqual(self.req("/api/family", {"what": what, "id": ident(1), "password": "long-enough"}, admin)[0], 400)
        self.assertEqual(len(self.m.people), 3)
        d = self.req("/api/family", {"what": "auto", "id": ident(2), "on": True}, admin)[1]["family"]
        self.assertEqual({m["name"]: m["auto"] for m in d["members"]}, {"admin": True, "Camille": True, "Léo": False})
        self.req("/api/family", {"what": "password", "id": ident(2), "password": "changed-by-admin"}, admin)
        self.assertEqual(self.req("/api/state", who=cam)[0], 401)
        cam = self.sign_in("Camille", "changed-by-admin")
        self.assertEqual(self.req("/api/family", {"what": "delete", "id": ident(2)}, admin)[0], 200)
        self.assertEqual((self.req("/api/state", who=cam)[0], ident(2) in self.m.people, 2 in self.m.seerr_people), (401, False, False))

    def test_no_half_deletion(self):
        self.m.seerr.cut = True
        self.assertNotEqual(self.req("/api/family", {"what": "delete", "id": ident(2)}, self.sign_in("admin"))[0], 200)
        self.assertIn(ident(2), self.m.people)


class Notifications(Case):
    def subscribe(self, who, n, requests=None):
        b = lambda x: base64.urlsafe_b64encode(x).rstrip(b"=").decode()
        a = {"endpoint": f"https://web.push.apple.com/{n}", "keys": {"p256dh": b(notifications.raw(ec.generate_private_key(ec.SECP256R1()).public_key())), "auth": b(os.urandom(16))}}
        return self.req("/api/notifications", {"subscription": a, "requests": requests}, who)

    def test_subscription(self):
        cam = self.sign_in("Camille")
        self.assertEqual(self.subscribe(cam, 1, "all")[1]["requests"], "mine")  # for administrators
        self.assertEqual(self.subscribe(self.sign_in("admin"), 2, "all")[1]["requests"], "all")
        for p in ("https://example.org/x", "http://web.push.apple.com/x", "https://web.push.apple.com@example.org/x"):
            self.assertEqual(self.req("/api/notifications", {"subscription": {"endpoint": p, "keys": {"p256dh": "x", "auth": "x"}}}, cam)[0], 400, p)

    def test_arrival(self):
        """A requested season arrives: a single notification, to the right person."""
        gone = []
        self.a.notifications.post = lambda a, body, topic: gone.append((a["endpoint"][-1], json.loads(body)))
        self.subscribe(self.sign_in("Camille"), 1), self.subscribe(self.sign_in("Léo"), 2), self.subscribe(self.sign_in("admin"), 3, "all")
        self.m.requests[0].update(status=2, seasons=[{"seasonNumber": 1}])
        t, x = time.time(), self.a.arrivals
        x.step(t)
        self.m.episodes += [4]
        x.step(t + 60)
        self.m.episodes += [5]
        x.step(t + 120)
        self.assertEqual(gone, [])  # the rest may still be arriving
        x.step(t + 120 + arrivals.QUIET)
        x.step(t + 900)
        self.assertEqual(sorted((p, c["title"], c["text"], c["link"]) for p, c in gone), [
            ("1", "The Tides", "Season 1: episodes 4 and 5 are here.", "#details/tv/10/1"), ("3", "The Tides", "Season 1: episodes 4 and 5 are here. Requested by Camille.", "#details/tv/10/1")])

    def test_closed_account(self):
        self.subscribe(self.sign_in("Camille"), 1)
        self.a.notifications.post = lambda *a: self.fail("a closed account receives nothing")
        self.m.tokens.clear()
        self.a.family.checked.clear()
        self.a.notifications.send("t", "x", "s", owner=(2, "Camille"))


class Settings(unittest.TestCase):
    GOOD = '[server]\naddress="https://a.example/films/"\n[jellyfin]\nurl="http://j:8096/"\nkey="abc"\n[seerr]\nurl="http://s:5055"\nkey="d+/="\n'

    def read(self, text, **env):
        with tempfile.TemporaryDirectory() as d:
            with open(f"{d}/r.toml", "w") as f:
                f.write(text)
            return r.read(f"{d}/r.toml", env), d

    def test_good(self):
        x, d = self.read(self.GOOD)
        self.assertEqual((x["https"], x["path"], x["jellyfin_url"], x["data"]), (True, "/films/", "http://j:8096", f"{d}/data"))
        x = self.read(self.GOOD, PANTOUFLARR_JELLYFIN_KEY="other", PANTOUFLARR_DISPLAY_INFUSE="yes")[0]
        self.assertEqual((x["jellyfin_key"], x["display_infuse"]), ("other", True))

    def test_bad(self):
        for text, word in (("", "missing"), (self.GOOD + "[x]\ny=1", "unknown"), (self.GOOD.replace("key=", "clef="), "unknown"), (self.GOOD.replace("https://", ""), "full address"),
                           (self.GOOD.replace("abc", 'a\\"b'), "unexpected"), (self.GOOD + '[display]\ninfuse="maybe"', "true or false"), ("[", "not written correctly"),
                           (self.GOOD.replace("[jellyfin]", 'listen="8787"\n[jellyfin]'), "127.0.0.1:8787")):
            with self.assertRaises(r.SettingsError) as e:
                self.read(text)
            self.assertIn(word, str(e.exception))

    def test_no_file(self):
        """Everything through the environment, as in a container; and a folder in place of the file is told plainly."""
        with tempfile.TemporaryDirectory() as d:
            env = {"SERVER_ADDRESS": "https://a.example/", "SERVER_LISTEN": "0.0.0.0:8787", "SERVER_DATA": f"{d}/data", "JELLYFIN_URL": "http://jellyfin:8096", "JELLYFIN_KEY": "a", "SEERR_URL": "http://seerr:5055", "SEERR_KEY": "b"}
            x = r.read(f"{d}/absent.toml", {f"PANTOUFLARR_{k}": v for k, v in env.items()})
            self.assertEqual((x["server_listen"], x["data"], x["jellyfin_url"]), ("0.0.0.0:8787", f"{d}/data", "http://jellyfin:8096"))
            with self.assertRaises(r.SettingsError) as e:
                r.read(d, {})
            self.assertIn("cannot be read", str(e.exception))

    def test_example(self):
        """Both examples can be read, and offer the same settings."""
        names = []
        self.addCleanup(language.choose, "en")
        for name in ("settings.example.toml", "settings.example.fr.toml"):
            with open(os.path.join(os.path.dirname(__file__), "..", name), encoding="utf-8") as f:
                text = f.read()
            self.read(text, PANTOUFLARR_JELLYFIN_KEY="a", PANTOUFLARR_SEERR_KEY="b")
            self.assertEqual(language.code, "fr" if ".fr." in name else "en")
            names.append({(p, n) for p, d in tomllib.loads(text).items() for n in d})
        self.assertEqual(*names)


if __name__ == "__main__":
    unittest.main()
