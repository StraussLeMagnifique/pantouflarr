"""Les services facultatifs, de l'adresse web jusqu'aux faux services."""
import contextlib
import email
import io
import os
import tempfile
import threading
import time

from essais import test_tout
from essais.faux import ident, iso
from essais.faux_plus import GO, MondeComplet, ajouter_livre, complets
from essais.test_tout import Cas
from pantouflarr import catalogue, place, regler, serveur, texte
from pantouflarr import reglages as r
from pantouflarr.services import ACle


class Plus(Cas):
    regles = {}

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        sortie = contextlib.redirect_stdout(io.StringIO())
        self.journal = sortie.__enter__()
        self.addCleanup(sortie.__exit__, None, None, None)
        self.dossier, self.m = d.name, MondeComplet(d.name)
        catalogue._derniers.clear()
        self.a = serveur.Application(complets(self.m, d.name, **self.regles))
        self.addCleanup(self.a.db.c.close)
        self.s = serveur.Serveur(self.a)
        threading.Thread(target=self.s.serve_forever, args=(.02,), daemon=True).start()
        for x in (self.s, *self.m.serveurs):
            self.addCleanup(x.server_close)
            self.addCleanup(x.shutdown)
        self.annonces = []
        self.a.notifs.envoyer = self.a.arrivees.envoyer = lambda titre, texte, sujet, *a, **k: self.annonces.append((titre, texte, k)) or True
        if self.a.suivi:
            self.a.suivi.envoyer = self.a.notifs.envoyer

    def attendre(self, f, quoi="rien"):
        fin = time.time() + 8
        while time.time() < fin:
            if v := f():
                return v
            time.sleep(.03)
        self.fail(f"toujours pas : {quoi}\n{self.journal.getvalue()[-1500:]}")

    def bloc(self, nom, qui):
        self.a.oublier(nom)
        return self.req(f"/api/etat?blocs={nom}", qui=qui)[1].get(nom)


class Sorties(Plus):
    def test_sorties(self):
        l = self.bloc("sorties", self.entrer("admin"))
        self.assertEqual([(x["titre"], x["detail"]) for x in l], [("Les Marées", "Saison 3, épisode 1"), ("Demain la neige", "Sortie numérique")])  # une fois par titre, sans ce qui est déjà là
        self.assertEqual(l[0]["lien"], "#fiche/tv/10")

    def test_membres(self):
        """Léo voit toutes les bibliothèques, pas Camille : elle n'apprend pas ce qui y arrive."""
        self.assertEqual(self.bloc("sorties", self.entrer("Camille")), [])
        self.assertEqual(len(self.bloc("sorties", self.entrer("Léo"))), 2)
        self.m.gens[ident(3)]["Policy"]["MaxParentalRating"] = 10  # une limite d'âge compte aussi
        self.assertEqual(self.bloc("sorties", self.entrer("Léo")), [])

    def test_un_des_deux(self):
        self.m.sonarr.coupe = True
        self.assertEqual(len(self.bloc("sorties", self.entrer("admin"))), 1)
        self.m.radarr.coupe = True
        self.assertIsNone(self.bloc("sorties", self.entrer("admin")))


