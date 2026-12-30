"""Ce qu'une personne mal intentionnée essaierait, de dehors ou avec un compte de membre."""
import json
import socket

from essais.faux import MDP
from essais.test_modules import Plus
from essais.test_tout import Cas, Notifications
from pantouflarr import serveur

ADMIN_POST = ("regler", "relancer", "place", "famille", "demande")


class Dehors(Cas):
    def brut(self, texte, n=65536):
        """Tout ce que le serveur répond à ces octets, sur une seule connexion."""
        with socket.create_connection(("127.0.0.1", self.s.server_port), timeout=1.5) as c:
            c.sendall(texte.encode("latin-1"))
            out = b""
            try:
                while x := c.recv(n):
                    out += x
            except TimeoutError:
                pass
        return out.decode("latin-1")

    def test_requete_cachee(self):
        """Une requête glissée dans le corps d'une autre serait prise pour celle de la personne suivante, derrière un proxy qui garde ses connexions."""
        cachee = "GET /pas-la HTTP/1.1\r\nHost: x\r\n\r\n"
        for tete in ("GET /healthz", "HEAD /healthz", "GET /api/etat"):
            for corps in (f"Content-Length: {len(cachee)}\r\n\r\n{cachee}", f"Transfer-Encoding: chunked\r\n\r\n{len(cachee):x}\r\n{cachee}\r\n0\r\n\r\n"):
                r = self.brut(f"{tete} HTTP/1.1\r\nHost: x\r\n{corps}")
                self.assertEqual(r.count("HTTP/1.1 "), 1, (tete, r[-400:]))
        for n in ("\xb2", "-1", "+5", "1_0", "5, 5"):
            r = self.brut(f"POST /api/connexion HTTP/1.1\r\nHost: x\r\nContent-Length: {n}\r\n\r\n{cachee}")
            self.assertEqual(r.count("HTTP/1.1 "), 1, (n, r[-400:]))
            self.assertIn(" 413 ", r.split("\r\n")[0], n)
        r = self.brut(f"POST /api/connexion HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\nContent-Length: 60\r\n\r\n{{}}{cachee}")
        self.assertEqual(r.count("HTTP/1.1 "), 1, r[-400:])

    def test_autre_site(self):
        """Un formulaire d'un autre site ne peut envoyer que du texte sans demander la permission au navigateur."""
        chef = self.entrer("admin")
        for t in ("text/plain", "text/plain; application/json", "text/plain;x=application/json", "application/x-www-form-urlencoded", "", "application/jsonp"):
            self.assertEqual(self.req("/api/sortir", {}, chef, {"Content-Type": t})[0], 403, t)
        for d in ("cross-site", "same-site", "none"):
            self.assertEqual(self.req("/api/sortir", {}, chef, {"Sec-Fetch-Site": d})[0], 403, d)
        self.assertEqual(self.req("/api/etat", qui=chef)[0], 200)
        self.assertEqual(self.req("/api/sortir", {}, chef, {"Content-Type": "Application/JSON; charset=utf-8"})[0], 200)

    def test_sans_compte(self):
        for p in sorted(serveur.MEMBRE_GET | {"/api/inconnu", "/icone/jellyfin", "/affiche/" + "0" * 32}):
            if p.startswith("/api/") or p.count("/") > 1:
                self.assertEqual(self.req(p)[0], 401, p)
        for p in sorted(serveur.MEMBRE_POST | {"/api/" + x for x in ADMIN_POST} | {"/api/inconnu", "/api/ext/x/y"}):
            for qui in (None, "", "x" * 43, "' OR 1=1 --"):
                self.assertEqual(self.req(p, {}, qui)[0], 401, p)

    def test_chemins(self):
        for p in ("/../reglages.py", "/%2e%2e/reglages.py", "/polices/../../reglages.py", "//etc/passwd", "/ext/../page.js", "/serveur.py", "/reglages.toml", "/donnees/pantouflarr.sqlite"):
            self.assertEqual(self.req(p)[0], 404, p)

    def test_corps_tordus(self):
        for c in ("[" * 4900, "null", "[]", '"x"', "{", "9" * 4900):
            r = self.brut(f"POST /api/connexion HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: {len(c)}\r\nConnection: close\r\n\r\n{c}")
            self.assertIn(" 400 ", r.split("\r\n")[0], c[:5])

    def test_en_tetes(self):
        for p in ("/", "/app.js", "/api/etat", "/rien"):
            self.req(p)
            self.assertEqual(self.entetes["X-Content-Type-Options"], "nosniff")
            self.assertIn("script-src 'self';", self.entetes["Content-Security-Policy"])
            self.assertIn("frame-ancestors 'none'", self.entetes["Content-Security-Policy"])
            self.assertNotIn("unsafe", self.entetes["Content-Security-Policy"])

    def test_essais_par_adresse(self):
        """Quelqu'un qui essaie des mots de passe ne ferme la porte qu'à lui-même."""
        de = lambda ip: {"X-Forwarded-For": ip}
        essai = lambda nom, mdp, ip: self.req("/api/connexion", {"nom": nom, "mdp": mdp}, None, de(ip))
        for i in range(70):
            essai(f"inconnu{i}", "faux", "203.0.113.9")
        self.assertIn("Trop d'essais", essai("Léo", MDP, "203.0.113.9")[1]["erreur"])
        self.assertEqual(essai("Léo", MDP, "198.51.100.7")[0], 200)
        for _ in range(14):
            essai("Camille", "faux", "203.0.113.10")
        self.assertIn("Trop d'essais", essai("Camille", MDP, "203.0.113.10")[1]["erreur"])
        self.assertEqual(essai("Camille", MDP, "198.51.100.7")[0], 200)
        # changer d'adresse à chaque essai, ou en inventer une devant la vraie, n'ouvre pas la porte
        self.a.echecs.clear()
        for i in range(60):
            essai("Léo", "faux", f"192.0.2.{i}")
        self.assertIn("Trop d'essais", essai("Léo", MDP, "192.0.2.200")[1]["erreur"])
        self.a.echecs.clear()
        for i in range(12):
            essai("Léo", "faux", f"10.0.0.{i}, 203.0.113.11")
        self.assertIn("Trop d'essais", essai("Léo", MDP, "10.0.0.99, 203.0.113.11")[1]["erreur"])
        self.a.echecs.clear()
        for i in range(12):
            essai("Léo", "faux", f"2001:db8:1:2::{i:x}")
        self.assertIn("Trop d'essais", essai("Léo", MDP, "2001:db8:1:2:ffff::1")[1]["erreur"])


