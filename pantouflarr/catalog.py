"""The books that exist: search and reviews from Apple Books, titles in the other language and series order from the BnF and Wikidata.

Public services, without a key. Nothing is sent to them but the title and the author searched for.
"""
import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .language import T
from . import text
from .services import Refusal

APPLE, BNF, WIKIDATA = "https://itunes.apple.com", "https://catalog.bnf.fr/api/SRU", "https://www.wikidata.org/w/api.php"
ROBOT = "pantouflarr/1 (family library)"  # the BnF and Wikidata ask programs to introduce themselves


def web(url, timeout=20, maxi=8 << 20):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ROBOT}), timeout=timeout) as r:
        return r.read(maxi)


GENRES = (("Children", "jeunesse enfant adolescent young children kids"), ("Science fiction", "science-fiction fantasy fantastique"),
          ("Thriller", "policier thriller suspense horreur mystère mystery crime horror"), ("Romance", "romance sentimental"), ("Comics", "bandes dessinées manga comics graphic"),
          ("Non-fiction", "biograph mémoires histoire politique société essai actualité memoir history politics"), ("Practical", "cuisine santé développement loisirs voyage informatique cooking health travel computers"),
          ("Classics", "classique classics"), ("Fiction", "fiction littérature roman literature"))
_brake = threading.Lock()
_latest_ones = []


def kind(listing):
    j = " ".join(listing or []).lower()
    return next((g for g, m in GENRES if any(x in j for x in m.split())), "Other")


def apple(term, attribute=None, limit=40, country="fr"):
    """Raw search; Apple tolerates about 20 calls a minute."""
    with _brake:
        t = time.time()
        _latest_ones[:] = [x for x in _latest_ones if t - x < 60]
        if len(_latest_ones) >= 18:
            raise Refusal(T("Too many searches at once, try again in a minute."))
        _latest_ones.append(t)
    q = {"term": term, "country": country, "media": "ebook", "limit": limit}
    if attribute:
        q["attribute"] = attribute
    try:
        return json.loads(web(APPLE + "/search?" + urllib.parse.urlencode(q)))["results"]
    except (OSError, ValueError, KeyError) as e:
        raise Refusal(T("The catalogue is not responding, try again in a moment.")) from e


COMPANION = re.compile(r"fiche de lecture|r[ée]sum[ée]|analyse|commentaire|profil d|[ée]tude|coffret|\d+ livres|summary|workbook|guide de|extrait|lecture gratuite|collection compl|int[ée]grale", re.I)


def catalog(term, attribute=None, country="fr"):
    """Books of the catalog for a search: no duplicates, editions in the right language first."""
    res = apple(term, attribute, country=country)
    account = {}
    for r in res:
        for a in re.split(r"\s*[&,]\s*", r.get("artistName", "")):
            account[a] = account.get(a, 0) + 1
    best = {}
    for i, r in enumerate(res):
        if not r.get("trackName") or not r.get("artworkUrl100"):
            continue
        names = re.split(r"\s*[&,]\s*", r.get("artistName", ""))
        t, series, volume = text.split_title(r["trackName"])
        summary = text.without_html(r.get("description", ""))
        fr = text.french(summary) if country == "fr" else text.english(summary)
        rank = i - 6 * (fr == 1) + 40 * (fr == -1)
        if COMPANION.search(r["trackName"]) and not COMPANION.search(term):
            rank += 60
        wanted, who = set(text.norm(term).split()), max(names, key=lambda a: account.get(a, 0))
        if wanted <= set(text.norm(who).split()):  # search by author: their own books first
            rank -= 30
        g = kind(r.get("genres"))
        rank += 8 if g == "Comics" else 0
        x = {"id": f"a{r['trackId']}", "title": t, "author": who, "series": series, "volume": volume, "summary": summary,
             "kind": g, "image": r["artworkUrl100"].replace("100x100bb", "600x900bb"), "rank": rank}
        k = min(text.keys(t, x["author"]), key=len)
        if k not in best or rank < best[k]["rank"]:
            best[k] = x
    return [x for x in sorted(best.values(), key=lambda x: x["rank"]) if x["rank"] < 60][:24]


def find(title, author, country="fr"):
    """The same book in the catalog, or None when unsure."""
    a = text.surname(author)
    if not a:
        return None
    k = text.key(title, author)
    return next((x for x in catalog(f"{title} {a}", country=country) if x["kind"] != "Comics" and k in text.keys(x["title"], x["author"])), None)


# --- title of a book in the other language

