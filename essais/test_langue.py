"""La traduction : aucun texte oublié, et une installation en anglais répond en anglais."""
import ast
import glob
import json
import os
import re
import unittest

from essais.test_modules import Plus
from essais.test_tout import Cas
from pantouflarr import langue, serveur
from pantouflarr import reglages as r

ICI = os.path.dirname(os.path.abspath(serveur.__file__))
TROUS = re.compile(r"\{\d\}")


def textes_python():
    """Les textes passés à T() et à pluriel(), et ce qui y passe par une table."""
    for f in glob.glob(ICI + "/*.py"):
        with open(f, encoding="utf-8") as g:
            for n in ast.walk(ast.parse(g.read())):
                if isinstance(n, ast.Call):
                    nom = getattr(n.func, "id", getattr(n.func, "attr", ""))
                    if nom == "T" and isinstance(n.args[0], ast.Constant):
                        yield n.args[0].value
                    if nom == "pluriel" and isinstance(n.args[1], ast.Constant):
                        yield from (n.args[1].value, n.args[1].value + "s")
    from pantouflarr import catalogue, livres, regler, titres
    yield from (*(g for g, _ in catalogue.GENRES), "Autres")
    yield from (mot for _, mot in livres.ETATS.values())
    yield from {*livres.LANGUES.values(), *titres.LANGUES.values(), *regler.MOIS, *r.GROUPES.values()}


def textes_page(s, i=0, fin=False):
    """Les textes de T`…`, T("…") et pluriel(n, "…") dans un script : (liste, position). Suit les chaînes et les gabarits imbriqués, pas les commentaires ni les expressions régulières."""
    l, prof, code = [], 0, ""
    while i < len(s):
        c = s[i]
        if fin and c == "}" and not prof:
            return l, i
        prof += (c == "{") - (c == "}")
        neuf = not code.strip() or code.rstrip()[-1] in "(,=:[!&|?{};>"
        if s.startswith("//", i) and (neuf or code[-1] in " \n"):
            i = s.find("\n", i) if "\n" in s[i:] else len(s)
        elif c == "/" and neuf:
            i += re.match(r"/(\\.|\[(\\.|[^\]\\])*\]|[^/\\\[])+/", s[i:]).end()
            code += "/x/"
        elif c in "\"'":
            j = i + re.match(r'"(\\.|[^"\\])*"' if c == '"' else r"'(\\.|[^'\\])*'", s[i:]).end()
            v = ast.literal_eval(s[i:j])
            if re.search(r"\bT\($", code):
                l.append(v)
            if re.search(r"\bpluriel\((?:[^()]|\([^()]*\))*, $", code):
                l += [v, v + "s"]
            i, code = j, code + '""'
        elif c == "`":
            texte, n, i = "", 0, i + 1
            while s[i] != "`":
                if s.startswith("${", i):
                    dedans, i = textes_page(s, i + 2, True)
                    l += dedans
                    texte, n, i = texte + "{%d}" % n, n + 1, i + 1
                else:
                    k = 2 if s[i] == "\\" else 1
                    texte, i = texte + s[i:i + k].replace("\\n", "\n"), i + k
            if re.search(r"\bT$", code):
                l.append(texte)
            i, code = i + 1, code + "``"
        else:
            code, i = code + c, i + 1
    return l, i


class Traduction(unittest.TestCase):
    def test_complete(self):
        tous = set(textes_python())
        for f in glob.glob(ICI + "/static/*.js"):
            with open(f, encoding="utf-8") as g:
                tous |= set(textes_page(g.read())[0])
        self.assertGreater(len(tous), 600)
        for f in glob.glob(langue.DOSSIER + "/*.json"):
            with open(f, encoding="utf-8") as g:
                mots = json.load(g)
            self.assertEqual(sorted(tous - set(mots)), [], f"{f} : textes à traduire")
            self.assertEqual(sorted(set(mots) - tous), [], f"{f} : textes qui ne servent plus")
            self.assertEqual([k for k, v in mots.items() if sorted(TROUS.findall(k)) != sorted(TROUS.findall(v)) or '"' in v or "<" in v], [], f"{f} : trous différents, ou caractère réservé à la page")


class Anglais(Plus):
    def setUp(self):
        super().setUp()
        self.addCleanup(langue.choisir, "fr")
        self.a.db.ecrire("INSERT OR REPLACE INTO titre VALUES('movie/99','{}',0)")
        self.a = self.s.application = serveur.Application(self.a.r | {"serveur_langue": "en"})
        self.addCleanup(self.a.db.c.close)

    def test_page(self):
        self.assertIn(b'<html lang="en">', self.req("/")[1])
        st, js = self.req("/langue.js")
        self.assertIn('const LANGUE = "en"', js.decode())
        self.assertIn('"Accueil": "Home"', js.decode())
        self.assertIsNone(self.a.db.un("SELECT 1 FROM titre WHERE cle='movie/99'"))  # gardé en français : relu en anglais

    def test_reponses(self):
        self.assertEqual(self.req("/api/connexion", {"nom": "Camille", "mdp": "faux"})[1]["erreur"], "Wrong name or password.")
        self.assertEqual(self.req("/api/etat")[1]["erreur"], "Sign in first.")
        chef = self.entrer("admin")
        self.assertTrue({x["etat"] for x in self.bloc("demandes", chef)} <= {"To approve", "Declined", "Failed", "Here", "Downloading", "Partly here", "Searching"})
        self.assertEqual([x["nom"] for x in self.bloc("place", chef)["parts"]][:2], ["Films", "Shows"])
        self.assertEqual(self.req("/api/fiche?genre=movie&id=999999", qui=chef)[1]["erreur"], "This title cannot be found.")

    def test_accords(self):
        self.assertEqual([langue.pluriel(n, "titre") for n in (0, 1, 2)], ["0 titles", "1 title", "2 titles"])
        langue.ajouter("en", {"Météo": "Weather"})
        langue.ajouter("de", {"Météo": "Wetter"})
        self.assertEqual(langue.T("Météo"), "Weather")
        langue.choisir("fr")
        self.assertEqual([langue.pluriel(n, "titre") for n in (0, 1, 2)], ["0 titre", "1 titre", "2 titres"])
        self.assertEqual(langue.T("{0} et {1}", "{1}", "b"), "{1} et b")


class Reglages(Cas):
    def lire(self, texte):
        self.addCleanup(langue.choisir, "fr")
        chemin = self.a.r["donnees"] + "/essai.toml"
        with open(chemin, "w") as f:
            f.write(texte)
        with self.assertRaises(r.Erreur) as e:
            r.lire(chemin, {})
        return str(e.exception)

    def test_erreurs(self):
        self.assertIn("missing from", self.lire('[serveur]\nlangue = "en"\n'))
        self.assertIn("is not written correctly", self.lire('[serveur]\nlangue = "en"\nadresse = oups\n'))
        self.assertIn("il manque", self.lire("[serveur]\n"))
        self.assertIn("doit être en, fr" if langue.CODES[0] == "en" else "doit être fr, en", self.lire('[serveur]\nlangue = "de"\n'))
