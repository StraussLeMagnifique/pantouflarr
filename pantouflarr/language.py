"""The language of this installation (`server.language`), for pages, messages and notifications.

Texts are written in English in the code and serve as keys: T("{0} is restarted", name). Their translation is in languages/<code>.json;
a text missing from the file stays in English. The same file serves the page, through language.js.
"""
import hashlib
import json
import os

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "languages")
CODES = ("en", *sorted(f[:-5] for f in os.listdir(FOLDER) if f.endswith(".json")))
COUNTRY = {"en": "gb", "fr": "fr"}  # the Apple Books store to search in
code, words = "en", {}


def choose(c):
    global code, words
    code, words = c, {}
    if c != "en":
        with open(os.path.join(FOLDER, c + ".json"), encoding="utf-8") as f:
            words = json.load(f)


def add(c, texts):
    """The translations of an extension; no effect if the app is in another language."""
    if c == code:
        words.update(texts)


def T(s, *v):
    s = words.get(s, s)
    for i, x in enumerate(v):
        s = s.replace("{%d}" % i, f"\0{i}\0")  # in two steps: a value may contain braces
    for i, x in enumerate(v):
        s = s.replace(f"\0{i}\0", str(x))
    return s


def plural(n, word):
    """0 titles in English, but 0 titre in French."""
    return f"{n} {T(word + 's' if (n > 1 if code == 'fr' else n != 1) else word)}"


def country():
    return COUNTRY.get(code, "gb")


def fingerprint():
    """Changes with the translations: the browser then reads language.js again."""
    return hashlib.sha256(json.dumps(words).encode()).hexdigest()[:8]


def script():
    """language.js: what the page must know."""
    return f"const LANGUAGE = {json.dumps(code)}, WORDS = {json.dumps(words, ensure_ascii=False)};\n"
