"""What someone with bad intentions would try, from outside or with a member account."""
import json
import socket

from tests.fake import PASSWORD
from tests.test_modules import More
from tests.test_app import Case, Notifications
from pantouflarr import server

ADMIN_POST = ("fixes", "restart", "storage", "family", "request")


class Outside(Case):
    def raw(self, text, n=65536):
        """Everything the server answers to these bytes, on a single connection."""
        with socket.create_connection(("127.0.0.1", self.s.server_port), timeout=1.5) as c:
            c.sendall(text.encode("latin-1"))
            out = b""
            try:
                while x := c.recv(n):
                    out += x
            except TimeoutError:
                pass
        return out.decode("latin-1")

    def test_hidden_request(self):
        """A request slipped into the body of another would be taken for the next person's, behind a proxy that keeps its connections."""
        cachee = "GET /not-there HTTP/1.1\r\nHost: x\r\n\r\n"
        for head in ("GET /healthz", "HEAD /healthz", "GET /api/state"):
            for body in (f"Content-Length: {len(cachee)}\r\n\r\n{cachee}", f"Transfer-Encoding: chunked\r\n\r\n{len(cachee):x}\r\n{cachee}\r\n0\r\n\r\n"):
                r = self.raw(f"{head} HTTP/1.1\r\nHost: x\r\n{body}")
                self.assertEqual(r.count("HTTP/1.1 "), 1, (head, r[-400:]))
        for n in ("\xb2", "-1", "+5", "1_0", "5, 5"):
            r = self.raw(f"POST /api/login HTTP/1.1\r\nHost: x\r\nContent-Length: {n}\r\n\r\n{cachee}")
            self.assertEqual(r.count("HTTP/1.1 "), 1, (n, r[-400:]))
            self.assertIn(" 413 ", r.split("\r\n")[0], n)
        r = self.raw(f"POST /api/login HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\nContent-Length: 60\r\n\r\n{{}}{cachee}")
        self.assertEqual(r.count("HTTP/1.1 "), 1, r[-400:])

    def test_other_site(self):
        """A form of another site can only send text without asking the browser for permission."""
        admin = self.sign_in("admin")
        for t in ("text/plain", "text/plain; application/json", "text/plain;x=application/json", "application/x-www-form-urlencoded", "", "application/jsonp"):
            self.assertEqual(self.req("/api/sign_out", {}, admin, {"Content-Type": t})[0], 403, t)
        for d in ("cross-site", "same-site", "none"):
            self.assertEqual(self.req("/api/sign_out", {}, admin, {"Sec-Fetch-Site": d})[0], 403, d)
        self.assertEqual(self.req("/api/state", who=admin)[0], 200)
        self.assertEqual(self.req("/api/sign_out", {}, admin, {"Content-Type": "Application/JSON; charset=utf-8"})[0], 200)

    def test_no_account(self):
        for p in sorted(server.MEMBER_GET | {"/api/unknown", "/icon/jellyfin", "/poster/" + "0" * 32}):
            if p.startswith("/api/") or p.count("/") > 1:
                self.assertEqual(self.req(p)[0], 401, p)
        for p in sorted(server.MEMBER_POST | {"/api/" + x for x in ADMIN_POST} | {"/api/unknown", "/api/ext/x/y"}):
            for who in (None, "", "x" * 43, "' OR 1=1 --"):
                self.assertEqual(self.req(p, {}, who)[0], 401, p)

    def test_paths(self):
        for p in ("/../settings.py", "/%2e%2e/settings.py", "/fonts/../../settings.py", "//etc/passwd", "/ext/../page.js", "/server.py", "/settings.toml", "/data/pantouflarr.sqlite"):
            self.assertEqual(self.req(p)[0], 404, p)

    def test_twisted_bodies(self):
        for c in ("[" * 4900, "null", "[]", '"x"', "{", "9" * 4900):
            r = self.raw(f"POST /api/login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: {len(c)}\r\nConnection: close\r\n\r\n{c}")
            self.assertIn(" 400 ", r.split("\r\n")[0], c[:5])

    def test_headers(self):
        for p in ("/", "/app.js", "/api/state", "/nothing"):
            self.req(p)
            self.assertEqual(self.headers["X-Content-Type-Options"], "nosniff")
            self.assertIn("script-src 'self';", self.headers["Content-Security-Policy"])
            self.assertIn("frame-ancestors 'none'", self.headers["Content-Security-Policy"])
            self.assertNotIn("unsafe", self.headers["Content-Security-Policy"])

    def test_attempts_per_address(self):
        """Someone trying passwords only closes the door on themselves."""
        de = lambda ip: {"X-Forwarded-For": ip}
        trial = lambda name, password, ip: self.req("/api/login", {"name": name, "password": password}, None, de(ip))
        for i in range(70):
            trial(f"unknown{i}", "fake", "203.0.113.9")
        self.assertIn("Too many attempts", trial("Léo", PASSWORD, "203.0.113.9")[1]["error"])
        self.assertEqual(trial("Léo", PASSWORD, "198.51.100.7")[0], 200)
        for _ in range(14):
            trial("Camille", "fake", "203.0.113.10")
        self.assertIn("Too many attempts", trial("Camille", PASSWORD, "203.0.113.10")[1]["error"])
        self.assertEqual(trial("Camille", PASSWORD, "198.51.100.7")[0], 200)
        # changing address at every attempt, or making one up in front of the real one, does not open the door
        self.a.failures.clear()
        for i in range(60):
            trial("Léo", "fake", f"192.0.2.{i}")
        self.assertIn("Too many attempts", trial("Léo", PASSWORD, "192.0.2.200")[1]["error"])
        self.a.failures.clear()
        for i in range(12):
            trial("Léo", "fake", f"10.0.0.{i}, 203.0.113.11")
        self.assertIn("Too many attempts", trial("Léo", PASSWORD, "10.0.0.99, 203.0.113.11")[1]["error"])
        self.a.failures.clear()
        for i in range(12):
            trial("Léo", "fake", f"2001:db8:1:2::{i:x}")
        self.assertIn("Too many attempts", trial("Léo", PASSWORD, "2001:db8:1:2:ffff::1")[1]["error"])


