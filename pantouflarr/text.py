"""Texts and choices: normalising titles, sorting the Apple Books catalog, choosing the file to download."""
import html
import re
import unicodedata

EMPTIES = set("le la les l un une des du de d et a au aux en the of and an".split())
LANG_FR = {"fr", "french", "vf", "francais", "vff", "multi", "truefrench", "fre", "fra"}
LANG_OTHER = {"en", "eng", "english", "vo", "german", "ger", "deutsch", "de-de", "es", "spanish", "castellano", "ita", "italian",
              "nl", "dutch", "por", "portuguese"}
LANG_EN = {"en", "eng", "english", "vo", "anglais", "anglaise"}
LANG_THIRD = (LANG_OTHER - LANG_EN) | {"svenska", "swedish", "rus", "russian", "polish", "italiano", "espanol", "deutsche", "nederlands", "portugues", "hindi"}
NOISE_EN = {"by", "novel", "book", "ebook", "penguin", "classics", "classic", "kindle", "unabridged", "clean", "mo", "publishers", "international", "bestseller"}
PACK_EN = {"series", "trilogy", "books", "boxset", "box", "omnibus", "bundle", "summary", "workbook", "guide", "study", "sampler", "booklet"}
FORMATS = {"epub", "epub3", "mobi", "azw3", "azw", "kf8", "pdf"}
AUDIO = {"mp3", "m4b", "m4a", "aac", "audio", "audiobook", "audiobooks", "audiolivre", "flac", "kb", "kbps"}
BD = {"cbz", "cbr", "bd", "comics", "manga", "graphique"}
PACK = {"integrale", "pack", "coffret", "collection", "bibliographie", "complete", "oeuvres", "trilogie", "tomes", "livres", "ebooks",
        "romans", "recueil", "anthologie"}
NOISE = {"ebook", "ebk", "livre", "roman", "retail", "notag", "tag", "ed", "edition", "editions", "folio", "poche", "cycle", "saga",
         "serie", "tome", "vol", "volume", "scan", "ocr", "v1", "v2", "v3", "v5", "version", "corrige", "relu", "nouvelle",
         "traduction", "sf", "web", "repack", "proper", "fixe", "reflow", "sw", "alexandriz", "team"}


