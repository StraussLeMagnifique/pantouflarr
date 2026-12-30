"""Transferts en direct, état des applis, relance, extensions."""
import os

import time


from essais.faux_plus import GO, complets
from essais.test_modules import Plus
from essais.test_tout import Cas
from pantouflarr import reglages as r
from pantouflarr import serveur

EXT = '''
from pantouflarr.services import Refus
def monter(p):
    p.bloc("liste", lambda moi: {"mot": p.reglages["mot"]})
    p.bloc("ouvert", lambda moi: moi["nom"], membres=True)
    def agir(moi, d):
        if d.get("non"): raise Refus("Pas ça.")
        if d.get("casse"): raise OSError("coupé")
        return {"fait": d["x"]}
    p.action("faire", agir)
    p.action("tous", lambda moi, d: {"qui": moi["nom"]}, membres=True)
    p.regler(lambda: [{"cle": "a", "genre": "info", "titre": "Une info", "raison": "Pour voir", "choix": [("ok", "Régler", None, "Un instant", lambda: "Réglé")]},
                      {"cle": "b", "genre": "panne", "titre": "Une panne", "raison": "Pour voir"}])
'''


class Transferts(Plus):
    def test_direct(self):
        t = lambda **k: {"name": "Un.Film.2024.MULTi.1080p", "state": "downloading", "progress": .425, "dlspeed": 3000000, "upspeed": 0, "eta": 600, "size": 4 * GO, "completion_on": -1, **k}
        self.m.direct = [t(), t(name="Autre.S01.FRENCH", dlspeed=0, eta=8640000), t(state="stoppedDL"), t(name="Fini.2020.VFF", state="uploading", progress=1, upspeed=90000, completion_on=int(time.time()) - 90)]
        d = self.bloc("transferts", self.entrer("admin"))
        self.assertEqual([(x["titre"], x["pct"], x["reste"]) for x in d["descend"]], [("Un Film", 42, 600), ("Autre, saison 1", 42, None)])
        self.assertEqual(([x["titre"] for x in d["monte"]], [x["titre"] for x in d["finis"]], d["connecte"]), (["Fini"], ["Fini"], True))

    def test_membre(self):
        d = self.req("/api/etat?blocs=transferts,applis", qui=self.entrer("Camille"))[1]
        self.assertFalse({"transferts", "applis"} & set(d))
        self.assertEqual(self.req("/api/relancer", {"nom": "Sonarr"}, qui=self.entrer("Camille"))[0], 403)


class Applis(Plus):
    def setUp(self):
        super().setUp()
        self.chef, self.temoin = self.entrer("admin"), os.path.join(self.dossier, "relancé")

    def etat(self, neuf=True):
        if neuf:
            self.a.regler.oublier()
        return {x["nom"]: x for x in self.bloc("applis", self.chef)["liste"]}

    def test_relance(self):
        self.a.regler.relances |= {"Sonarr": ["touch", self.temoin + " ; x"], "Radarr": ["false"]}
        self.assertEqual({x["etat"] for x in self.etat().values()}, {"ok"})
        self.assertEqual(self.etat()["qBittorrent"]["version"], "5")
        self.assertIsNone(self.etat()["Prowlarr"]["question"])
        self.m.sonarr.coupe = True
        self.assertEqual(self.etat()["Sonarr"]["etat"], "attente")
        self.assertEqual(self.etat()["Sonarr"]["etat"], "panne")
        l = self.bloc("regler", self.chef)["liste"]
        self.assertEqual([(x["titre"], [c["quoi"] for c in x["choix"]]) for x in l], [("Sonarr", ["relancer"])])
        self.assertEqual(self.req("/api/relancer", {"nom": "Sonarr"}, qui=self.chef)[0], 200)
        self.attendre(lambda: self.a.travaux.faits and not self.a.travaux.encours, "la relance")
        self.assertTrue(os.path.exists(self.temoin + " ; x"))  # pas de shell : un seul nom, tel quel
        self.assertEqual((self.etat()["Sonarr"]["etat"], self.etat()["Sonarr"]["raison"]), ("attente", "Relancé, en attente"))
        self.m.sonarr.coupe = False
        self.assertEqual(self.etat()["Sonarr"]["etat"], "ok")
        self.req("/api/relancer", {"nom": "Radarr"}, qui=self.chef)
        self.attendre(lambda: len(self.a.travaux.faits) == 2, "l'échec")
        self.assertFalse(self.a.travaux.faits[-1]["ok"])
        for n in ("Prowlarr", "autre", None):
            self.assertEqual(self.req("/api/relancer", {"nom": n}, qui=self.chef)[0], 400)

    def test_coupure(self):
        self.a.regler.relances["Jellyfin"] = ["true"]
        self.a.blocs["regarde"] = lambda moi: [{"qui": "Léo", "titre": "Un film", "lien": None}], 10, False
        self.assertIn("Léo regarde Un film", self.etat()["Jellyfin"]["question"])