class Devices(Notifications):
    def test_endless_subscriptions(self):
        cam = self.sign_in("Camille")
        for i in range(12):
            self.assertEqual(self.subscribe(cam, i)[0], 200)
        l = [x["endpoint"] for x in self.a.db.all("SELECT endpoint FROM subscriber")]
        self.assertLessEqual(len(l), 3)
        self.assertIn("https://web.push.apple.com/11", l)
        self.subscribe(self.sign_in("Léo"), 50)
        self.assertEqual(self.a.db.one("SELECT count(*) n FROM subscriber WHERE endpoint LIKE '%/50'")["n"], 1)


class Member(More):
    def test_closed_by_default(self):
        cam = self.sign_in("Camille")
        for p in ADMIN_POST:
            self.assertEqual(self.req("/api/" + p, {"what": "invite"}, cam)[0], 403, p)
        self.assertEqual(self.req("/api/unknown", {}, cam)[0], 403)
        d = self.req("/api/state?blocks=" + ",".join(self.a.blocks), who=cam)[1]
        self.assertEqual({k for k in d if k in self.a.blocks} - {k for k, v in self.a.blocks.items() if v[2]}, set())
        t = json.dumps(d)
        for secret in (self.m.people and "key-jellyfin", "key-seerr", self.a.r["sonarr_key"], self.a.r["qbittorrent_password"]):
            self.assertNotIn(secret, t)

    def test_closed_books(self):
        """A library closed to someone is also closed to whoever knows the addresses."""
        cam, admin, leo = self.sign_in("Camille"), self.sign_in("admin"), self.sign_in("Léo")
        i = next(l["id"] for l in self.a.books.calibre.books() if self.a.books.calibre.file(l, "EPUB"))
        read = (f"/epub/{i}", f"/cover/{i}", "/api/books?q=le", f"/api/book?b={i}", f"/api/book/reviews?b={i}")
        post = (("/api/book/ask", {"b": str(i), "language": "fr"}), ("/api/book/send", {"b": str(i)}), ("/api/book/request", {"id": 1, "what": "retry"}), ("/api/kindle", {"mail": "x@kindle.com"}))
        self.assertEqual(self.req(read[0], who=cam)[0], 200)
        self.a.books.open = lambda me: me["admin"] or me["name"] == "Léo"
        for p in read:
            self.assertEqual(self.req(p, who=cam)[0], 403, p)
        for p, d in post:
            self.assertEqual(self.req(p, d, cam)[0], 403, p)
        self.assertNotIn("books", self.req("/api/state?blocks=books", who=cam)[1])
        for who in (admin, leo):
            self.assertEqual(self.req(read[0], who=who)[0], 200)
            self.assertIn("books", self.req("/api/state?blocks=books", who=who)[1])

    def test_request_of_another(self):
        cam, leo = self.sign_in("Camille"), self.sign_in("Léo")
        self.a.db.write("INSERT INTO book_request(id,who,name,item,language,state,created,change) VALUES(900,?,'Léo','a1','fr','not_found',1,1)", self.a.db.one("SELECT jf FROM session WHERE name='Léo'")["jf"])
        for what in ("retry", "accept", "refuse", "french"):
            self.assertEqual(self.req("/api/book/request", {"id": 900, "what": what}, cam)[0], 400)
        self.assertEqual(self.req("/api/book/request", {"id": 900, "what": "accept"}, leo)[0], 400)
        self.assertEqual(self.a.db.one("SELECT state FROM book_request WHERE id=900")["state"], "not_found")


del Case, More, Notifications  # otherwise their own tests would run again here