class Regler(Plus):
    def coince(self, **k):
        return {"id": 5, "downloadId": "ZZ", "title": "Le.Grand.Voyage.2024.MULTi.1080p.WEB", "trackedDownloadState": "importBlocked", "trackedDownloadStatus": "warning", "size": 10, "sizeleft": 0,
                "outputPath": "/t/x", "statusMessages": [{"title": "x", "messages": ["Not an upgrade for existing movie file"]}], **k}

    def lire(self):
        self.a.regler.oublier()
        return self.bloc("regler", self.chef)["liste"]

    def agir(self, cle, quoi):
        st, d = self.req("/api/regler", {"cle": cle, "quoi": quoi}, qui=self.chef)
        self.assertEqual(st, 200, d)
        return self.attendre(lambda: self.a.travaux.faits and not self.a.travaux.encours and self.a.travaux.faits[-1], "l'action")

    def setUp(self):
        super().setUp()
        self.chef = self.entrer("admin")

    def test_rien(self):
        self.assertEqual(self.lire(), [])
        self.assertEqual(self.req("/api/regler", {"cle": "app:Sonarr", "quoi": "autre"}, qui=self.chef)[0], 400)

    def test_service(self):
        self.m.radarr.coupe = True
        self.assertEqual(self.lire(), [])  # un seul raté ne veut rien dire
        l = self.lire()
        self.assertEqual([(x["titre"], x["choix"]) for x in l], [("Radarr", [])])
        self.m.radarr.coupe = False
        self.assertEqual(self.lire(), [])

    def test_tracker(self):
        self.m.en_panne = {1: 2, 2: .1}
        l = self.lire()
        self.assertEqual([x["titre"] for x in l], ["Un tracker"])  # l'autre n'est coupé que depuis deux heures
        self.m.remarche = False
        f = self.agir(l[0]["cle"], "reessayer")
        self.assertFalse(f["ok"])
        self.assertIn("accès refusé", f["texte"])
        self.m.remarche = True
        self.assertEqual(self.agir(l[0]["cle"], "reessayer")["texte"], "Un tracker remarche")
        self.assertTrue(any(p == "/api/v3/indexer/test" for _, p, *_ in self.m.sonarr.recus))  # Sonarr le retrouve aussi
        self.assertEqual(self.lire(), [])

    def test_pas_mieux(self):
        self.m.file["Radarr"] = [self.coince()]
        x = self.lire()[0]
        self.assertEqual((x["titre"], x["raison"], [c["quoi"] for c in x["choix"]]), ("Le Grand Voyage", "Pas mieux que la version déjà là", ["laisser", "importer"]))
        self.agir(x["cle"], "laisser")
        q = [q for m, p, q, *_ in self.m.radarr.recus if m == "DELETE"][0]
        self.assertEqual((q["removeFromClient"], q["blocklist"]), ("false", "false"))  # les fichiers et le partage restent
        self.assertEqual(self.lire(), [])

    def test_importer(self):
        self.m.file["Radarr"] = [self.coince(statusMessages=[{"messages": ["Movie title mismatch"]}])]
        x = self.lire()[0]
        self.assertEqual(x["choix"][0]["quoi"], "importer")
        self.assertIn("n'est pas reconnu", self.agir(x["cle"], "importer")["texte"])
        self.m.importes["ZZ"] = [{"path": "/t/x/film.mkv", "quality": {}, "languages": [], "movie": {"id": 1001}}]
        x = self.lire()[0]
        self.assertTrue(self.agir(x["cle"], "importer")["ok"])
        self.assertEqual((self.m.commandes[0]["importMode"], self.m.commandes[0]["files"][0]["movieId"]), ("copy", 1001))

    def test_autre_version(self):
        self.m.file["Sonarr"] = [self.coince(id=n, title="Les.Marees.S02.FRENCH", sizeleft=5, errorMessage="The download is stalled with no connections", statusMessages=[]) for n in (7, 8)]
        l = self.lire()
        self.assertEqual([(x["titre"], x["raison"]) for x in l], [("Les Marees, saison 2", "Le téléchargement n'avance pas")])  # une saison compte pour un
        self.agir(l[0]["cle"], "autre")
        d = [q for m, p, q, *_ in self.m.sonarr.recus if m == "DELETE"]
        self.assertEqual([(q["removeFromClient"], q["blocklist"], q["skipRedownload"]) for q in d], [("true", "true", "false")] * 2)

    def test_alertes(self):
        self.a.jellyfin("GET", "/Users")
        p = lambda cle, titre: {"cle": cle, "titre": titre, "raison": "Ne répond plus"}
        t, tout = time.time(), {"app:Sonarr", "app:Radarr", "tracker", "file:Sonarr"}
        n = self.a.notifs
        n.suivre([p("app:Radarr", "Radarr")], tout - {"app:Radarr"}, t)
        self.assertEqual(self.annonces, [])
        n.suivre([p("app:Radarr", "Radarr")], tout - {"app:Radarr"}, t + 301)
        self.assertEqual([a[0] for a in self.annonces], ["Radarr en panne"])
        self.assertTrue(self.annonces[0][2]["admins"])
        n.suivre([], tout - {"app:Radarr"}, t + 400)  # état inconnu : on ne dit rien
        self.assertEqual(len(self.annonces), 1)
        n.suivre([], tout, t + 500)
        self.assertEqual(self.annonces[-1][0], "Radarr remarche")
        n.suivre([p(f"tracker:{i}", f"T{i}") for i in range(5)], tout, t + 600)
        self.assertEqual(self.annonces[-1][0], "5 problèmes sur le serveur")

    def test_destinataires(self):
        """Une panne ne va qu'aux administrateurs, un titre à noter qu'à la personne."""
        del self.a.notifs.envoyer  # le vrai, sauf le dernier pas vers le téléphone
        partis = []
        self.a.notifs.poster = lambda a, corps, sujet: partis.append(a["point"][-1])
        for i, n in enumerate(("admin", "Camille", "Léo"), 1):
            self.assertEqual(test_tout.Notifications.abonner(self, self.entrer(n), i)[0], 200)
        self.a.notifs.suivre([{"cle": "tracker:1", "titre": "Un tracker", "raison": "En panne"}], {"tracker"}, time.time())
        self.assertEqual(partis, ["1"])
        self.a.notifs.envoyer("Les Marées", "À noter", "vu", jf=ident(2))
        self.assertEqual(partis, ["1", "2"])

    def test_propre(self):
        for a, b in (("New.Girl.S02.Multi.WEBRip", "New Girl, saison 2"), ("[X] Un.Film.2019.1080p", "Un Film"), ("1917.2019.MULTi", "1917"), ("Serie.S01E04.FRENCH", "Serie, saison 1, épisode 4")):
            self.assertEqual(regler.propre(a), b)


