"""The Calibre library, read-only: no file is ever written there."""
import html
import os
import re
import sqlite3
import threading
import urllib.parse
import zipfile

from .language import T
from . import text
from .services import Refusal

PER_PASS = 40  # books whose language is read on each pass: a large library fills in little by little


def epub_language(p):
    """"fr", "en" or "", from the text itself: the label on the files is wrong too often."""
    try:
        with zipfile.ZipFile(p) as z:
            pages = sorted((i for i in z.infolist() if re.search(r"\.x?html?$", i.filename, re.I) and i.file_size < 20_000_000), key=lambda i: -i.file_size)[:2]
            t = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", z.read(i).decode("utf-8", "replace").partition("<body")[2]))[:60000] for i in pages)
    except (OSError, zipfile.BadZipFile, KeyError, NotImplementedError, RuntimeError):
        return ""
    return "fr" if text.french(t) == 1 else "en" if text.english(t) == 1 else ""


class Calibre:
    def __init__(self, folder, cache):
        """cache(kind, key, duration, function): a value kept in the database"""
        self.folder, self.cache, self.lock, self.kept, self.left = folder, cache, threading.Lock(), (None, []), 0

    def books(self):
        """Every book, newest first. Read again only when Calibre has changed."""
        with self.lock:
            m = tuple(os.stat(self.folder + "/metadata.db" + s).st_mtime_ns if os.path.exists(self.folder + "/metadata.db" + s) else 0 for s in ("", "-wal"))
            if self.kept[0] != m:
                self.left = PER_PASS
                l = self.read()
                self.kept = (m if self.left >= 0 else None, l)
            return self.kept[1]

    def read(self):
        c = sqlite3.connect("file:" + urllib.parse.quote(self.folder + "/metadata.db") + "?mode=ro", uri=True, timeout=20)
        c.row_factory = sqlite3.Row
        try:
            authors, formats, out = {}, {}, []
            languages = {r[0]: r[1] for r in c.execute("SELECT k.book, l.lang_code FROM books_languages_link k JOIN languages l ON l.id=k.lang_code")}
            series_names = {r[0]: r[1] for r in c.execute("SELECT k.book, s.name FROM books_series_link k JOIN series s ON s.id=k.series")}
            texts = {r[0]: r[1] for r in c.execute("SELECT book, text FROM comments")}
            for b, n in c.execute("SELECT l.book, a.name FROM books_authors_link l JOIN authors a ON a.id=l.author ORDER BY l.id"):
                authors.setdefault(b, []).append(n)
            for b, f, n in c.execute("SELECT book, format, name FROM data"):
                formats.setdefault(b, {})[f.upper()] = n
            for r in c.execute("SELECT id, title, path, timestamp, series_index FROM books ORDER BY timestamp DESC, id DESC"):
                i = r["id"]
                if not formats.get(i) or authors.get(i) == ["John Schember"]:  # Calibre's own guide
                    continue
                t, series, volume = text.calibre_title(r["title"])
                if series_names.get(i) and r["series_index"] and r["series_index"] == int(r["series_index"]):
                    series, volume = series_names[i], int(r["series_index"])
                x = {"id": i, "title": t, "author": text.calibre_author(authors.get(i, [])), "series": series, "volume": volume, "path": os.path.join(self.folder, r["path"]),
                     "formats": formats[i], "addition": r["timestamp"], "summary": text.without_html(texts.get(i, ""))}
                try:
                    x["version"] = int(os.stat(x["path"] + "/cover.jpg").st_mtime)
                except OSError:
                    x["version"] = 0
                x["language"] = self.language(x, languages.get(i, ""))
                out.append(x)
        finally:
            c.close()
        # a download in several formats makes duplicates in Calibre: only show the EPUB
        kept = {(text.key(l["title"], l["author"]), l["language"]) for l in out if "EPUB" in l["formats"]}
        return [l for l in out if "EPUB" in l["formats"] or (text.key(l["title"], l["author"]), l["language"]) not in kept]

    def language(self, l, label):
        """Read once from the text of the book; when unsure, the label, then French."""
        said = "en" if label == "eng" else "fr"
        p = self.file(l, "EPUB")
        if not p:
            return said

        def read():
            self.left -= 1
            if self.left < 0:
                raise Refusal(T("on the next pass"))
            return epub_language(p)
        try:
            return self.cache("langue", str(l["id"]), 1e10, read) or said
        except Refusal:
            return said

    def book(self, i):
        return next((l for l in self.books() if l["id"] == i), None)

    def file(self, l, fmt):
        """The path of this format, only if it really is inside the library."""
        return self.inside(os.path.join(l["path"], f"{l['formats'][fmt]}.{fmt.lower()}")) if fmt in l["formats"] else None

    def cover(self, l):
        return self.inside(l["path"] + "/cover.jpg")

    def inside(self, p):
        return p if os.path.realpath(p).startswith(os.path.realpath(self.folder) + "/") and os.path.isfile(p) else None
