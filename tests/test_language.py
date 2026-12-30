"""The translation: no text forgotten, and an installation in French answers in French."""
import ast
import glob
import json
import os
import re
import unittest

from tests.test_modules import More
from tests.test_app import Case
from pantouflarr import language, server
from pantouflarr import settings as r

HERE = os.path.dirname(os.path.abspath(server.__file__))
HOLES = re.compile(r"\{\d\}")


def python_texts():
    """The texts given to T() and plural(), and those that reach it through a table."""
    for f in glob.glob(HERE + "/*.py"):
        with open(f, encoding="utf-8") as g:
            for n in ast.walk(ast.parse(g.read())):
                if isinstance(n, ast.Call):
                    name = getattr(n.func, "id", getattr(n.func, "attr", ""))
                    if name == "T" and isinstance(n.args[0], ast.Constant):
                        yield n.args[0].value
                    if name == "plural" and isinstance(n.args[1], ast.Constant):
                        yield from (n.args[1].value, n.args[1].value + "s")
    from pantouflarr import catalog, books, fixes, titles
    yield from (*(g for g, _ in catalog.GENRES), "Other")
    yield from (word for _, word in books.STATES.values())
    yield from {*books.LANGUAGES.values(), *titles.LANGUAGES.values(), *fixes.MONTHS, *r.GROUPS.values()}


def page_texts(s, i=0, ends=False):
    """The texts of T`…`, T("…") and plural(n, "…") in a script: (list, position). Follows nested strings and templates, but neither comments nor regular expressions."""
    l, prof, code = [], 0, ""
    while i < len(s):
        c = s[i]
        if ends and c == "}" and not prof:
            return l, i
        prof += (c == "{") - (c == "}")
        fresh = not code.strip() or code.rstrip()[-1] in "(,=:[!&|?{};>"
        if s.startswith("//", i) and (fresh or code[-1] in " \n"):
            i = s.find("\n", i) if "\n" in s[i:] else len(s)
        elif c == "/" and fresh:
            i += re.match(r"/(\\.|\[(\\.|[^\]\\])*\]|[^/\\\[])+/", s[i:]).end()
            code += "/x/"
        elif c in "\"'":
            j = i + re.match(r'"(\\.|[^"\\])*"' if c == '"' else r"'(\\.|[^'\\])*'", s[i:]).end()
            v = ast.literal_eval(s[i:j])
            if re.search(r"\bT\($", code):
                l.append(v)
            if re.search(r"\bplural\((?:[^()]|\([^()]*\))*, $", code):
                l += [v, v + "s"]
            i, code = j, code + '""'
        elif c == "`":
            text, n, i = "", 0, i + 1
            while s[i] != "`":
                if s.startswith("${", i):
                    inside, i = page_texts(s, i + 2, True)
                    l += inside
                    text, n, i = text + "{%d}" % n, n + 1, i + 1
                else:
                    k = 2 if s[i] == "\\" else 1
                    text, i = text + s[i:i + k].replace("\\n", "\n"), i + k
            if re.search(r"\bT$", code):
                l.append(text)
            i, code = i + 1, code + "``"
        else:
            code, i = code + c, i + 1
    return l, i


class Translation(unittest.TestCase):
    def test_complete(self):
        all = set(python_texts())
        for f in glob.glob(HERE + "/static/*.js"):
            with open(f, encoding="utf-8") as g:
                all |= set(page_texts(g.read())[0])
        self.assertGreater(len(all), 600)
        for f in glob.glob(language.FOLDER + "/*.json"):
            with open(f, encoding="utf-8") as g:
                words = json.load(g)
            self.assertEqual(sorted(all - set(words)), [], f"{f}: texts to translate")
            self.assertEqual(sorted(set(words) - all), [], f"{f}: texts no longer used")
            self.assertEqual([k for k, v in words.items() if sorted(HOLES.findall(k)) != sorted(HOLES.findall(v)) or '"' in v or "<" in v], [], f"{f}: different holes, or a character reserved by the page")


class French(More):
    def setUp(self):
        super().setUp()
        self.addCleanup(language.choose, "en")
        self.a.db.write("INSERT OR REPLACE INTO title VALUES('movie/99','{}',0)")
        self.a = self.s.application = server.Application(self.a.r | {"server_language": "fr"})
        self.addCleanup(self.a.db.c.close)

    def test_page(self):
        self.assertIn(b'<html lang="fr">', self.req("/")[1])
        st, js = self.req("/language.js")
        self.assertIn('const LANGUAGE = "fr"', js.decode())
        self.assertIn('"Home": "Accueil"', js.decode())
        self.assertIsNone(self.a.db.one("SELECT 1 FROM title WHERE key='movie/99'"))  # kept in English: read again in French

    def test_responses(self):
        self.assertEqual(self.req("/api/login", {"name": "Camille", "password": "wrong"})[1]["error"], "Prénom ou mot de passe incorrect.")
        self.assertEqual(self.req("/api/state")[1]["error"], "Connexion requise.")
        admin = self.sign_in("admin")
        self.assertTrue({x["state"] for x in self.block("requests", admin)} <= {"À approuver", "Refusé", "Échec", "Arrivé", "En téléchargement", "En partie là", "Recherche"})
        self.assertEqual([x["name"] for x in self.block("storage", admin)["parts"]][:2], ["Films", "Séries"])
        self.assertEqual(self.req("/api/details?kind=movie&id=999999", who=admin)[1]["error"], "Ce titre est introuvable.")

    def test_plurals(self):
        self.assertEqual([language.plural(n, "title") for n in (0, 1, 2)], ["0 titre", "1 titre", "2 titres"])
        language.add("fr", {"Weather": "Météo"})
        language.add("de", {"Weather": "Wetter"})
        self.assertEqual(language.T("Weather"), "Météo")
        self.assertEqual(language.T("{0} is down", "{1}"), "{1} est en panne")
        language.choose("en")
        self.assertEqual([language.plural(n, "title") for n in (0, 1, 2)], ["0 titles", "1 title", "2 titles"])


class Settings(Case):
    def read(self, text):
        self.addCleanup(language.choose, "en")
        path = self.a.r["data"] + "/trial.toml"
        with open(path, "w") as f:
            f.write(text)
        with self.assertRaises(r.SettingsError) as e:
            r.read(path, {})
        return str(e.exception)

    def test_errors(self):
        self.assertIn("il manque", self.read('[server]\nlanguage = "fr"\n'))
        self.assertIn("est mal écrit", self.read('[server]\nlanguage = "fr"\naddress = oops\n'))
        self.assertIn("missing from", self.read("[server]\n"))
        self.assertIn("must be one of en, fr", self.read('[server]\nlanguage = "de"\n'))

    def test_groups(self):
        """The shortcuts of the services join the groups written in the settings."""
        self.addCleanup(language.choose, "en")
        path = self.a.r["data"] + "/trial.toml"
        with open(path, "w") as f:
            f.write('[server]\nlanguage = "fr"\naddress = "https://a.example"\n[jellyfin]\nurl = "http://a"\nkey = "k"\npublic = "https://a.example/j/"\n[seerr]\nurl = "http://b"\nkey = "k"\n[[app]]\nname = "Kavita"\nurl = "http://c"\npublic = "https://a.example/c/"\ngroup = "Regarder et lire"\n')
        self.assertEqual({x["group"] for x in r.read(path, {})["shortcuts"]}, {"Regarder et lire"})