class Place(Plus):
    def setUp(self):
        super().setUp()
        self.chef = self.entrer("admin")

    def lire(self):
        self.a.place.oublier()
        return self.bloc("place", self.chef)

    def noms(self):
        return {x["nom"]: x["pour"] for x in self.lire()["liste"]}

    def test_liste(self):
        p = self.lire()
        # ni le favori (22), ni le partage trop récent (23), ni le diptyque lié à un film récent (24), ni ce qui vient d'être vu
        self.assertEqual({x["nom"]: x["pour"] for x in p["liste"]}, {"movie/20": "jamais", "movie/21": "vu", "tv/30/1 tv/30/2": "jamais"})
        self.assertEqual(p["disque"], {"pris": 750 * GO, "total": 1000 * GO})  # le disque de la bibliothèque, pas celui du système
        vallee = next(x for x in p["liste"] if x["nom"].startswith("tv"))
        self.assertEqual((vallee["taille"], vallee["saisons"]), (18 * GO, 2))
        self.assertFalse([k for x in p["liste"] for k in x if k[0] == "_"])
        self.assertEqual(self.req("/api/etat?blocs=place", qui=self.entrer("Camille"))[1].get("place"), None)

    def test_doute(self):
        """Un film que Jellyfin ne connaît pas, une série suivie, un service muet : rien n'est proposé."""
        self.m.AGES = {k: v for k, v in self.m.AGES.items() if k != 20}
        self.m.vues[3, ident(1301)] = {"Played": True, "LastPlayedDate": iso(5)}
        self.assertEqual(self.noms(), {"movie/21": "vu"})
        self.m.qbit.coupe = True
        self.assertIsNone(self.lire())

    def test_torrent_oublie(self):
        """Radarr ne sait plus d'où vient le film : proposé seulement si son fichier n'est lié à rien d'autre."""
        f = self.dossier + "/film.mkv"
        open(f, "w").close()
        self.m.histoire = [x for x in self.m.histoire if x[1] != 20]
        self.assertNotIn("movie/20", self.noms())  # fichier hors de portée, aucun historique
        self.m.films[20]["movieFile"] = {"path": f}
        self.assertIn("movie/20", self.noms())
        os.link(f, f + ".partage")
        self.assertNotIn("movie/20", self.noms())

    def test_torrent_trop_gros(self):
        self.m.torrents["a" * 40]["size"] = 12 * GO
        self.assertIn("movie/20", self.noms())
        self.m.torrents["a" * 40]["size"] = 30 * GO
        self.assertNotIn("movie/20", self.noms())

    def test_en_vrac(self):
        """Deux torrents sans dossier à eux ont la même adresse : aucun n'est proposé, et l'un n'emporte pas l'autre."""
        for h in "ab":
            self.m.torrents[h * 40]["content_path"] = "/t/"
        self.assertEqual(set(self.noms()), {"tv/30/1 tv/30/2"})

    def test_partage_ailleurs(self):
        """Le même fichier sur un autre tracker, où le partage n'est pas fini : le titre reste."""
        self.m.torrents["f" * 40]["seeding_time"] = 86400
        self.assertNotIn("movie/20", self.noms())

    def supprimer(self, *noms):
        st, d = self.req("/api/place", {"noms": list(noms)}, qui=self.chef)
        self.assertEqual(st, 200, d)
        return self.attendre(lambda: self.a.travaux.faits and not self.a.travaux.encours and self.a.travaux.faits[-1], "la suppression")

    def test_film(self):
        f = self.supprimer("movie/20", "movie/22", "movie/999")  # le favori et l'inconnu sont ignorés
        self.assertEqual(f["texte"], "1 titre supprimé, 10,0 Go, 2 en échec")
        self.assertNotIn(20, self.m.films)
        self.assertIn(22, self.m.films)
        self.assertEqual(sorted(k[0] for k in self.m.torrents), ["b", "c", "d", "e"])  # les deux partages du même fichier

    def test_saisons(self):
        self.assertTrue(self.supprimer("tv/30/1 tv/30/2")["ok"])
        self.assertEqual((self.m.saisons, self.m.surveille), ({1: [], 2: []}, {1: False, 2: False}))
        self.assertNotIn("e" * 40, self.m.torrents)

    def test_change_entre_temps(self):
        self.lire()
        self.m.vues[3, ident(120)] = {"PlaybackPositionTicks": 5, "LastPlayedDate": iso(0)}  # quelqu'un vient de le lancer
        f = self.supprimer("movie/20")
        self.assertFalse(f["ok"])
        self.assertIn(20, self.m.films)
        self.assertIn("a" * 40, self.m.torrents)

    def test_radarr_refuse(self):
        """Radarr en panne au moment de supprimer : les torrents restent."""
        x = next(x for x in self.a.place.lire()["liste"] if x["nom"] == "movie/20")
        self.m.radarr.coupe = True
        with self.assertRaises(OSError):
            self.a.place.effacer(x)
        self.assertIn("a" * 40, self.m.torrents)

    def test_mauvaise_demande(self):
        for d in ({}, {"noms": []}, {"noms": "movie/20"}, {"noms": [1]}, {"noms": ["x"] * 51}):
            self.assertEqual(self.req("/api/place", d, qui=self.chef)[0], 400, d)
        self.assertEqual(self.req("/api/place", {"noms": ["movie/20"]}, qui=self.entrer("Camille"))[0], 403)

    def test_raison(self):
        t, j = time.time(), 86400
        for vues, age, attendu in (([], 100, "jamais"), ([], 10, None), ([(True, False, t - 70 * j)], 100, "vu"), ([(True, False, t - 5 * j)], 100, None),
                                   ([(False, True, t - 95 * j)], 100, "laisse"), ([(False, True, t - 70 * j)], 100, None), ([(True, False, t - 95 * j), (False, True, t - 95 * j)], 100, "laisse")):
            self.assertEqual(place.raison(vues, t, age), attendu, (vues, age))

    def test_projection(self):
        jour = lambda n: time.strftime("%Y-%m-%d", time.localtime(time.time() - n * 86400))
        self.assertEqual(place.projeter([(jour(1), 5), (jour(0), 6)], 100), ("court", None))
        self.assertEqual(place.projeter([(jour(n), 50) for n in (2, 1, 0)], 100), ("stable", None))
        etat, d = place.projeter([(jour(n), 90 - n) for n in (3, 2, 1, 0)], 100)
        self.assertEqual((etat, d), ("pousse", jour(-10)))