class Appareils(Notifications):
    def test_abonnements_sans_fin(self):
        cam = self.entrer("Camille")
        for i in range(12):
            self.assertEqual(self.abonner(cam, i)[0], 200)
        l = [x["point"] for x in self.a.db.tous("SELECT point FROM abonne")]
        self.assertLessEqual(len(l), 3)
        self.assertIn("https://web.push.apple.com/11", l)
        self.abonner(self.entrer("Léo"), 50)
        self.assertEqual(self.a.db.un("SELECT count(*) n FROM abonne WHERE point LIKE '%/50'")["n"], 1)


class Membre(Plus):
    def test_ferme_par_defaut(self):
        cam = self.entrer("Camille")
        for p in ADMIN_POST:
            self.assertEqual(self.req("/api/" + p, {"quoi": "inviter"}, cam)[0], 403, p)
        self.assertEqual(self.req("/api/inconnu", {}, cam)[0], 403)
        d = self.req("/api/etat?blocs=" + ",".join(self.a.blocs), qui=cam)[1]
        self.assertEqual({k for k in d if k in self.a.blocs} - {k for k, v in self.a.blocs.items() if v[2]}, set())
        t = json.dumps(d)
        for secret in (self.m.gens and "cle-jellyfin", "cle-seerr", self.a.r["sonarr_cle"], self.a.r["qbittorrent_mdp"]):
            self.assertNotIn(secret, t)

    def test_livres_fermes(self):
        """Une bibliothèque fermée à quelqu'un l'est aussi pour qui connaît les adresses."""
        cam, chef, leo = self.entrer("Camille"), self.entrer("admin"), self.entrer("Léo")
        i = next(l["id"] for l in self.a.livres.calibre.livres() if self.a.livres.calibre.fichier(l, "EPUB"))
        lire = (f"/epub/{i}", f"/couverture/{i}", "/api/livres?q=le", f"/api/livre?b={i}", f"/api/livre/avis?b={i}")
        poster = (("/api/livre/demander", {"b": str(i), "langue": "fr"}), ("/api/livre/envoyer", {"b": str(i)}), ("/api/livre/demande", {"id": 1, "quoi": "reessayer"}), ("/api/kindle", {"mail": "x@kindle.com"}))
        self.assertEqual(self.req(lire[0], qui=cam)[0], 200)
        self.a.livres.ouvert = lambda moi: moi["admin"] or moi["nom"] == "Léo"
        for p in lire:
            self.assertEqual(self.req(p, qui=cam)[0], 403, p)
        for p, d in poster:
            self.assertEqual(self.req(p, d, cam)[0], 403, p)
        self.assertNotIn("livres", self.req("/api/etat?blocs=livres", qui=cam)[1])
        for qui in (chef, leo):
            self.assertEqual(self.req(lire[0], qui=qui)[0], 200)
            self.assertIn("livres", self.req("/api/etat?blocs=livres", qui=qui)[1])

    def test_demande_d_un_autre(self):
        cam, leo = self.entrer("Camille"), self.entrer("Léo")
        self.a.db.ecrire("INSERT INTO livre_demande(id,qui,nom,item,langue,etat,creee,change) VALUES(900,?,'Léo','a1','fr','introuvable',1,1)", self.a.db.un("SELECT jf FROM session WHERE nom='Léo'")["jf"])
        for quoi in ("reessayer", "accepter", "refuser", "francais"):
            self.assertEqual(self.req("/api/livre/demande", {"id": 900, "quoi": quoi}, cam)[0], 400)
        self.assertEqual(self.req("/api/livre/demande", {"id": 900, "quoi": "accepter"}, leo)[0], 400)
        self.assertEqual(self.a.db.un("SELECT etat FROM livre_demande WHERE id=900")["etat"], "introuvable")


del Cas, Plus, Notifications  # sinon leurs propres essais repasseraient ici
