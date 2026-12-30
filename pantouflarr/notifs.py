"""Notifications sur le téléphone (Web Push) : demandes arrivées (`arrivees.py`), titres à noter (`suivi.py`), et pannes pour les administrateurs.

Le contenu est chiffré pour l'appareil (RFC 8291, aes128gcm) et signé avec la clé du serveur (RFC 8292, VAPID) : Apple transporte sans pouvoir lire.
Un abonnement suit la session qui l'a créé : session fermée ou mot de passe changé, plus rien ne part.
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

from .langue import T

# seuls services de notification acceptés : l'adresse vient du navigateur, elle ne doit pas pouvoir viser autre chose
SERVICES = re.compile(r"([a-z0-9-]+\.)*push\.apple\.com|fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|[a-z0-9-]+\.notify\.windows\.com")
PATIENCE = {"app": 300, "tracker": 0, "file": 3600}  # secondes avant de prévenir ; Prowlarr a déjà attendu six heures
PAUSE = 60
CONTACT = "mailto:admin@example.com"  # champ obligatoire, volontairement anonyme
APPAREILS = 3  # abonnements par session : un navigateur n'en a qu'un, les autres sont périmés
CHOIX = ("miennes", "toutes", "aucune")  # demandes arrivées à annoncer sur un appareil

b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
de64 = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
brut = lambda k: k.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
derive = lambda sel, info, n, secret: HKDF(hashes.SHA256(), n, sel, info).derive(secret)


def cle_serveur(chemin):
    if not os.path.exists(chemin):
        k = ec.generate_private_key(ec.SECP256R1())
        with open(os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    with open(chemin, "rb") as f:
        return serialization.load_pem_private_key(f.read(), None)


def chiffrer(texte, p256dh, auth):
    eux, moi, sel = de64(p256dh), ec.generate_private_key(ec.SECP256R1()), os.urandom(16)
    commun = moi.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), eux))
    ikm = derive(de64(auth), b"WebPush: info\0" + eux + brut(moi.public_key()), 32, commun)
    c = AESGCM(derive(sel, b"Content-Encoding: aes128gcm\0", 16, ikm)).encrypt(derive(sel, b"Content-Encoding: nonce\0", 12, ikm), texte + b"\x02", None)
    return sel + (4096).to_bytes(4, "big") + b"\x41" + brut(moi.public_key()) + c


def valable(point, p256dh, auth):
    u = urllib.parse.urlsplit(point)
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), de64(p256dh))
        return u.scheme == "https" and u.netloc == u.hostname and bool(SERVICES.fullmatch(u.hostname)) and len(point) < 1000 and len(de64(auth)) == 16
    except (ValueError, TypeError):
        return False


class Notifs:
    def __init__(self, db, chemin, valable, numero):
        """valable(session) : tient-elle toujours ? numero(jf) : la personne dans Seerr, pour retrouver ses demandes."""
        self.db, self.cle, self.valable, self.numero = db, cle_serveur(chemin), valable, numero
        self.publique = b64(brut(self.cle.public_key()))

    # --- abonnements
    def abonner(self, d, jeton, admin):
        k = d.get("keys") if isinstance(d.get("keys"), dict) else {}
        l = [d.get("endpoint"), k.get("p256dh"), k.get("auth")]
        if not all(isinstance(x, str) for x in l) or not valable(*l):
            return False
        self.db.ecrire("""INSERT INTO abonne(point,p256dh,auth,jeton) VALUES(?,?,?,?)
            ON CONFLICT(point) DO UPDATE SET p256dh=excluded.p256dh, auth=excluded.auth, jeton=excluded.jeton""", *l, jeton)
        self.db.ecrire("DELETE FROM abonne WHERE jeton=? AND point!=? AND point NOT IN (SELECT point FROM abonne WHERE jeton=? AND point!=? ORDER BY rowid DESC LIMIT ?)", jeton, l[0], jeton, l[0], APPAREILS - 1)
        if d.get("demandes") in CHOIX and (admin or d["demandes"] != "toutes"):
            self.db.ecrire("UPDATE abonne SET demandes=? WHERE point=?", d["demandes"], l[0])
        return self.db.un("SELECT demandes FROM abonne WHERE point=?", l[0])["demandes"]

    def oublier(self, point, jeton):
        self.db.ecrire("DELETE FROM abonne WHERE point=? AND jeton=?", str(point), jeton)

    # --- envoi
    def jeton(self, point):
        u = urllib.parse.urlsplit(point)
        t = ".".join(b64(json.dumps(x, separators=(",", ":")).encode()) for x in (
            {"typ": "JWT", "alg": "ES256"}, {"aud": f"https://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": CONTACT}))
        r, s = decode_dss_signature(self.cle.sign(t.encode(), ec.ECDSA(hashes.SHA256())))
        return f"{t}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"

    def poster(self, a, corps, sujet):
        r = urllib.request.Request(a["point"], chiffrer(corps, a["p256dh"], a["auth"]), {
            "Authorization": f"vapid t={self.jeton(a['point'])}, k={self.publique}", "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
            "TTL": "86400", "Urgency": "high", "Topic": sujet}, method="POST")
        with urllib.request.urlopen(r, timeout=15):
            pass

    def envoyer(self, titre, texte, sujet, point=None, lien=None, pour=None, jf=None, admins=False):
        """point : un seul appareil, pour un essai. pour : (numéro Seerr, nom) de la personne dont c'est la demande ; chaque appareil a choisi lesquelles il annonce.
        jf : les appareils d'une seule personne. admins : ceux des administrateurs.
        Rend faux si rien n'est arrivé alors que quelqu'un attend : on réessaiera."""
        l = self.db.tous("SELECT a.*, s.jf, s.cle, s.admin FROM abonne a JOIN session s ON s.jeton=a.jeton WHERE ? IS NULL OR a.point=?", point, point)
        l = [a for a in l if self.valable(a)]  # un compte fermé ou un ancien administrateur ne reçoit plus rien
        if jf or admins:
            l = [a for a in l if a["jf"] == jf or admins and a["admin"]]
        elif point is None:
            for a in l:
                a["sienne"] = a["jf"] == pour[0] or self.numero(a["jf"]) == pour[0]
            l = [a for a in l if a["demandes"] == "toutes" and a["admin"] or a["demandes"] == "miennes" and a["sienne"]]
        bons = 0
        for a in l:
            corps = json.dumps({"titre": titre, "texte": texte if a.get("sienne", True) else T("{0} Demandé par {1}.", texte, pour[1]), "sujet": sujet, "lien": lien}, ensure_ascii=False).encode()
            try:
                self.poster(a, corps, b64(hashlib.sha256(sujet.encode()).digest())[:32])
                bons += 1
            except urllib.error.HTTPError as e:
                print(f"notification : HTTP {e.code} {e.read()[:200]}", flush=True)
                if e.code in (404, 410):  # appareil désabonné
                    self.db.ecrire("DELETE FROM abonne WHERE point=?", a["point"])
            except OSError as e:
                print(f"notification : {type(e).__name__} {e}", flush=True)
        return bool(bons) or not l and point is None

    # --- problèmes du serveur, pour les administrateurs
    def suivre(self, liste, lus, t):
        """liste : les problèmes du moment ; lus : les genres dont l'état est vraiment connu, les autres ne bougent pas."""
        genre = lambda cle: cle.split(":")[0]
        lu = lambda cle: bool({cle, cle.rpartition(":")[0], genre(cle)} & lus)
        avant, ici = {x["cle"]: x for x in self.db.tous("SELECT * FROM alerte")}, {x["cle"]: x for x in liste}
        for cle, x in ici.items():
            if cle not in avant:
                self.db.ecrire("INSERT INTO alerte VALUES(?,?,?,NULL)", cle, x["titre"], t)
                avant[cle] = {"cle": cle, "titre": x["titre"], "vu": t, "dit": None}
        neufs = [x for c, x in ici.items() if not avant[c]["dit"] and t - avant[c]["vu"] >= PATIENCE.get(genre(c), 0)]
        if len(neufs) > 3:  # une panne générale ne fait pas sonner dix fois
            ok = self.envoyer(T("{0} problèmes sur le serveur", len(neufs)), ", ".join(x["titre"] for x in neufs), "ensemble", admins=True)
            dits = neufs if ok else []
        else:
            dits = [x for x in neufs if self.envoyer(x["titre"] if genre(x["cle"]) == "file" else T("{0} en panne", x['titre']), x["raison"], x["cle"], admins=True)]
        for x in dits:
            self.db.ecrire("UPDATE alerte SET dit=? WHERE cle=?", t, x["cle"])
        finis = [x for c, x in avant.items() if c not in ici and lu(c)]
        for x in finis:
            self.db.ecrire("DELETE FROM alerte WHERE cle=?", x["cle"])
        revenus = [x for x in finis if x["dit"] and genre(x["cle"]) != "file"]
        if len(revenus) > 3:
            self.envoyer(T("{0} services remarchent", len(revenus)), ", ".join(x["titre"] for x in revenus), "ensemble", admins=True)
        else:
            for x in revenus:
                self.envoyer(T("{0} remarche", x["titre"]), T("Le problème est réglé."), x["cle"], admins=True)

    def demarrer(self, problemes):
        def f():
            time.sleep(90)  # le temps que tout soit levé
            while True:
                try:
                    self.suivre(*problemes(), time.time())
                except Exception as e:
                    print(f"suivi des pannes : {type(e).__name__} {e}", flush=True)
                time.sleep(PAUSE)
        threading.Thread(target=f, daemon=True).start()