class SansQbit(Plus):
    regles = {"PANTOUFLARR_QBITTORRENT_URL": "", "PANTOUFLARR_RADARR_URL": "", "PANTOUFLARR_RADARR_CLE": ""}

    def test_sonarr_seul(self):
        chef = self.entrer("admin")
        self.assertEqual({x["nom"] for x in self.bloc("place", chef)["liste"]}, {"tv/30/1", "tv/30/2"})  # sans torrents, chaque saison est libre
        self.assertEqual(self.bloc("sorties", chef)[0]["titre"], "Les Marées")
        self.assertEqual(self.req("/api/place", {"noms": ["tv/30/1"]}, qui=chef)[0], 200)
        self.attendre(lambda: self.m.saisons[1] == [], "la suppression")
        self.assertEqual((self.m.saisons[2], self.m.surveille), ([3], {1: False, 2: True}))


class Noter(Plus):
    def relier(self, qui, quoi, valeur):
        return self.req("/api/relier", {"quoi": quoi, "valeur": valeur}, qui=qui)

    def test_letterboxd(self):
        """Seulement un lien : c'est la personne qui dit quand c'est fait."""
        cam = self.entrer("Camille")
        st, d = self.relier(cam, "letterboxd", "oui")
        self.assertEqual((st, d["suivi"]["letterboxd"]), (200, True), d)
        self.a.suivi.passer()
        l = self.bloc("noter", cam)
        self.assertEqual([(x["cle"], x["vers"], x["nom"]) for x in l if x["genre"] == "movie"], [("movie/1", "letterboxd", "Le Grand Voyage")])
        self.assertEqual(self.req("/api/notes?genre=movie&id=1", qui=cam)[1]["noter"], {"vers": "letterboxd", "note": None, "nom": "Le Grand Voyage"})
        self.assertEqual(self.req("/api/noter", {"cle": "movie/1", "quoi": "ouvert"}, qui=cam)[0], 200)
        self.assertTrue(self.bloc("noter", cam)[0]["ouvert"])
        self.assertEqual(self.req("/api/noter", {"cle": "movie/1", "quoi": "fait"}, qui=cam)[0], 200)
        self.assertEqual(self.bloc("noter", cam), [])

    def test_refract(self):
        cam = self.entrer("Camille")
        self.assertEqual(self.relier(cam, "refract", "abc")[0], 400)
        self.assertIn("ne reconnaît pas", self.relier(cam, "refract", "rfk_fausse")[1]["erreur"])
        st, d = self.relier(cam, "refract", "rfk_bonne")
        self.assertEqual((st, d["suivi"]["refract"]), (200, True), d)
        self.assertNotIn("rfk_bonne", str(self.req("/api/etat", qui=cam)[1]))  # la clé ne ressort jamais
        self.attendre(lambda: self.bloc("noter", cam), "le film")
        self.assertEqual(self.req("/api/noter", {"cle": "movie/1", "quoi": "refract", "notes": {"film": 11}}, qui=cam)[0], 400)
        self.assertEqual(self.req("/api/noter", {"cle": "movie/1", "quoi": "refract", "notes": {"film": 8}}, qui=cam)[0], 200)
        self.assertEqual([(m, c) for m, c, d in self.m.refracts if m in ("POST", "PUT")], [("POST", "/history/movies"), ("PUT", "/ratings/movies/r1")])
        self.assertNotIn("movie/1", [x["cle"] for x in self.bloc("noter", cam)])

    def test_rappel(self):
        cam = self.entrer("Camille")
        self.m.episodes = [1, 2, 3]
        self.relier(cam, "refract", "rfk_bonne")
        self.attendre(lambda: self.a.suivi.compte(ident(2))["debut"], "le premier relevé")
        self.m.vues[2, ident(1101)] = {"Played": True, "LastPlayedDate": iso(0)}
        t = time.time()
        self.a.suivi.passer(t)
        self.a.suivi.passer(t + 7200)
        a = [x for x in self.annonces if x[0] == "Les Marées"]
        self.assertEqual(len(a), 1, self.annonces)
        self.assertEqual(a[0][2]["jf"], ident(2))
        self.assertIn("Saison 1, épisode 1", a[0][1])

    def test_compte_supprime(self):
        cam = self.entrer("Camille")
        self.relier(cam, "refract", "rfk_bonne")
        self.req("/api/kindle", {"mail": "cam@kindle.com"}, qui=cam)
        self.assertEqual(self.req("/api/famille", {"quoi": "supprimer", "id": ident(2)}, qui=self.entrer("admin"))[0], 200)
        self.assertEqual((self.a.db.tous("SELECT * FROM compte"), self.a.db.tous("SELECT * FROM liseuse")), ([], []))


