"""Ce qu'une installation ajoute pour elle seule, sans toucher à ce code. Voir EXTENSIONS.md.

Une extension est un dossier avec un `__init__.py` qui définit `monter(prise)`, et si besoin `page.js` et `page.css`.
Elle a tous les droits de l'app : seules celles nommées dans les réglages sont chargées.
"""
import importlib.util
import os
import re
import stat
import sys
import traceback

from .langue import T
from .services import Refus

FICHIERS = ("page.css", "page.js")
GENRES = ("panne", "info")


class Prise:
    """Ce qu'une extension reçoit."""

    def __init__(self, app, nom, reglages, dossier):
        self.app, self.nom, self.reglages, self.dossier = app, nom, reglages, dossier
        self.blocs, self.actions, self.sources, self.departs = {}, {}, [], []
        self.retouches, self.renvois = [], {}

    def bloc(self, nom, f, duree=60, membres=False):
        """Des données pour la page, sous le nom « extension/nom ». f(moi) ; gardées `duree` secondes."""
        self.blocs[f"{self.nom}/{nom}"] = f, duree, membres

    def action(self, nom, f, membres=False):
        """POST api/ext/extension/nom. f(moi, donnees) rend un dictionnaire ; lever Refus pour dire non à la personne."""
        self.actions[nom] = f, membres

    def regler(self, f):
        """f() rend des lignes pour « À régler » : {cle, genre, titre, raison, choix, encours}. genre « panne » : les administrateurs sont prévenus.
        choix : (nom, texte du bouton, question ou None, texte pendant l'action, fonction qui rend la phrase finale)"""
        self.sources.append(f)

    def retoucher(self, f):
        """f(lignes) peut compléter les lignes de « À régler » trouvées par l'app, par exemple leur ajouter un choix."""
        self.retouches.append(f)

    def remplacer(self, quoi, objet):
        """quoi : « livres », « place », « famille » ou « suivi ». objet : une classe qui hérite de celle de l'app, et n'en change que ce qu'il faut."""
        if quoi not in ("livres", "place", "famille", "suivi"):
            raise Refus(T("{0} ne se remplace pas", quoi))
        setattr(self.app, quoi, objet)

    def moi(self, f):
        """f(moi) rend un dictionnaire, ajouté à ce que la page sait de la personne (D.moi)."""
        self.app.sur_moi.append(f)

    def renvoi(self, nom, f, membres=False):
        """GET renvoi/extension/nom : f(moi, parametres) rend l'adresse où aller."""
        self.renvois[nom] = f, membres

    def notes(self, f):
        """f(genre, tmdb) rend {"plus": [(nom, note, « / 5 »)]} pour la fiche d'un titre ; ses autres clés arrivent telles quelles dans la page."""
        self.app.notes_en_plus.append(f)

    def proteger(self, f):
        """f() rend {(genre, tmdb)} : des titres que quelqu'un veut voir. Place ne les propose pas sous prétexte que personne ne les a lancés."""
        self.app.voulus.append(f)

    def demarrer(self, f):
        """f() est lancée une fois, quand le serveur démarre."""
        self.departs.append(f)

    def lignes(self):
        out = []
        for f in self.sources:
            for x in f():
                if x["genre"] not in GENRES:
                    raise ValueError(T("genre inconnu : {0}", x['genre']))
                out.append({"choix": [], **x, "cle": f"ext-{self.nom}:{x['cle']}"})
        return out

    def agir(self, nom, moi, d):
        if nom not in self.actions:
            return None
        f, membres = self.actions[nom]
        if not moi["admin"] and not membres:
            raise Refus(T("Réservé à l'administrateur."))
        try:
            return f(moi, d) or {}
        except (OSError, ValueError, LookupError) as e:
            print(f"extension {self.nom}, {nom} : {type(e).__name__} {e}", flush=True)
            raise Refus(T("Ce n'est pas passé, réessaie dans un instant."))

    def fichiers(self):
        """[(nom, version)] de ce que la page doit charger."""
        l = [(n, os.path.join(self.dossier, n)) for n in FICHIERS]
        return [(n, int(os.stat(c).st_mtime)) for n, c in l if os.path.isfile(c)]


def charger(app, dossier, voulues):
    """({nom: Prise}, {nom: raison}) : une extension cassée n'empêche pas l'app de démarrer."""
    bonnes, ratees = {}, {}
    for nom, reglages in voulues.items():
        ici = os.path.join(dossier, nom)
        entree = os.path.join(ici, "__init__.py")
        try:
            if not os.path.isfile(entree):
                raise Refus(T("{0} n'existe pas", entree))
            if any(os.stat(c).st_mode & stat.S_IWOTH for c in (dossier, ici, entree)):
                raise Refus(T("ses fichiers sont modifiables par tout le monde"))
            module = f"pantouflarr_ext_{nom}"
            s = importlib.util.spec_from_file_location(module, entree, submodule_search_locations=[ici])
            m = sys.modules[module] = importlib.util.module_from_spec(s)
            s.loader.exec_module(m)
            p = Prise(app, nom, reglages, ici)
            m.monter(p)
            bonnes[nom] = p
        except Exception as e:
            if not isinstance(e, Refus):
                traceback.print_exc()
            print(f"extension {nom} : pas chargée, {e}", flush=True)
            ratees[nom] = str(e) if isinstance(e, Refus) else T("Erreur au chargement, la raison est dans le journal")
    return bonnes, ratees


def page(html, prises):
    """L'index, avec les fichiers des extensions : les styles après ceux de l'app, les scripts juste avant app.js."""
    lien = lambda nom, f, v: f"ext/{nom}/{f}?v={v}"
    tout = [(nom, f, v) for nom, p in prises.items() for f, v in p.fichiers()]
    css = "".join(f'<link rel="stylesheet" href="{lien(*x)}">\n' for x in tout if x[1].endswith(".css"))
    js = "".join(f'<script src="{lien(*x)}"></script>\n' for x in tout if x[1].endswith(".js"))
    return re.sub(r'(?=<script src="app\.js)', js, re.sub(r'(?=<script src="themes\.js)', css, html, count=1), count=1)
