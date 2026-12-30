"""python3 -m unittest : toute l'app, de l'adresse web jusqu'aux faux services."""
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

from essais.faux import MDP, Monde, ident, reglages
from pantouflarr import arrivees, langue, notifs, serveur
from pantouflarr import reglages as r


class Cas(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        sortie = contextlib.redirect_stdout(io.StringIO())  # les journaux de l'app
        self.journal = sortie.__enter__()
        self.addCleanup(sortie.__exit__, None, None, None)
        self.m = Monde()
        self.a = serveur.Application(reglages(self.m, d.name))
        self.addCleanup(self.a.db.c.close)
        self.s = serveur.Serveur(self.a)
        threading.Thread(target=self.s.serve_forever, args=(.02,), daemon=True).start()
        for x in (self.s, self.m.jf, self.m.seerr):
            self.addCleanup(x.server_close)
            self.addCleanup(x.shutdown)

    def req(self, chemin, corps=None, qui=None, entetes=None):
        c = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=20)
        h = {"Content-Type": "application/json", **({"Cookie": "pantouflarr=" + qui} if qui else {}), **(entetes or {})}
        c.request("GET" if corps is None else "POST", chemin, None if corps is None else json.dumps(corps), h)
        x = c.getresponse()
        self.entetes, b = x.headers, x.read()
        c.close()
        return x.status, json.loads(b) if x.headers.get_content_type() == "application/json" and b else b

    def entrer(self, nom, mdp=MDP):
        st, d = self.req("/api/connexion", {"nom": nom, "mdp": mdp})
        self.assertEqual(st, 200, d)
        return self.entetes["Set-Cookie"].split(";")[0].partition("=")[2]


class Connexion(Cas):
    def test_connexion(self):
        for nom, mdp in (("Camille", "faux"), ("Camille", ""), ("personne", MDP), ("", MDP), ("", "")):
            self.assertEqual(self.req("/api/connexion", {"nom": nom, "mdp": mdp})[0], 400, (nom, mdp))
        self.assertEqual(self.req("/api/etat")[0], 401)
        leo, chef = self.entrer("leo"), self.entrer("ADMIN")  # sans accent ni majuscule
        self.assertEqual(self.req("/api/etat", qui=leo)[1]["moi"], {"nom": "Léo", "admin": False, "suivi": {"letterboxd": False, "refract": False, "rappel": True}})
        self.assertEqual(self.req("/api/etat", qui=chef)[1]["moi"]["admin"], True)

    def test_cookie(self):
        self.entrer("Camille")
        self.assertIn("HttpOnly; SameSite=Lax", self.entetes["Set-Cookie"])
        self.assertNotIn("Secure", self.entetes["Set-Cookie"])
        self.a.r.update(https=True, chemin="/app/")
        self.entrer("Camille")
        self.assertIn("Path=/app/;", self.entetes["Set-Cookie"])
        self.assertIn("Secure", self.entetes["Set-Cookie"])

    def test_trop_d_essais(self):
        for _ in range(12):
            self.req("/api/connexion", {"nom": "Camille", "mdp": "faux"})
        self.assertIn("Trop d'essais", self.req("/api/connexion", {"nom": "Camille", "mdp": MDP})[1]["erreur"])
        self.entrer("Léo")  # les autres ne sont pas bloqués

    def test_compte_ferme_et_droits_retires(self):
        cam, chef = self.entrer("Camille"), self.entrer("admin")
        self.m.gens[ident(1)]["Policy"]["IsAdministrator"] = False
        self.a.famille.vus.clear()
        self.assertEqual(self.req("/api/etat?blocs=famille", qui=chef)[1]["moi"]["admin"], False)
        self.m.gens[ident(2)]["Policy"]["IsDisabled"] = True
        self.a.famille.vus.clear()
        self.assertEqual(self.req("/api/etat", qui=cam)[0], 401)

    def test_sortir(self):
        cam = self.entrer("Camille")
        self.assertEqual(self.req("/api/sortir", {}, cam)[0], 200)
        self.assertEqual(self.req("/api/etat", qui=cam)[0], 401)
        self.assertFalse(self.m.jetons)

    def test_mot_de_passe(self):
        cam, autre = self.entrer("Camille"), self.entrer("Camille")
        for actuel, nouveau in (("faux", "tout-nouveau"), (MDP, "court"), (MDP, MDP), (MDP, None)):
            self.assertEqual(self.req("/api/mdp", {"actuel": actuel, "nouveau": nouveau}, cam)[0], 400)
        self.assertEqual(self.req("/api/mdp", {"actuel": MDP, "nouveau": "tout-nouveau"}, cam)[0], 200)
        self.a.famille.vus.clear()
        self.assertEqual((self.req("/api/etat", qui=cam)[0], self.req("/api/etat", qui=autre)[0]), (200, 401))
        self.assertEqual(self.req("/api/mdp", {"actuel": MDP, "nouveau": "tout-nouveau"}, self.entrer("admin"))[0], 400)