class Livres(Plus):
    PHARE = {"source": "essai", "source_id": "s1", "title": "Jeanne Morel - Le Phare des ombres [FRENCH] epub", "indexer": "Un tracker", "seeders": 4, "size_bytes": 900000, "format": "epub", "language": "fr"}

    def cherche(self, qui, q):
        st, d = self.req("/api/livres?q=" + q.replace(" ", "+"), qui=qui)
        self.assertEqual(st, 200, d)
        return d

    def etat_demande(self):
        return self.a.db.un("SELECT * FROM livre_demande ORDER BY id DESC")

    def avancer(self, voulu):
        def f():
            self.a.livres.avancer()
            return self.etat_demande()["etat"] == voulu
        self.attendre(f, voulu)

    def test_bibliotheque(self):
        cam = self.entrer("Camille")
        l = self.bloc("livres", cam)["livres"]
        self.assertEqual({x["t"]: x["en"] for x in l}, {"Le Départ": False, "The Long Road": True, "Un vieux manuel": False, "Format rare": False})  # la langue vient du texte, pas de l'étiquette
        st, d = self.req("/api/livre?b=1", qui=cam)
        self.assertEqual((st, d["t"], d["s"], d["n"], d["f"]), (200, "Le Départ", "Les Marins", 1, ["EPUB"]))
        self.assertEqual(self.req("/couverture/1", qui=cam)[0], 200)
        st, b = self.req("/epub/1", qui=cam)
        self.assertEqual((st, b[:2], self.entetes["Content-Disposition"]), (200, b"PK", 'attachment; filename="le-depart.epub"'))
        self.assertEqual([self.req(p, qui=cam)[0] for p in ("/epub/3", "/epub/99", "/couverture/99", "/api/livre?b=99", "/api/livre?i=zz")], [404, 404, 404, 400, 400])
        self.assertEqual([self.req(p)[0] for p in ("/epub/1", "/couverture/1", "/api/livre?b=1", "/api/livres?q=le")], [401] * 4)

    def test_lecture_seule(self):
        avant = {f: os.stat(os.path.join(d, f)).st_mtime_ns for d, _, l in os.walk(self.m.calibre) for f in l}
        cam = self.entrer("Camille")
        self.bloc("livres", cam)
        self.req("/epub/1", qui=cam)
        self.assertEqual(avant, {f: os.stat(os.path.join(d, f)).st_mtime_ns for d, _, l in os.walk(self.m.calibre) for f in l})

    def test_dehors(self):
        """Un chemin truqué dans Calibre ne fait pas sortir de la bibliothèque."""
        with open(self.dossier + "/secret.epub", "w") as f:
            f.write("secret")
        l = dict(self.a.livres.calibre.livre(1), chemin=self.dossier, formats={"EPUB": "secret"})
        self.assertIsNone(self.a.livres.calibre.fichier(l, "EPUB"))

    def test_demande(self):
        """De la recherche au Kindle : accord, téléchargement, arrivée, envoi, notification."""
        cam, chef = self.entrer("Camille"), self.entrer("admin")
        d = self.cherche(cam, "phare des ombres")
        self.assertEqual([x["t"] for x in d["items"]], ["Le Phare des ombres"])
        i = d["items"][0]["id"]
        self.assertIn("kindle.com", self.req("/api/kindle", {"mail": "cam@example.com"}, qui=cam)[1]["erreur"])
        self.assertEqual(self.req("/api/kindle", {"mail": "cam@kindle.com"}, qui=cam)[1]["moi"]["kindle"], "cam@kindle.com")
        st, d = self.req("/api/livre/demander", {"i": i, "langue": "fr", "auto": True}, qui=cam)
        self.assertEqual((st, d["attente"], d["livres"]["demandes"][0]["etat"]), (200, True, "En attente d'accord"), d)
        self.a.livres.avancer()
        self.assertEqual(self.etat_demande()["etat"], "attente")  # rien ne part sans accord
        n = self.etat_demande()["id"]
        self.assertEqual(self.req("/api/livre/demande", {"id": n, "quoi": "accepter"}, qui=cam)[0], 400)
        self.assertEqual(self.bloc("livres", chef)["demandes"][0]["genre"], "attente")
        self.assertEqual(self.bloc("livres", self.entrer("Léo"))["demandes"], [])
        self.m.sources = [dict(self.PHARE, source_id="s0", title="Jeanne Morel - Trois livres [FRENCH] epub"), self.PHARE]
        self.a.arrivees.passer(time.time())
        self.assertEqual(self.req("/api/livre/demande", {"id": n, "quoi": "accepter"}, qui=chef)[0], 200)
        self.avancer("telechargement")
        self.assertEqual(self.etat_demande()["tache"], "s1")
        self.a.livres.avancer()
        self.assertEqual(self.etat_demande()["pct"], 40)
        self.m.livre_arrive("s1", "Le Phare des ombres", "Jeanne Morel")
        self.avancer("pret")
        self.assertEqual(len(self.m.poste.mails), 1)
        a, corps = self.m.poste.mails[0]
        x = email.message_from_bytes(corps)
        self.assertEqual((a, [p.get_filename() for p in x.walk() if p.get_filename()]), ("cam@kindle.com", ["le-phare-des-ombres.epub"]))
        self.annonces.clear()
        self.a.arrivees.passer(time.time())
        self.a.arrivees.passer(time.time() + 900)
        self.assertEqual([(t, y, k["lien"], k["pour"][0]) for t, y, k in self.annonces if "livre" in y], [("Le Phare des ombres", "Le livre est arrivé.", "#livre/b/5", ident(2))])
        d = self.req("/api/livre?i=" + i, qui=cam)[1]
        self.assertEqual((d["own"], d["moi"], len(d["recus"])), (True, True, 1))
        self.assertEqual(self.req("/api/livre?b=5", qui=self.entrer("Léo"))[1]["recus"], [])  # chacun ne voit que ses envois
        self.assertEqual(self.req("/api/livre?b=5", qui=chef)[1]["recus"][0]["qui"], "Camille")

    def test_d_office(self):
        cam = self.entrer("Camille")
        self.m.seerr_gens[2]["permissions"] = 32 | 128
        i = self.cherche(cam, "cote sauvage")["items"][0]["id"]
        self.assertFalse(self.req("/api/livre/demander", {"i": i, "langue": "fr"}, qui=cam)[1]["attente"])
        self.avancer("introuvable")
        self.assertEqual(self.req("/api/livre/demander", {"i": i, "langue": "de"}, qui=cam)[0], 400)

    def test_mauvais_fichiers(self):
        """Autre langue, livre audio, aucun partage, lot : jamais pris."""
        for plus in ({"language": "de"}, {"title": "Jeanne Morel - Le Phare des ombres AUDIOBOOK mp3"}, {"seeders": 0}, {"title": "Jeanne Morel - Le Phare des ombres [GERMAN] epub"}, {"title": "Autre auteur - Le Phare des ombres epub"}):
            self.assertIsNone(texte.choisir([{**self.PHARE, **plus}], "Le Phare des ombres", "Jeanne Morel"), plus)
        self.assertEqual(texte.choisir([{k: v for k, v in self.PHARE.items() if k not in ("seeders", "language")}], "Le Phare des ombres", "Jeanne Morel")["source_id"], "s1")  # source directe, sans partage ni langue
        self.assertIsNone(texte.choisir([{**self.PHARE, "language": None, "title": "Jeanne Morel - Le Phare des ombres epub"}], "Le Phare des ombres", "Jeanne Morel", langue="en", autre_titre="Le Phare des ombres"))
        self.assertIsNone(texte.choisir([{**self.PHARE, "language": "fr"}], "Le Phare des ombres", "Jeanne Morel", langue="en"))

    def test_titres(self):
        for t, attendu in (("Le Phare (Les Marins, tome 2)", ("Le Phare", "Les Marins", 2)), ("Les Marins (Tome 2) - Le Phare", ("Le Phare", "Les Marins", 2)), ("Les Marins, tome 2 : Le Phare", ("Le Phare", "Les Marins", 2)),
                           ("Le Phare (Tome 2)", ("Le Phare, tome 2", "Le Phare", 2)), ("Le Phare (roman)", ("Le Phare", None, None)), ("Le Phare", ("Le Phare", None, None))):
            self.assertEqual(texte.propre(t), attendu)

    def test_panne(self):
        cam = self.entrer("admin")
        i = self.cherche(cam, "trois hivers")["items"][0]["id"]
        self.m.shelfmark.coupe = True
        self.assertEqual(self.req("/api/livre/demander", {"i": i, "langue": "fr"}, qui=cam)[0], 200)
        self.avancer("introuvable")
        self.assertIn("ne répond pas", self.etat_demande()["message"])
        self.m.shelfmark.coupe = False
        self.m.sources = [dict(self.PHARE, source_id="s2", title="Paul Rivet - Trois hivers FRENCH epub")]
        self.assertEqual(self.req("/api/livre/demande", {"id": self.etat_demande()["id"], "quoi": "reessayer"}, qui=cam)[0], 200)
        self.avancer("telechargement")
        self.m.casiers = {"error": {"s2": {}}}
        self.avancer("introuvable")  # le seul fichier est raté, il n'est pas repris

    def test_envoi_refuse(self):
        cam = self.entrer("Camille")
        self.assertIn("adresse", self.req("/api/livre/envoyer", {"b": "1"}, qui=cam)[1]["erreur"])
        self.req("/api/kindle", {"mail": "cam@kindle.com"}, qui=cam)
        self.assertIn("CBZ", self.req("/api/livre/envoyer", {"b": "4"}, qui=cam)[1]["erreur"])
        self.assertEqual(self.req("/api/livre/envoyer", {"b": "3"}, qui=cam)[0], 200)
        self.assertEqual(len(self.m.poste.mails), 1)

    def test_avis(self):
        cam = self.entrer("Camille")
        i = self.cherche(cam, "trois hivers")["items"][0]["id"]
        d = self.req("/api/livre/avis?i=" + i, qui=cam)[1]
        self.assertEqual((d["note"], len(d["avis"])), (4.5, 5))

    def test_beaucoup_de_livres(self):
        """La langue de chaque livre se lit petit à petit."""
        for n in range(60):
            ajouter_livre(self.m.calibre, f"Livre {n}", "Ann Field", "en", formats=("EPUB",))
        c = self.a.livres.calibre
        self.assertLess(sum(l["langue"] == "en" for l in c.livres()), 60)
        self.assertEqual(sum(l["langue"] == "en" for l in c.livres()), 61)