def _bnf(title, author):
    """Original English title, from the records of the French national library."""
    q = f'(bib.title all "{norm_q(title)}") and (bib.author all "{norm_q(author)}") and (bib.doctype any "a")'
    s = web(BNF + "?" + urllib.parse.urlencode({"version": "1.2", "operation": "searchRetrieve", "query": q,
            "recordSchema": "unimarcxchange", "maximumRecords": 30}), 15).decode("utf-8", "replace")
    voices = {}
    for r in re.findall(r"<mxc:record.*?</mxc:record>", s, re.S):
        def field(zone, code):
            return [html.unescape(x) for d in re.findall(rf'<mxc:datafield tag="{zone}".*?</mxc:datafield>', r, re.S)
                    for x in re.findall(rf'<mxc:subfield code="{code}">([^<]*)', d)]
        if field("101", "c")[:1] == ["eng"] and field("454", "t") and any(text.norm(t) == text.norm(title) for t in field("200", "a")):
            t = field("454", "t")[0].strip()
            k = text.norm(t)
            voices.setdefault(k, [0, t])[0] += 1
    return max(voices.values())[1] if voices else None


def _wikidata(title, author, toward):
    """Title in the other language, if a work has exactly this title in the starting one."""
    origin = "en" if toward == "fr" else "fr"
    u = WIKIDATA + "?format=json&action="
    found = json.loads(web(u + "query&" + urllib.parse.urlencode({"list": "search", "srsearch": f"{title} {author}", "srlimit": 8}), 15))["query"]["search"]
    ids = [x["title"] for x in found if re.fullmatch(r"Q\d+", x["title"])]
    if not ids:
        return None
    e = json.loads(web(u + "wbgetentities&" + urllib.parse.urlencode({"ids": "|".join(ids), "props": "labels|aliases|descriptions", "languages": "fr|en"}), 15))["entities"]
    for i in ids:
        x = e.get(i) or {}
        names = [v["value"] for v in ([x["labels"][origin]] if origin in x.get("labels", {}) else []) + x.get("aliases", {}).get(origin, [])]
        d = " ".join(v["value"] for v in x.get("descriptions", {}).values()).lower()
        if toward in x.get("labels", {}) and any(text.norm(n) == text.norm(title) for n in names) and re.search(r"novel|roman|book|livre|play|pièce|stor(y|ies)|nouvelle|œuvre|literary|poem|essa[iy]", d) \
                and not re.search(r"film|series|série|album|character|personnage|episode|game|jeu", re.sub(r"(book|novel) series", "", d)):
            return x["labels"][toward]["value"]
    return None


def norm_q(s):
    return re.sub(r'["()*?\\]', " ", s)


def _forms(title):
    """The whole title, then without the series stuck in front, then without a plain subtitle ("X : roman")."""
    p = [x.strip() for x in re.split(r"\s*:\s+|\s+[-–|]\s+", title) if x.strip()]
    f = [title]
    if len(p) > 1:
        f.append(p[-1])
        if len(p[-1].split()) < 3 or re.search(r"roman|prix|thriller|édition|bestseller|phénomène|nouveauté", p[-1], re.I):
            f.append(p[0])
    return f


def translate_title(title, author, toward):
    """The title of the book in the other language, or None if no source knows it."""
    a, outage = text.surname(author), None
    for t in _forms(title):
        for source in (_bnf, _wikidata) if toward == "en" else (_wikidata,):
            try:
                r = source(t, a) if source is _bnf else source(t, a, toward)
                if r:
                    return r[0].upper() + r[1:]
            except (OSError, ValueError, KeyError) as e:
                outage = e
    if outage:
        raise Refusal(T("The English title could not be checked, try again in a moment.")) from outage
    return None


_wiki_turn, _wiki_last, PAUSE = threading.Lock(), [0.0], 4


def _wiki(action, **q):
    """Wikidata refuses bursts: one call every 4 seconds, so never while a person is waiting."""
    for trial in (1, 2):
        with _wiki_turn:
            time.sleep(max(0, _wiki_last[0] + PAUSE - time.time()))
            _wiki_last[0] = time.time()
        try:
            return json.loads(web(f"{WIKIDATA}?format=json&action={action}&" + urllib.parse.urlencode(q), 15))
        except urllib.error.HTTPError as e:
            if e.code != 429 or trial == 2:
                raise
            s = e.headers.get("Retry-After") or ""
            time.sleep(min(60, int(s) if s.isdigit() else 20) + 1)


