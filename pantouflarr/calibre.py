"""La bibliothèque Calibre, en lecture seule : aucun fichier n'y est écrit."""
import html
import os
import re
import sqlite3
import threading
import urllib.parse
import zipfile

from .langue import T
from . import texte
from .services import Refus

PAR_TOUR = 40  # livres dont la langue est lue à chaque passage : une grande bibliothèque se complète petit à petit


def langue_epub(p):
    """« fr », « en » ou « » d'après le texte lui-même : l'étiquette des fichiers est trop souvent fausse."""
    try:
        with zipfile.ZipFile(p) as z:
            pages = sorted((i for i in z.infolist() if re.search(r"\.x?html?$", i.filename, re.I) and i.file_size < 20_000_000), key=lambda i: -i.file_size)[:2]
            t = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", z.read(i).decode("utf-8", "replace").partition("<body")[2]))[:60000] for i in pages)
    except (OSError, zipfile.BadZipFile, KeyError, NotImplementedError, RuntimeError):
        return ""
    return "fr" if texte.francais(t) == 1 else "en" if texte.anglais(t) == 1 else ""


class Calibre:
    def __init__(self, dossier, memoire):
        """memoire(genre, clé, durée, fonction) : valeur gardée en base"""
        self.dossier, self.memoire, self.verrou, self.lu, self.reste = dossier, memoire, threading.Lock(), (None, []), 0

    def livres(self):
        """Tous les livres, du plus récent au plus ancien. Relu seulement quand Calibre a changé."""
        with self.verrou:
            m = tuple(os.stat(self.dossier + "/metadata.db" + s).st_mtime_ns if os.path.exists(self.dossier + "/metadata.db" + s) else 0 for s in ("", "-wal"))
            if self.lu[0] != m:
                self.reste = PAR_TOUR
                l = self.lire()
                self.lu = (m if self.reste >= 0 else None, l)
            return self.lu[1]

    def lire(self):
        c = sqlite3.connect("file:" + urllib.parse.quote(self.dossier + "/metadata.db") + "?mode=ro", uri=True, timeout=20)
        c.row_factory = sqlite3.Row
        try:
            auteurs, formats, out = {}, {}, []
            langues = {r[0]: r[1] for r in c.execute("SELECT k.book, l.lang_code FROM books_languages_link k JOIN languages l ON l.id=k.lang_code")}
            series = {r[0]: r[1] for r in c.execute("SELECT k.book, s.name FROM books_series_link k JOIN series s ON s.id=k.series")}
            textes = {r[0]: r[1] for r in c.execute("SELECT book, text FROM comments")}
            for b, n in c.execute("SELECT l.book, a.name FROM books_authors_link l JOIN authors a ON a.id=l.author ORDER BY l.id"):
                auteurs.setdefault(b, []).append(n)
            for b, f, n in c.execute("SELECT book, format, name FROM data"):
                formats.setdefault(b, {})[f.upper()] = n
            for r in c.execute("SELECT id, title, path, timestamp, series_index FROM books ORDER BY timestamp DESC, id DESC"):
                i = r["id"]
                if not formats.get(i) or auteurs.get(i) == ["John Schember"]:  # le guide de Calibre
                    continue
                t, serie, tome = texte.titre_calibre(r["title"])
                if series.get(i) and r["series_index"] and r["series_index"] == int(r["series_index"]):
                    serie, tome = series[i], int(r["series_index"])
                x = {"id": i, "titre": t, "auteur": texte.auteur_calibre(auteurs.get(i, [])), "serie": serie, "tome": tome, "chemin": os.path.join(self.dossier, r["path"]),
                     "formats": formats[i], "ajout": r["timestamp"], "resume": texte.sans_html(textes.get(i, ""))}
                try:
                    x["version"] = int(os.stat(x["chemin"] + "/cover.jpg").st_mtime)
                except OSError:
                    x["version"] = 0
                x["langue"] = self.langue(x, langues.get(i, ""))
                out.append(x)
        finally:
            c.close()
        # un téléchargement en plusieurs formats fait des doublons dans Calibre : on ne montre que l'EPUB
        avec = {(texte.cle(l["titre"], l["auteur"]), l["langue"]) for l in out if "EPUB" in l["formats"]}
        return [l for l in out if "EPUB" in l["formats"] or (texte.cle(l["titre"], l["auteur"]), l["langue"]) not in avec]

    def langue(self, l, etiquette):
        """Lue une fois dans le texte du livre ; sans certitude, l'étiquette, puis le français."""
        dite = "en" if etiquette == "eng" else "fr"
        p = self.fichier(l, "EPUB")
        if not p:
            return dite

        def lire():
            self.reste -= 1
            if self.reste < 0:
                raise Refus(T("au prochain passage"))
            return langue_epub(p)
        try:
            return self.memoire("langue", str(l["id"]), 1e10, lire) or dite
        except Refus:
            return dite

    def livre(self, i):
        return next((l for l in self.livres() if l["id"] == i), None)

    def fichier(self, l, fmt):
        """Le chemin de ce format, seulement s'il est bien dans la bibliothèque."""
        return self.dedans(os.path.join(l["chemin"], f"{l['formats'][fmt]}.{fmt.lower()}")) if fmt in l["formats"] else None

    def couverture(self, l):
        return self.dedans(l["chemin"] + "/cover.jpg")

    def dedans(self, p):
        return p if os.path.realpath(p).startswith(os.path.realpath(self.dossier) + "/") and os.path.isfile(p) else None