class SansDemandes(Plus):
    regles = {"PANTOUFLARR_SHELFMARK_URL": "", "PANTOUFLARR_SHELFMARK_CLE": "", "PANTOUFLARR_COURRIEL_SERVEUR": ""}

    def test_bibliotheque_seule(self):
        cam = self.entrer("Camille")
        d = self.req("/api/etat", qui=cam)[1]
        self.assertEqual((d["modules"]["livres"], d["modules"]["demandes_livres"], d["modules"]["kindle"]), (True, False, False))
        self.assertEqual(self.req("/api/livres?q=depart", qui=cam)[1]["items"], [])
        self.assertEqual(self.req("/api/livre/demander", {"b": "1", "langue": "en"}, qui=cam)[0], 400)
        self.assertEqual(self.req("/api/kindle", {"mail": "a@kindle.com"}, qui=cam)[0], 404)


class SansModules(Cas):
    def test_rien_en_plus(self):
        """Avec Jellyfin et Seerr seulement, les adresses des autres écrans n'existent pas."""
        chef = self.entrer("admin")
        self.assertEqual({k for k, v in self.req("/api/etat", qui=chef)[1]["modules"].items() if v}, {"notes"})
        for p, d in (("/api/regler", {"cle": "x", "quoi": "y"}), ("/api/place", {"noms": ["x"]}), ("/api/kindle", {"mail": ""}), ("/api/livre/demander", {"i": "a1"})):
            self.assertEqual(self.req(p, d, qui=chef)[0], 404, p)
        for p in ("/api/livres?q=abc", "/api/livre?b=1", "/couverture/1", "/epub/1"):
            self.assertEqual(self.req(p, qui=chef)[0], 404, p)


