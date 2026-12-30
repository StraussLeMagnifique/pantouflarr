"""La langue de cette installation (`serveur.langue`), pour les pages, les messages et les notifications.

Les textes sont écrits en français dans le code et servent de clé : T("{0} est relancé", nom). Leur traduction est dans langues/<code>.json ;
un texte absent du fichier reste en français. Le même fichier sert à la page, par langue.js.
"""
import hashlib
import json
import os

DOSSIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "langues")
CODES = ("fr", *sorted(f[:-5] for f in os.listdir(DOSSIER) if f.endswith(".json")))
PAYS = {"en": "gb"}  # la boutique Apple Books où chercher ; la France sinon
code, mots = "fr", {}


def choisir(c):
    global code, mots
    code, mots = c, {}
    if c != "fr":
        with open(os.path.join(DOSSIER, c + ".json"), encoding="utf-8") as f:
            mots = json.load(f)


def ajouter(c, textes):
    """Les traductions d'une extension ; sans effet si l'app est dans une autre langue."""
    if c == code:
        mots.update(textes)


def T(s, *v):
    s = mots.get(s, s)
    for i, x in enumerate(v):
        s = s.replace("{%d}" % i, f"\0{i}\0")  # en deux temps : une valeur peut contenir des accolades
    for i, x in enumerate(v):
        s = s.replace(f"\0{i}\0", str(x))
    return s


def pluriel(n, mot):
    """0 titre, 2 titres ; mais 0 titles en anglais."""
    return f"{n} {T(mot + 's' if (n > 1 if code == 'fr' else n != 1) else mot)}"


def pays():
    return PAYS.get(code, "fr")


def empreinte():
    """Change avec les traductions : le navigateur relit alors langue.js."""
    return hashlib.sha256(json.dumps(mots).encode()).hexdigest()[:8]


def script():
    """langue.js : ce que la page doit savoir."""
    return f"const LANGUE = {json.dumps(code)}, MOTS = {json.dumps(mots, ensure_ascii=False)};\n"