class ReglagesDirect(Plus):
    def ecrire(self, texte):
        with open(self.dossier + "/reglages.toml", "w") as f:
            f.write(texte)
        return complets(self.m, self.dossier)

    def test_applis(self):
        x = self.ecrire(f'[sonarr]\nrelance = "systemctl --user restart \'mon sonarr\'"\n[[appli]]\nnom = "Bazarr"\nurl = "{self.m.sonarr.url}"\nrelance = "docker restart bazarr"\n')
        self.assertEqual(x["relances"], {"Sonarr": ["systemctl", "--user", "restart", "mon sonarr"], "Bazarr": ["docker", "restart", "bazarr"]})
        serveur.repond(x["applis"][0]["url"])  # 401 : elle est là
        self.m.sonarr.coupe = True
        with self.assertRaises(OSError):
            serveur.repond(x["applis"][0]["url"])
        for t in ('[[appli]]\nnom = "Sonarr"\nurl = "http://a"\n', '[[appli]]\nnom = "x"\n', '[[appli]]\nnom = "a:b"\nurl = "http://a"\n', '[[appli]]\nnom = "x"\nurl = "http://a"\ncle = "b"\n', '[sonarr]\nrelance = "a \'b"\n',
                  '[extensions.a]\nb = 1\n', '[extensions]\ndossier = "x"\n[extensions."../a"]\n', 'appli = "x"\n'):
            with self.assertRaises(r.Erreur, msg=t):
                self.ecrire(t)


class Extensions(Cas):
    def monter(self, **ext):
        d = os.path.join(self.m_dossier(), "ext")
        for nom, code in ext.items():
            os.makedirs(f"{d}/{nom}")
            for f, c in (("__init__.py", code), ("page.js", "etendre({ou: 'accueil', vue: () => ''});"), ("secret.txt", "x")):
                with open(f"{d}/{nom}/{f}", "w") as s:
                    s.write(c)
        self.a.r |= {"extensions_dossier": d, "extensions": {n: {"mot": "bonjour"} for n in ext}, "applis": [], "relances": {}}
        a = serveur.Application(self.a.r)
        self.addCleanup(a.db.c.close)
        self.s.application = a
        return a

    def m_dossier(self):
        return os.path.dirname(self.a.db.c.execute("PRAGMA database_list").fetchone()[2])

    def test_tout(self):
        a = self.monter(essai_un=EXT, cassee="1 / 0")
        chef, cam = self.entrer("admin"), self.entrer("Camille")
        etat = lambda qui: self.req("/api/etat?blocs=essai_un/liste,essai_un/ouvert,regler", qui=qui)[1]
        d = etat(chef)
        self.assertEqual((d["essai_un/liste"], d["essai_un/ouvert"]), ({"mot": "bonjour"}, "admin"))
        self.assertEqual([x["titre"] for x in d["regler"]["liste"]], ["Extension cassee", "Une info", "Une panne"])
        self.assertEqual({k for k in etat(cam) if "essai" in k}, {"essai_un/ouvert"})
        self.assertEqual([x["titre"] for x in a.regler.problemes()[0]], ["Extension cassee", "Une panne"])  # une simple info ne sonne pas
        agir = lambda qui, d, quoi="faire": self.req(f"/api/ext/essai_un/{quoi}", d, qui=qui)
        self.assertEqual(agir(chef, {"x": 3}), (200, {"fait": 3}))
        self.assertEqual(agir(chef, {"non": 1}), (400, {"erreur": "Pas ça."}))
        self.assertEqual(agir(chef, {"casse": 1})[0], 400)
        self.assertEqual(agir(cam, {"x": 3})[0], 403)
        self.assertEqual(agir(None, {"x": 3})[0], 401)
        self.assertEqual(agir(cam, {}, "tous"), (200, {"qui": "Camille"}))
        self.assertEqual((agir(chef, {}, "rien")[0], agir(cam, {}, "rien")[0]), (404, 403))
        page = self.req("/")[1].decode()
        self.assertLess(page.index("ext/essai_un/page.js"), page.index('src="app.js'))
        self.assertNotIn("cassee", page)
        self.assertEqual(self.req("/ext/essai_un/page.js")[0], 200)
        for p in ("/ext/essai_un/__init__.py", "/ext/essai_un/secret.txt", "/ext/essai_un/page.css", "/ext/autre/page.js", "/ext/essai_un/../essai_un/secret.txt"):
            self.assertEqual(self.req(p)[0], 404, p)
        self.assertEqual(self.req("/api/regler", {"cle": "ext-essai_un:a", "quoi": "ok"}, qui=chef)[0], 200)

    def test_ouverte_a_tous(self):
        self.monter(essai=EXT)
        os.chmod(self.a.r["extensions_dossier"] + "/essai/__init__.py", 0o666)
        a = serveur.Application(self.a.r)
        self.addCleanup(a.db.c.close)
        self.assertEqual(a.extensions, {})


