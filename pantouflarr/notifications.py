"""Notifications on the phone (Web Push): arrived requests (`arrivals.py`), titles to rate (`tracking.py`), and outages for administrators.

The content is encrypted for the device (RFC 8291, aes128gcm) and signed with the server's key (RFC 8292, VAPID): Apple carries it without being able to read it.
A subscription follows the session that created it: session closed or password changed, nothing leaves any more.
"""
import base64
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .language import T

# the only notification services accepted: the address comes from the browser, it must not be able to aim at anything else
SERVICES = re.compile(r"([a-z0-9-]+\.)*push\.apple\.com|fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|[a-z0-9-]+\.notify\.windows\.com")
PATIENCE = {"app": 300, "tracker": 0, "file": 3600}  # seconds before notifying; Prowlarr has already waited six hours
PAUSE = 60
CONTACT = "mailto:admin@example.com"  # mandatory field, deliberately anonymous
DEVICES = 3  # subscriptions per session: a browser has only one, the others are stale
CHOICES = ("mine", "all", "none")  # arrived requests to announce on a device

b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
de64 = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
raw = lambda k: k.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
derive = lambda salt, info, n, secret: HKDF(hashes.SHA256(), n, salt, info).derive(secret)


def server_key(path):
    if not os.path.exists(path):
        k = ec.generate_private_key(ec.SECP256R1())
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    with open(path, "rb") as f:
        return serialization.load_pem_private_key(f.read(), None)


def encrypt(text, p256dh, auth):
    them, me, salt = de64(p256dh), ec.generate_private_key(ec.SECP256R1()), os.urandom(16)
    common = me.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), them))
    ikm = derive(de64(auth), b"WebPush: info\0" + them + raw(me.public_key()), 32, common)
    c = AESGCM(derive(salt, b"Content-Encoding: aes128gcm\0", 16, ikm)).encrypt(derive(salt, b"Content-Encoding: nonce\0", 12, ikm), text + b"\x02", None)
    return salt + (4096).to_bytes(4, "big") + b"\x41" + raw(me.public_key()) + c


def valid(endpoint, p256dh, auth):
    u = urllib.parse.urlsplit(endpoint)
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), de64(p256dh))
        return u.scheme == "https" and u.netloc == u.hostname and bool(SERVICES.fullmatch(u.hostname)) and len(endpoint) < 1000 and len(de64(auth)) == 16
    except (ValueError, TypeError):
        return False