def _links(e, p):
    """[(value, order number)] of a Wikidata property."""
    out = []
    for c in e.get("claims", {}).get(p, []):
        v = c["mainsnak"].get("datavalue", {}).get("value")
        o = [x.get("datavalue", {}).get("value") for x in c.get("qualifiers", {}).get("P1545", [])]
        if isinstance(v, dict) and v.get("id"):
            out.append((v["id"], int(o[0]) if o and re.fullmatch(r"[1-9]\d?", str(o[0])) else None))
    return out


NOT_A_BOOK = {"Q3331189", "Q11424", "Q61855877", "Q21191270", "Q7889"}  # edition, film, episodes, video game


def cycle(titles, author):
    """The series of a book according to Wikidata: {"names", "n", "volumes": {n: {"fr", "en"}}}, or None."""
    def labels(e):  # "mul": a name valid in every language
        d = {l: v["value"] for l, v in e.get("labels", {}).items()}
        return {l: d.get(l) or d["mul"] for l in ("fr", "en") if l in d or "mul" in d}

    def names(e):
        return {text.norm(v["value"]) for l in ("fr", "en", "mul") for v in ([e["labels"][l]] if l in e.get("labels", {}) else []) + e.get("aliases", {}).get(l, [])}
    try:
        for t in dict.fromkeys(f for t in titles for f in _forms(t)):
            r = _wiki("query", list="search", srsearch=f"{norm_q(t)} {text.surname(author)}", srlimit=8)["query"]["search"]
            ids = [x["title"] for x in r if re.fullmatch(r"Q\d+", x["title"])]
            if not ids:
                continue
            es = _wiki("wbgetentities", ids="|".join(ids), props="labels|aliases|claims", languages="fr|en|mul")["entities"]
            good = [(s, n) for i in ids if text.norm(t) in names(es[i]) and not NOT_A_BOOK & {v for v, _ in _links(es[i], "P31")}
                    for s, n in _links(es[i], "P179") if n]
            if not good:
                continue
            series, n = good[0]
            r = _wiki("query", list="search", srsearch=f"haswbstatement:P179={series}", srlimit=49)["query"]["search"]
            es = _wiki("wbgetentities", ids="|".join([series] + [x["title"] for x in r]), props="labels|claims", languages="fr|en|mul")["entities"]
            volumes = {}
            for i, e in es.items():
                k = next((n for s, n in _links(e, "P179") if s == series), None)
                if k and not NOT_A_BOOK & {v for v, _ in _links(e, "P31")}:
                    volumes.setdefault(k, labels(e))
            return {"names": labels(es[series]), "n": n, "volumes": volumes}
    except (OSError, ValueError, KeyError) as e:
        raise Refusal(T("The order of the volumes could not be checked.")) from e
    return None


def reviews(title, author, language="fr"):
    """Rating and written reviews of Apple Books readers, taken from the most rated edition of the same book."""
    country = "gb" if language == "en" else "fr"
    a = text.surname(author)
    k = text.keys(title, author)
    if not a:
        return {}
    same = [r for r in apple(f"{title} {a}", country=country) if r.get("userRatingCount") and r.get("averageUserRating") and not COMPANION.search(r.get("trackName", ""))
             and any(k & text.keys(text.split_title(r["trackName"])[0], n) for n in re.split(r"\s*[&,]\s*", r.get("artistName", "")))]
    if not same:
        return {}
    r = max(same, key=lambda r: r["userRatingCount"])
    try:
        l = json.loads(web(f"{APPLE}/{country}/rss/customerreviews/id={int(r['trackId'])}/sortby=mosthelpful/json"))["feed"].get("entry", [])
    except (OSError, ValueError, KeyError) as e:
        raise Refusal(T("Reviews are not responding, try again in a moment.")) from e
    written = []
    for x in l if isinstance(l, list) else [l]:
        try:
            t, d, n = x["title"]["label"].strip(), x["content"]["label"].strip(), int(x["im:rating"]["label"])
        except (KeyError, ValueError, TypeError):
            continue
        if len(d) >= 25 and (language == "en" or text.french(d) != -1):
            written.append({"n": min(5, max(1, n)), "t": t[:90], "d": d if len(d) <= 600 else d[:600].rsplit(" ", 1)[0] + "…"})
    written.sort(key=lambda x: len(x["d"]) < 70)  # developed reviews first, otherwise Apple's order (most helpful)
    return {"rating": r["averageUserRating"], "nb": r["userRatingCount"], "url": r.get("trackViewUrl", ""), "reviews": written[:12]}