PRISES = '''
from pantouflarr import suivi
class Suivi(suivi.Suivi):
    noms = {**suivi.Suivi.noms, "cahier": "Cahier"}
    def __init__(self, avant): self.__dict__.update(avant.__dict__)
    def vers(self, c, genre): return "cahier" if genre == "movie" else super().vers(c, genre)
    def deja(self, qui, tmdb): return True
    def completer(self, qui, l): return [x | {"nom": "Titre du cahier"} for x in l]
def monter(p):
    p.remplacer("suivi", Suivi(p.app.suivi))
    p.proteger(lambda: {tuple(x) for x in p.reglages["voulus"]})
    p.notes(lambda genre, tmdb: {"plus": [("Cahier", 4.1, "/ 5")], "page": "x"})
    p.notes(lambda genre, tmdb: 1 / 0)
'''


class Prises(Plus):
    """Ce qu'une extension peut brancher : un autre journal, des notes, des titres à garder."""
    def monter(self, voulus=()):
        d = self.dossier + "/ext/cahier"
        os.makedirs(d)
        with open(d + "/__init__.py", "w") as f:
            f.write(PRISES)
        envoyer = self.a.notifs.envoyer
        self.a = self.s.application = serveur.Application(self.a.r | {"extensions_dossier": self.dossier + "/ext", "extensions": {"cahier": {"voulus": voulus}}})
        self.addCleanup(self.a.db.c.close)
        self.a.suivi.envoyer = envoyer

    def test_journal_et_notes(self):
        self.monter()
        cam = self.entrer("Camille")
        n = self.req("/api/notes?genre=movie&id=1", qui=cam)[1]
        self.assertEqual((n["plus"], n["page"], n["imdb"], n["noter"]["vers"]), ([["Cahier", 4.1, "/ 5"]], "x", 7.6, "cahier"))
        self.a.suivi.poser(self.a.jellyfin.gens()[1]["Id"], "rappel", 1)
        self.a.suivi.passer()
        l = self.bloc("noter", cam)
        self.assertTrue(l)
        self.assertEqual({(x["vers"], x["nom"], x["revu"]) for x in l}, {("cahier", "Titre du cahier", True)})

    def test_place(self):
        """Personne ne l'a vu, mais quelqu'un veut le voir : il ne part pas."""
        chef = self.entrer("admin")
        jamais = lambda d: [x["titre"] for x in d["liste"] if x["pour"] == "jamais"]
        d = self.bloc("place", chef)
        l = jamais(d)
        self.assertTrue(l)
        self.assertFalse(d["voulus"])
        self.monter([list(k) for k, t in self.m.TITRES.items() if t == l[0]])
        d = self.bloc("place", chef)
        self.assertEqual((jamais(d), d["voulus"]), (l[1:], True))


class Raccourcis(Plus):
    regles = {"PANTOUFLARR_SONARR_PUBLIC": "https://chez.example/sonarr/"}

    def test_liens(self):
        os.makedirs(self.a.r["donnees"] + "/icones", exist_ok=True)
        with open(self.a.r["donnees"] + "/icones/sonarr.svg", "w") as f:
            f.write("<svg/>")
        chef, cam = self.entrer("admin"), self.entrer("Camille")
        l = self.req("/api/etat?blocs=disque", qui=chef)[1]
        self.assertIn({"nom": "Sonarr", "url": "https://chez.example/sonarr/", "groupe": "Films et séries", "membres": False, "icone": None}, l["liens"]["applis"])
        self.assertGreater(l["disque"]["total"], l["disque"]["pris"])
        d = self.req("/api/etat?blocs=disque", qui=cam)[1]
        self.assertFalse([x for x in d["liens"]["applis"] if x["nom"] == "Sonarr"] or "disque" in d)
        self.assertEqual((self.req("/icone/sonarr", qui=cam)[0], self.req("/icone/radarr", qui=cam)[0], self.req("/icone/sonarr")[0]), (200, 404, 401))