def norm(s):
    s = unicodedata.normalize("NFD", (s or "").lower().replace("œ", "oe").replace("æ", "ae"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def words(title):
    """Words that count in a title; all of them if the title is only made of small words ("Ça", "It")."""
    m = norm(title).split()
    return [x for x in m if x not in EMPTIES] or m


def surname(author):
    m = norm(re.split(r"\s*(?:&|,| et )\s*", author or "")[0]).split()
    return m[-1] if m else ""


def key(title, author):
    return norm(title) + "|" + surname(author)


def keys(title, author):
    """Keys of a book with and without its subtitle: "X - Prix Pulitzer" or "X : roman" is the same book as "X"."""
    return {key(title, author), key(re.split(r"\s+[-–:|]\s+|\s*:\s+|\s*\(", title)[0] or title, author)}


def split_title(title):
    """(title, series, volume) from a store or file title."""
    t = re.sub(r"\s+", " ", html.unescape(title or "")).strip()
    t = re.sub(r"\s*[\(\[](?:enhanced|french|kindle|nouvelle|édition|edition|essais|roman|ebook|n\.? ?éd)[^\)\]]*[\)\]]", "", t, flags=re.I).strip()
    t = re.sub(r"\s*[\(\[,-]?\s*(?:nouvelle traduction|traduit|texte intégral)[\)\]]?$", "", t, flags=re.I).strip() or t
    t = re.sub(r",?\s*partie\s+[\wIVX]+\s*(?=\))", "", t, flags=re.I)
    m = re.match(r"^(.*?)\s*[\(\[,-]?\s*\b(?:tome|t\.|livre|vol\.?)\s*(\d{1,2})\s*[\)\]]?\s*[-:–,]\s*(.+)$", t, re.I)
    if m and m[1] and m[3]:
        return m[3].strip(), m[1].strip(" -:,("), int(m[2])
    m = re.match(r"^(.+?)\s*[\(\[]([^()\[\]]*[^()\[\]\s,:-])\s*[,:-]?\s*\b(?:tome|t\.|livre|vol\.?)\s*(\d{1,2})\s*[\)\]]$", t, re.I)  # "Title (Series, tome 2)"
    if m:
        return m[1].strip(), m[2].strip(), int(m[3])
    m = re.match(r"^(.+?)\s*[-,:(]\s*(?:tome|t\.|livre|vol\.?)\s*(\d{1,2})\s*\)?$", t, re.I)
    if m:
        return f"{m[1].strip()}, tome {int(m[2])}", m[1].strip(), int(m[2])
    return t, None, None


def number(title):
    """(series, volume) when the number is stuck to the name: "Blackwater 2 – La Digue", "… [ Millénium 2 ]"."""
    m = re.match(r"^(\D+?) (\d{1,2})\s*[-–:]\s", title or "") or re.search(r"\[\s*(\D+?) (\d{1,2})\s*\]$", title or "")
    return (m[1].strip(), int(m[2])) if m else (None, None)


def pieces(title):
    """Every way of naming a catalog book: the whole title and each of its parts."""
    p = re.split(r"\s+[-–|]\s+|\s*:\s+|\s*[\(\[\]\)]\s*", title or "")
    return {norm(title)} | {re.sub(r"^(?:tome|t|livre|vol) ?\d+ ", "", norm(x)) for x in p} - {""}


def calibre_title(title):
    m = re.match(r"^(.+?) - (\d{1,2}) - (\D.*)$", title or "")  # "Harry Potter - 4 - The Goblet of Fire"
    if m:
        return m[3].strip(), m[1].strip(), int(m[2])
    t, series, volume = split_title(re.sub(r"^\d{1,3}\s*-\s*(?=\D)", "", title or ""))
    t = re.sub(r"\s*\([^)]*\)", "", t).strip() or t
    short = re.split(r"\s+: |\s+- ", t)[0].strip()
    return (short if len(short) > 3 else t), series, volume


def calibre_author(names):
    out = []
    for n in names:
        n = n.replace("|", ",")
        if n.count(",") == 1:
            a, b = (x.strip() for x in n.split(","))
            n = f"{b} {a}" if b else a
        out.append(n)
    return ", ".join(out[:2])


FR = set("le la les des une est dans qui son sa ses pour sur avec pas plus ce cette il elle un du et au que par".split())


EN = set("the of and to in is was he she it that his her with for as on at by from but not they you had have this who be an are when".split())


def french(text):
    """1: French, 0: unknown, -1: another language."""
    m = re.findall(r"[a-zàâçéèêëîïôûùü]+", (text or "").lower())
    if len(m) < 12:
        return 0
    return 1 if sum(x in FR for x in m) / len(m) > .16 else -1


def without_html(s, n=700):
    for _ in range(2):  # some summaries contain HTML escaped twice
        s = re.sub(r"(?i)<br\s*/?>|</p>", "\n", s or "")
        s = html.unescape(re.sub(r"</?[a-zA-Z][^>]*>", " ", s))
    s = re.sub(r"[ \t\xa0]+", " ", re.sub(r"\s*\n\s*", "\n", s)).strip()
    if len(s) > n:
        cut = s[:n]
        ends = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "), cut.rfind(".\n"))
        s = cut[:ends + 1] if ends > n // 2 else cut.rsplit(" ", 1)[0] + "…"
    return s


def english(text):
    """1: English, 0: unknown, -1: another language."""
    m = re.findall(r"[a-zàâçéèêëîïôûùü]+", (text or "").lower())
    if len(m) < 12:
        return 0
    return 1 if sum(x in EN for x in m) / len(m) > .16 else -1


def score(rel, title, author, series=None, volume=None, language="fr", other_title=None):
    """Score of a search result for this book, or (None, reason) if it must not be taken.
    other_title: in English, the French title, to spot a file whose name does not tell the language."""
    en, announced = language == "en", norm(str(rel.get("language") or ""))  # the language announced by the source, when it knows it
    raw = rel.get("title") or ""
    r = norm(re.sub(r"-[A-Za-z0-9]{2,14}\s*$", " ", raw)).split()
    word_set, extra = set(r), rel.get("extra") or {}
    m = re.match(r"^(.+), tome (\d+)$", title)  # a volume without a title of its own: its number must be there
    if m:
        title, volume = m[1], int(m[2])
        if not word_set & {str(volume), f"{volume:02d}", f"t{volume}", f"t{volume:02d}"}:
            return None, "another volume"
    wanted, who = words(title), surname(author)
    if announced and announced not in ("multi", "unknown") and not announced.startswith("en" if en else "fr"):
        return None, "another language"
    if word_set & AUDIO:
        return None, "audio"
    if word_set & BD and not set(wanted) & BD:
        return None, "comic book"
    if (word_set & (PACK | PACK_EN if en else PACK)) - set(norm(title).split()):
        return None, "batch of books"
    said = word_set - set(norm(title).split())  # "en" or "vo" may be part of the title
    if en:
        if said & (LANG_THIRD | LANG_FR - {"multi"}) and not said & (LANG_EN - {"en"}):
            return None, "another language"
        if not announced and not said & (LANG_EN - {"en"}) and sorted(norm(other_title).split()) == sorted(norm(title).split()):
            return None, "unknown language"  # same title in both languages: nothing tells which one it is
    elif word_set & LANG_OTHER and not word_set & LANG_FR:
        return None, "another language"
    missing = [m for m in wanted if m not in word_set]
    if missing and len(missing) / len(wanted) > .15:
        return None, "another title"
    if who and who not in word_set and who not in norm(str(extra.get("author") or "")).split():
        return None, "author missing"
    if rel.get("seeders") == 0:
        return None, "no source"
    known = set(norm(title).split()) | set(norm(author).split()) | set(norm(series).split()) | EMPTIES | NOISE | FORMATS | (LANG_EN | NOISE_EN if en else LANG_FR)
    left = [x for x in r if x not in known]
    figures = [int(x) for x in left if x.isdigit() and int(x) < 60]
    letters = [x for x in left if not x.isdigit() and len(x) > 1 and not re.fullmatch(r"t\d+|\d+\w{1,2}", x)]
    if len(wanted) == 1 and word_set & {"cycle", "saga", "serie"} and volume not in figures:
        return None, "whole series"
    if len(wanted) == 1 and (letters or any(c > 1 and c != volume for c in figures)):
        return None, "another book of the same name"
    if len(wanted) == 2 and len(letters) > 2 or len(letters) > 6:
        return None, "title too different"
    size = rel.get("size_bytes") or 0
    if size > 150e6:
        return None, "too big"
    fmt = next((f for f in ("epub", "azw3", "mobi", "pdf") if f in word_set or f in str(rel.get("format") or "").lower()), None)
    if "epub3" in word_set:
        fmt = "epub"
    n = {"epub": 40, "azw3": 14, "mobi": 10, None: 5, "pdf": -10}[fmt]
    n += min(5 if rel.get("seeders") is None else rel["seeders"], 20) / 2 - 3 * len(letters) - 8 * len(missing)
    n += 6 if word_set & (LANG_EN - {"en"} if en else LANG_FR) else 0
    n -= 25 if en and len(word_set & {"epub", "mobi", "azw3", "pdf"}) > 1 else 0  # batch of formats: Calibre would make several books of it
    n += 5 if volume and volume in figures else 0
    n -= 10 if size > 30e6 else 0
    return n, fmt


def choose(releases, title, author, series=None, volume=None, already=(), language="fr", other_title=None):
    good = []
    for r in releases:
        if r.get("source_id") in already:
            continue
        n, _ = score(r, title, author, series, volume, language, other_title)
        if n is not None:
            good.append((n, r))
    return max(good, key=lambda x: x[0])[1] if good else None