class Notifications:
    def __init__(self, db, path, valid, number):
        """valid(session): does it still hold? number(jf): the person in Seerr, to find their requests."""
        self.db, self.key, self.valid, self.number = db, server_key(path), valid, number
        self.public = b64(raw(self.key.public_key()))

    # --- subscriptions
    def subscribe(self, d, token, admin):
        k = d.get("keys") if isinstance(d.get("keys"), dict) else {}
        l = [d.get("endpoint"), k.get("p256dh"), k.get("auth")]
        if not all(isinstance(x, str) for x in l) or not valid(*l):
            return False
        self.db.write("""INSERT INTO subscriber(endpoint,p256dh,auth,token) VALUES(?,?,?,?)
            ON CONFLICT(endpoint) DO UPDATE SET p256dh=excluded.p256dh, auth=excluded.auth, token=excluded.token""", *l, token)
        self.db.write("DELETE FROM subscriber WHERE token=? AND endpoint!=? AND endpoint NOT IN (SELECT endpoint FROM subscriber WHERE token=? AND endpoint!=? ORDER BY rowid DESC LIMIT ?)", token, l[0], token, l[0], DEVICES - 1)
        if d.get("requests") in CHOICES and (admin or d["requests"] != "all"):
            self.db.write("UPDATE subscriber SET requests=? WHERE endpoint=?", d["requests"], l[0])
        return self.db.one("SELECT requests FROM subscriber WHERE endpoint=?", l[0])["requests"]

    def forget(self, endpoint, token):
        self.db.write("DELETE FROM subscriber WHERE endpoint=? AND token=?", str(endpoint), token)

    # --- sending
    def token(self, endpoint):
        u = urllib.parse.urlsplit(endpoint)
        t = ".".join(b64(json.dumps(x, separators=(",", ":")).encode()) for x in (
            {"typ": "JWT", "alg": "ES256"}, {"aud": f"https://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": CONTACT}))
        r, s = decode_dss_signature(self.key.sign(t.encode(), ec.ECDSA(hashes.SHA256())))
        return f"{t}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"

    def post(self, a, body, topic):
        r = urllib.request.Request(a["endpoint"], encrypt(body, a["p256dh"], a["auth"]), {
            "Authorization": f"vapid t={self.token(a['endpoint'])}, k={self.public}", "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
            "TTL": "86400", "Urgency": "high", "Topic": topic}, method="POST")
        with urllib.request.urlopen(r, timeout=15):
            pass

    def send(self, title, text, topic, endpoint=None, link=None, owner=None, jf=None, admins=False):
        """endpoint: a single device, for a trial. owner: (Seerr number, name) of the person whose request it is; each device chose which ones it announces.
        jf: the devices of a single person. admins: those of administrators.
        Returns false if nothing got through although someone is waiting: it will be tried again."""
        l = self.db.all("SELECT a.*, s.jf, s.key, s.admin FROM subscriber a JOIN session s ON s.token=a.token WHERE ? IS NULL OR a.endpoint=?", endpoint, endpoint)
        l = [a for a in l if self.valid(a)]  # a closed account or a former administrator receives nothing any more
        if jf or admins:
            l = [a for a in l if a["jf"] == jf or admins and a["admin"]]
        elif endpoint is None:
            for a in l:
                a["theirs"] = a["jf"] == owner[0] or self.number(a["jf"]) == owner[0]
            l = [a for a in l if a["requests"] == "all" and a["admin"] or a["requests"] == "mine" and a["theirs"]]
        good = 0
        for a in l:
            body = json.dumps({"title": title, "text": text if a.get("theirs", True) else T("{0} Requested by {1}.", text, owner[1]), "topic": topic, "link": link}, ensure_ascii=False).encode()
            try:
                self.post(a, body, b64(hashlib.sha256(topic.encode()).digest())[:32])
                good += 1
            except urllib.error.HTTPError as e:
                print(f"notification: HTTP {e.code} {e.read()[:200]}", flush=True)
                if e.code in (404, 410):  # unsubscribed device
                    self.db.write("DELETE FROM subscriber WHERE endpoint=?", a["endpoint"])
            except OSError as e:
                print(f"notification: {type(e).__name__} {e}", flush=True)
        return bool(good) or not l and endpoint is None

    # --- server problems, for administrators
    def follow(self, listing, known, t):
        """listing: the current problems; read: the kinds whose state is really known, the others do not move."""
        kind = lambda key: key.split(":")[0]
        row = lambda key: bool({key, key.rpartition(":")[0], kind(key)} & known)
        before, current = {x["key"]: x for x in self.db.all("SELECT * FROM alert")}, {x["key"]: x for x in listing}
        for key, x in current.items():
            if key not in before:
                self.db.write("INSERT INTO alert VALUES(?,?,?,NULL)", key, x["title"], t)
                before[key] = {"key": key, "title": x["title"], "seen": t, "said": None}
        fresh = [x for c, x in current.items() if not before[c]["said"] and t - before[c]["seen"] >= PATIENCE.get(kind(c), 0)]
        if len(fresh) > 3:  # a general outage does not ring ten times
            ok = self.send(T("{0} problems on the server", len(fresh)), ", ".join(x["title"] for x in fresh), "together", admins=True)
            said = fresh if ok else []
        else:
            said = [x for x in fresh if self.send(x["title"] if kind(x["key"]) == "file" else T("{0} is not working", x['title']), x["reason"], x["key"], admins=True)]
        for x in said:
            self.db.write("UPDATE alert SET said=? WHERE key=?", t, x["key"])
        finished = [x for c, x in before.items() if c not in current and row(c)]
        for x in finished:
            self.db.write("DELETE FROM alert WHERE key=?", x["key"])
        revenus = [x for x in finished if x["said"] and kind(x["key"]) != "file"]
        if len(revenus) > 3:
            self.send(T("{0} services are back", len(revenus)), ", ".join(x["title"] for x in revenus), "together", admins=True)
        else:
            for x in revenus:
                self.send(T("{0} is back", x["title"]), T("The problem is fixed."), x["key"], admins=True)

    def start(self, problems):
        def f():
            time.sleep(90)  # time for everything to be up
            while True:
                try:
                    self.follow(*problems(), time.time())
                except Exception as e:
                    print(f"watching outages: {type(e).__name__} {e}", flush=True)
                time.sleep(PAUSE)
        threading.Thread(target=f, daemon=True).start()