class ReglagesPlus(Plus):
    def test_erreurs(self):
        for plus, mot in (({"PANTOUFLARR_SONARR_CLE": ""}, "sonarr"), ({"PANTOUFLARR_LIVRES_CALIBRE": "/nulle/part"}, "calibre"), ({"PANTOUFLARR_LIVRES_CALIBRE": ""}, "shelfmark"),
                          ({"PANTOUFLARR_COURRIEL_DE": "maison"}, "courriel"), ({"PANTOUFLARR_COURRIEL_PORT": "abc"}, "nombre"), ({"PANTOUFLARR_AFFICHAGE_FUSEAU": "Mars/Base"}, "fuseau"),
                          ({"PANTOUFLARR_PLACE_MESURE": "disque"}, "mesure"), ({"PANTOUFLARR_RADARR_URL": "radarr"}, "radarr")):
            with self.assertRaises(r.Erreur) as c:
                complets(self.m, self.dossier, **plus)
            self.assertIn(mot, str(c.exception))

    def test_socket(self):
        """Un service joint par un socket Unix, avec un préfixe."""
        import socketserver

        from essais.faux import Reponse

        class Prise(socketserver.UnixStreamServer):
            repondre, recus, coupe = staticmethod(lambda m, p, q, d, h: (200, {"p": p, "q": q, "d": d}) if h.get("X-Api-Key") == "k" else (401, None)), [], False
            finish_request = lambda s, req, adr: Reponse(req, ("local", 0), s)
        chemin = self.dossier + "/x.sock"
        with Prise(chemin, Reponse) as s:
            threading.Thread(target=s.serve_forever, args=(.02,), daemon=True).start()
            url = r.adresse("shelfmark.url", f"unix:{chemin}:/livres/", True)
            self.assertEqual(ACle("x", url, "k", "/api")("POST", "/a", {"b": 1}, c=True), {"p": "/livres/api/a", "q": {"c": "true"}, "d": {"b": 1}})
            with self.assertRaises(OSError):
                ACle("x", url, "faux", "/api")("GET", "/a")
            s.shutdown()
        with self.assertRaises(r.Erreur):
            r.adresse("jellyfin.url", f"unix:{chemin}")

    def test_verifier(self):
        self.assertTrue(serveur.verifier(self.a.r))
        self.m.sonarr.coupe = True
        self.assertFalse(serveur.verifier(self.a.r))
        self.assertFalse(serveur.verifier({**self.a.r, "qbittorrent_mdp": "faux"}))
        self.assertIn("qBittorrent refuse ce nom ou ce mot de passe", self.journal.getvalue())