class Droits(Cas):
    def test_membre(self):
        """Un membre n'atteint rien de l'administration, et ne voit que ce qui le concerne."""
        cam = self.entrer("Camille")
        for p in ("/api/famille", "/api/demande", "/api/nimporte"):
            self.assertEqual((self.req(p, {"id": 1, "quoi": "supprimer"}, cam)[0], self.req(p, {})[0]), (403, 401), p)
        self.assertEqual(self.req("/api/nimporte", qui=cam)[0], 403)
        d = self.req("/api/etat?blocs=arrives,demandes,regarde,famille", qui=cam)[1]
        self.assertEqual(set(d), {"arrives", "demandes", "moi", "liens", "modules"})
        self.assertEqual({x["qui"] for x in d["demandes"]}, {"Camille"})
        self.assertEqual({x["etat"] for x in d["demandes"]}, {"En attente d'accord", "Arrivé"})
        self.assertNotIn("Soirée réservée", [x["titre"] for x in d["arrives"]])
        f = self.req("/api/fiche?genre=movie&id=2", qui=cam)[1]  # demandé par Léo
        self.assertEqual((f["demandes"], f["vus"], f["demande"]), ([], [], True))
        f = self.req("/api/fiche?genre=movie&id=3", qui=cam)[1]
        self.assertEqual((f["present"], f["ferme"], f["item"], f["fichier"]), (True, True, None, None))
        f = self.req("/api/fiche?genre=movie&id=1", qui=cam)[1]
        self.assertEqual([v["nom"] for v in f["vus"]], ["Camille"])
        self.assertNotIn("ferme", f)

    def test_administrateur(self):
        chef = self.entrer("admin")
        self.m.lectures = [{"UserName": "Camille", "LastActivityDate": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "NowPlayingItem": {"Id": ident(101), "Type": "Movie", "Name": "x"}}]
        d = self.req("/api/etat", qui=chef)[1]
        self.assertEqual([(x["qui"], x["titre"]) for x in d["regarde"]], [("Camille", "Le Grand Voyage")])
        self.assertEqual([x["titre"] for x in d["arrives"]], ["Le Grand Voyage", "Soirée réservée", "Les Marées"])
        self.assertEqual(d["arrives"][2]["detail"], "Épisodes 1 à 3")
        self.assertEqual(len(d["demandes"]), 3)
        f = self.req("/api/fiche?genre=movie&id=1", qui=chef)[1]
        self.assertEqual({v["nom"]: v["etat"] for v in f["vus"]}, {"admin": "non", "Camille": "vu", "Léo": "non"})

    def test_requetes_refusees(self):
        chef = self.entrer("admin")
        self.assertEqual(self.req("/api/famille", {"quoi": "inviter"}, chef, {"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.req("/api/famille", {"quoi": "inviter"}, chef, {"Content-Type": "text/plain"})[0], 403)
        self.assertEqual(self.req("/api/famille", {"x": "y" * 6000}, chef)[0], 413)
        self.assertEqual(self.req("/api/famille", [1], chef)[0], 400)

    def test_fichiers(self):
        for p, code in (("/", 200), ("/app.js?v=1", 200), ("/polices/geist-latin.woff2", 200), ("/pantouflarr.webmanifest", 200), ("/../serveur.py", 404), ("/polices/../../serveur.py", 404), ("/%2e%2e/serveur.py", 404), ("/polices/", 404), ("/absent.js", 404)):
            self.assertEqual(self.req(p)[0], code, p)
        self.assertIn("frame-ancestors 'none'", self.req("/") and self.entetes["Content-Security-Policy"])

    def test_affiche(self):
        self.assertEqual(self.req(f"/affiche/{ident(101)}")[0], 401)
        cam = self.entrer("Camille")
        st, b = self.req(f"/affiche/{ident(101)}", qui=cam)
        self.assertEqual((st, b[:4], self.entetes["Content-Type"]), (200, b"\x89PNG", "image/png"))
        self.assertEqual((self.req(f"/affiche/{ident(5000)}", qui=cam)[0], self.req("/affiche/../Users", qui=cam)[0]), (404, 404))


class Demandes(Cas):
    def test_chercher(self):
        cam = self.entrer("Camille")
        self.assertEqual([(x["titre"], x["etat"]) for x in self.req("/api/chercher?genre=movie&q=voyage", qui=cam)[1]["titres"]], [("Le Grand Voyage", "la")])
        self.assertEqual(self.req("/api/chercher?genre=movie&q=x", qui=cam)[1]["titres"], [])
        self.assertEqual(self.req("/api/chercher?genre=personne&q=voyage", qui=cam)[0], 400)
        self.assertEqual(self.req("/api/fiche?genre=movie&id=999", qui=cam)[1]["erreur"], "Ce titre est introuvable.")
        self.assertEqual(self.req("/api/notes?genre=movie&id=1", qui=cam)[1], {"imdb": 7.6, "critiques": 91, "public": 84, "plus": [], "noter": {"vers": None, "note": None}})

    def test_saisons(self):
        f = self.req("/api/fiche?genre=tv&id=10", qui=self.entrer("Camille"))[1]
        self.assertEqual([(s["n"], s["etat"]) for s in f["saisons"]], [(1, "la"), (2, "demandee"), (3, "absente")])

    def test_demander(self):
        """Chacun demande en son nom, avec ses droits à lui."""
        cam, chef = self.entrer("Camille"), self.entrer("admin")
        self.m.demandes.clear()
        self.assertEqual(self.req("/api/demander", {"genre": "movie", "id": 2}, cam)[1], {"ok": True, "attente": True})
        self.assertEqual((self.m.demandes[-1]["requestedBy"]["displayName"], self.m.seerr.recus[-1][4]), ("Camille", "2"))
        self.assertIn("déjà demandé", self.req("/api/demander", {"genre": "movie", "id": 2}, chef)[1]["erreur"])
        self.assertEqual(self.req("/api/demander", {"genre": "tv", "id": 10, "saisons": [3]}, chef)[1]["attente"], False)
        self.assertIn("Rien de nouveau", self.req("/api/demander", {"genre": "tv", "id": 10, "saisons": [3]}, cam)[1]["erreur"])
        for d in ({"genre": "tv", "id": 10}, {"genre": "movie", "id": 1, "saisons": [1]}, {"genre": "tv", "id": 10, "saisons": ["1"]}, {"genre": "x", "id": 1}, {"genre": "movie", "id": "1/../2"}):
            self.assertEqual(self.req("/api/demander", d, cam)[0], 400, d)
        self.m.seerr_gens[3]["permissions"] = 0
        self.assertIn("pas le droit", self.req("/api/demander", {"genre": "movie", "id": 1}, self.entrer("Léo"))[1]["erreur"])

    def test_sans_compte_seerr(self):
        del self.m.seerr_gens[2]
        cam = self.entrer("Camille")
        self.assertIn("pas encore relié", self.req("/api/demander", {"genre": "movie", "id": 2}, cam)[1]["erreur"])
        self.assertEqual(self.req("/api/etat?blocs=demandes", qui=cam)[1]["demandes"], [])

    def test_approuver(self):
        chef = self.entrer("admin")
        d = self.req("/api/demande", {"id": 1, "reponse": "approve"}, chef)[1]["demandes"]
        self.assertEqual({x["id"]: x["etat"] for x in d}[1], "En recherche")
        self.assertIn("déjà reçu", self.req("/api/demande", {"id": 1, "reponse": "decline"}, chef)[1]["erreur"])
        self.assertEqual(self.req("/api/demande", {"id": 2, "reponse": "../x"}, chef)[0], 404)

    def test_pannes(self):
        """Un service arrêté ne vide que son bloc, et la session continue."""
        cam = self.entrer("Camille")
        self.m.seerr.coupe = True
        d = self.req("/api/etat", qui=cam)[1]
        self.assertIsNone(d["demandes"])
        self.assertTrue(d["arrives"])
        self.assertEqual(self.req("/api/chercher?genre=movie&q=voyage", qui=cam)[0], 502)
        self.m.seerr.coupe, self.m.jf.coupe = False, True
        self.a.cache.clear()
        self.a.famille.vus.clear()
        d = self.req("/api/etat", qui=cam)[1]
        self.assertIsNone(d["arrives"])
        self.assertTrue(d["demandes"])


class Famille(Cas):
    def test_invitation(self):
        chef = self.entrer("admin")
        code = self.req("/api/famille", {"quoi": "inviter", "auto": False}, chef)[1]["code"]
        self.assertEqual((self.req("/api/invitation", {"code": f"{code[:4]}-{code[4:].lower()}"})[0], self.req("/api/invitation", {"code": "AAAA"})[0]), (200, 400))
        for nom, mdp in (("Léo", "assez-long"), ("leo", "assez-long"), ("ADMIN", "assez-long"), ("<b>", "assez-long"), ("", "assez-long"), ("Zoé", "court"), ("Zoé", None)):
            self.assertEqual(self.req("/api/inscription", {"code": code, "nom": nom, "mdp": mdp})[0], 400, nom)
        res = []
        fils = [threading.Thread(target=lambda n=n: res.append(self.a.famille.inscrire(code, n, "assez-long"))) for n in ("Zoé", "Max", "Tom")]
        threading.excepthook, avant = lambda x: None, threading.excepthook
        [f.start() for f in fils], [f.join() for f in fils]
        threading.excepthook = avant
        self.assertEqual((len(res), len(self.m.gens)), (1, 4))  # trois personnes, un seul code
        self.assertEqual(self.m.seerr_gens[4]["permissions"], 32)
        self.assertEqual(self.req("/api/etat", qui=self.entrer(res[0], "assez-long"))[1]["moi"]["admin"], False)

    def test_inscription_ouvre_la_session(self):
        code = self.a.famille.inviter(True)
        self.assertEqual(self.req("/api/inscription", {"code": code, "nom": " Zoé  B ", "mdp": "assez-long"})[0], 200)
        self.assertEqual(self.req("/api/etat", qui=self.entetes["Set-Cookie"].split(";")[0].partition("=")[2])[1]["moi"]["nom"], "Zoé B")
        self.assertEqual(self.m.seerr_gens[4]["permissions"], 32 | 128)

    def test_code_rendu_si_jellyfin_refuse(self):
        code = self.a.famille.inviter(True)
        self.m.jf.coupe = True
        self.assertNotEqual(self.req("/api/inscription", {"code": code, "nom": "Zoé", "mdp": "assez-long"})[0], 200)
        self.m.jf.coupe = False
        self.assertEqual(self.req("/api/inscription", {"code": code, "nom": "Zoé", "mdp": "assez-long"})[0], 200)

    def test_code_expire_ou_annule(self):
        chef, code = self.entrer("admin"), self.a.famille.inviter(True)
        self.a.db.ecrire("UPDATE invitation SET fin=1")
        self.assertEqual(self.req("/api/invitation", {"code": code})[0], 400)
        code = self.a.famille.inviter(True)
        self.assertEqual(self.req("/api/famille", {"quoi": "annuler", "code": code}, chef)[1]["famille"]["invitations"], [])
        self.assertEqual(self.req("/api/invitation", {"code": code})[0], 400)

    def test_gestion(self):
        chef, cam = self.entrer("admin"), self.entrer("Camille")
        for quoi in ("supprimer", "mdp", "auto"):  # jamais un administrateur
            self.assertEqual(self.req("/api/famille", {"quoi": quoi, "id": ident(1), "mdp": "assez-long"}, chef)[0], 400)
        self.assertEqual(len(self.m.gens), 3)
        d = self.req("/api/famille", {"quoi": "auto", "id": ident(2), "on": True}, chef)[1]["famille"]
        self.assertEqual({m["nom"]: m["auto"] for m in d["membres"]}, {"admin": True, "Camille": True, "Léo": False})
        self.req("/api/famille", {"quoi": "mdp", "id": ident(2), "mdp": "change-par-chef"}, chef)
        self.assertEqual(self.req("/api/etat", qui=cam)[0], 401)
        cam = self.entrer("Camille", "change-par-chef")
        self.assertEqual(self.req("/api/famille", {"quoi": "supprimer", "id": ident(2)}, chef)[0], 200)
        self.assertEqual((self.req("/api/etat", qui=cam)[0], ident(2) in self.m.gens, 2 in self.m.seerr_gens), (401, False, False))

    def test_pas_de_suppression_a_moitie(self):
        self.m.seerr.coupe = True
        self.assertNotEqual(self.req("/api/famille", {"quoi": "supprimer", "id": ident(2)}, self.entrer("admin"))[0], 200)
        self.assertIn(ident(2), self.m.gens)


class Notifications(Cas):
    def abonner(self, qui, n, demandes=None):
        b = lambda x: base64.urlsafe_b64encode(x).rstrip(b"=").decode()
        a = {"endpoint": f"https://web.push.apple.com/{n}", "keys": {"p256dh": b(notifs.brut(ec.generate_private_key(ec.SECP256R1()).public_key())), "auth": b(os.urandom(16))}}
        return self.req("/api/notifs", {"abonnement": a, "demandes": demandes}, qui)

    def test_abonnement(self):
        cam = self.entrer("Camille")
        self.assertEqual(self.abonner(cam, 1, "toutes")[1]["demandes"], "miennes")  # réservé aux administrateurs
        self.assertEqual(self.abonner(self.entrer("admin"), 2, "toutes")[1]["demandes"], "toutes")
        for p in ("https://example.org/x", "http://web.push.apple.com/x", "https://web.push.apple.com@example.org/x"):
            self.assertEqual(self.req("/api/notifs", {"abonnement": {"endpoint": p, "keys": {"p256dh": "x", "auth": "x"}}}, cam)[0], 400, p)

    def test_arrivee(self):
        """Une saison demandée arrive : une seule notification, à la bonne personne."""
        partis = []
        self.a.notifs.poster = lambda a, corps, sujet: partis.append((a["point"][-1], json.loads(corps)))
        self.abonner(self.entrer("Camille"), 1), self.abonner(self.entrer("Léo"), 2), self.abonner(self.entrer("admin"), 3, "toutes")
        self.m.demandes[0].update(status=2, seasons=[{"seasonNumber": 1}])
        t, x = time.time(), self.a.arrivees
        x.passer(t)
        self.m.episodes += [4]
        x.passer(t + 60)
        self.m.episodes += [5]
        x.passer(t + 120)
        self.assertEqual(partis, [])  # la suite arrive peut-être encore
        x.passer(t + 120 + arrivees.CALME)
        x.passer(t + 900)
        self.assertEqual(sorted((p, c["titre"], c["texte"], c["lien"]) for p, c in partis), [
            ("1", "Les Marées", "Saison 1 : les épisodes 4 et 5 sont arrivés.", "#fiche/tv/10/1"), ("3", "Les Marées", "Saison 1 : les épisodes 4 et 5 sont arrivés. Demandé par Camille.", "#fiche/tv/10/1")])

    def test_compte_ferme(self):
        self.abonner(self.entrer("Camille"), 1)
        self.a.notifs.poster = lambda *a: self.fail("un compte fermé ne reçoit rien")
        self.m.jetons.clear()
        self.a.famille.vus.clear()
        self.a.notifs.envoyer("t", "x", "s", pour=(2, "Camille"))


class Reglages(unittest.TestCase):
    BONS = '[serveur]\nadresse="https://a.example/films/"\n[jellyfin]\nurl="http://j:8096/"\ncle="abc"\n[seerr]\nurl="http://s:5055"\ncle="d+/="\n'

    def lire(self, texte, **env):
        with tempfile.TemporaryDirectory() as d:
            with open(f"{d}/r.toml", "w") as f:
                f.write(texte)
            return r.lire(f"{d}/r.toml", env), d

    def test_bons(self):
        x, d = self.lire(self.BONS)
        self.assertEqual((x["https"], x["chemin"], x["jellyfin_url"], x["donnees"]), (True, "/films/", "http://j:8096", f"{d}/donnees"))
        x = self.lire(self.BONS, PANTOUFLARR_JELLYFIN_CLE="autre", PANTOUFLARR_AFFICHAGE_INFUSE="oui")[0]
        self.assertEqual((x["jellyfin_cle"], x["affichage_infuse"]), ("autre", True))

    def test_mauvais(self):
        for texte, mot in (("", "il manque"), (self.BONS + "[x]\ny=1", "inconnu"), (self.BONS.replace("cle=", "clef="), "inconnu"), (self.BONS.replace("https://", ""), "adresse complète"),
                           (self.BONS.replace("abc", 'a\\"b'), "inattendu"), (self.BONS + '[affichage]\ninfuse="peut-être"', "true ou false"), ("[", "mal écrit"),
                           (self.BONS.replace("[jellyfin]", 'ecoute="8787"\n[jellyfin]'), "127.0.0.1:8787")):
            with self.assertRaises(r.Erreur) as e:
                self.lire(texte)
            self.assertIn(mot, str(e.exception))

    def test_exemple(self):
        """Les deux exemples se lisent, et proposent les mêmes réglages."""
        noms = []
        self.addCleanup(langue.choisir, "fr")
        for nom in ("reglages.exemple.toml", "reglages.exemple.en.toml"):
            with open(os.path.join(os.path.dirname(__file__), "..", nom), encoding="utf-8") as f:
                texte = f.read()
            self.lire(texte, PANTOUFLARR_JELLYFIN_CLE="a", PANTOUFLARR_SEERR_CLE="b")
            self.assertEqual(langue.code, "en" if ".en." in nom else "fr")
            noms.append({(p, n) for p, d in tomllib.loads(texte).items() for n in d})
        self.assertEqual(*noms)


if __name__ == "__main__":
    unittest.main()
