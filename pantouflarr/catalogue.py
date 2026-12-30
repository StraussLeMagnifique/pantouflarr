"""Les livres qui existent : recherche et avis dans Apple Books, titres dans l'autre langue et ordre des cycles par la BnF et Wikidata.

Des services publics et sans clé. Rien n'y est envoyé d'autre que le titre et l'auteur cherchés.
"""
import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .langue import T
from . import texte
from .services import Refus

APPLE, BNF, WIKIDATA = "https://itunes.apple.com", "https://catalogue.bnf.fr/api/SRU", "https://www.wikidata.org/w/api.php"
ROBOT = "pantouflarr/1 (bibliotheque familiale)"  # la BnF et Wikidata demandent aux programmes de s'annoncer


def web(url, delai=20, maxi=8 << 20):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ROBOT}), timeout=delai) as r:
        return r.read(maxi)


GENRES = (("Jeunesse", "jeunesse enfant adolescent young children kids"), ("Science-fiction", "science-fiction fantasy fantastique"),
          ("Suspense", "policier thriller suspense horreur mystère mystery crime horror"), ("Romance", "romance sentimental"), ("BD", "bandes dessinées manga comics graphic"),
          ("Récits", "biograph mémoires histoire politique société essai actualité memoir history politics"), ("Pratique", "cuisine santé développement loisirs voyage informatique cooking health travel computers"),
          ("Classiques", "classique classics"), ("Romans", "fiction littérature roman literature"))
_frein = threading.Lock()
_derniers = []


def genre(liste):
    j = " ".join(liste or []).lower()
    return next((g for g, m in GENRES if any(x in j for x in m.split())), "Autres")


def apple(terme, attribut=None, limite=40, pays="fr"):
    """Recherche brute ; Apple tolère environ 20 appels par minute."""
    with _frein:
        t = time.time()
        _derniers[:] = [x for x in _derniers if t - x < 60]
        if len(_derniers) >= 18:
            raise Refus(T("Trop de recherches d'un coup, réessaie dans une minute."))
        _derniers.append(t)
    q = {"term": terme, "country": pays, "media": "ebook", "limit": limite}
    if attribut:
        q["attribute"] = attribut
    try:
        return json.loads(web(APPLE + "/search?" + urllib.parse.urlencode(q)))["results"]
    except (OSError, ValueError, KeyError) as e:
        raise Refus(T("Le catalogue ne répond pas, réessaie dans un instant.")) from e


ANNEXE = re.compile(r"fiche de lecture|r[ée]sum[ée]|analyse|commentaire|profil d|[ée]tude|coffret|\d+ livres|summary|workbook|guide de|extrait|lecture gratuite|collection compl|int[ée]grale", re.I)


def catalogue(terme, attribut=None, pays="fr"):
    """Livres du catalogue pour une recherche : sans doublons, éditions françaises d'abord."""
    res = apple(terme, attribut, pays=pays)
    compte = {}
    for r in res:
        for a in re.split(r"\s*[&,]\s*", r.get("artistName", "")):
            compte[a] = compte.get(a, 0) + 1
    vus = {}
    for i, r in enumerate(res):
        if not r.get("trackName") or not r.get("artworkUrl100"):
            continue
        noms = re.split(r"\s*[&,]\s*", r.get("artistName", ""))
        t, serie, tome = texte.propre(r["trackName"])
        resume = texte.sans_html(r.get("description", ""))
        fr = texte.francais(resume) if pays == "fr" else texte.anglais(resume)
        rang = i - 6 * (fr == 1) + 40 * (fr == -1)
        if ANNEXE.search(r["trackName"]) and not ANNEXE.search(terme):
            rang += 60
        voulu, qui = set(texte.norm(terme).split()), max(noms, key=lambda a: compte.get(a, 0))
        if voulu <= set(texte.norm(qui).split()):  # recherche par auteur : ses livres d'abord
            rang -= 30
        g = genre(r.get("genres"))
        rang += 8 if g == "BD" else 0
        x = {"id": f"a{r['trackId']}", "titre": t, "auteur": qui, "serie": serie, "tome": tome, "resume": resume,
             "genre": g, "image": r["artworkUrl100"].replace("100x100bb", "600x900bb"), "rang": rang}
        k = min(texte.cles(t, x["auteur"]), key=len)
        if k not in vus or rang < vus[k]["rang"]:
            vus[k] = x
    return [x for x in sorted(vus.values(), key=lambda x: x["rang"]) if x["rang"] < 60][:24]


def trouver(titre, auteur, pays="fr"):
    """Le même livre dans le catalogue, ou None si on n'est pas sûr."""
    a = texte.nom(auteur)
    if not a:
        return None
    k = texte.cle(titre, auteur)
    return next((x for x in catalogue(f"{titre} {a}", pays=pays) if x["genre"] != "BD" and k in texte.cles(x["titre"], x["auteur"])), None)


# --- titre d'un livre dans l'autre langue

def _bnf(titre, auteur):
    """Titre original anglais, d'après les notices de la Bibliothèque nationale."""
    q = f'(bib.title all "{norm_q(titre)}") and (bib.author all "{norm_q(auteur)}") and (bib.doctype any "a")'
    s = web(BNF + "?" + urllib.parse.urlencode({"version": "1.2", "operation": "searchRetrieve", "query": q,
            "recordSchema": "unimarcxchange", "maximumRecords": 30}), 15).decode("utf-8", "replace")
    voix = {}
    for r in re.findall(r"<mxc:record.*?</mxc:record>", s, re.S):
        def champ(zone, code):
            return [html.unescape(x) for d in re.findall(rf'<mxc:datafield tag="{zone}".*?</mxc:datafield>', r, re.S)
                    for x in re.findall(rf'<mxc:subfield code="{code}">([^<]*)', d)]
        if champ("101", "c")[:1] == ["eng"] and champ("454", "t") and any(texte.norm(t) == texte.norm(titre) for t in champ("200", "a")):
            t = champ("454", "t")[0].strip()
            k = texte.norm(t)
            voix.setdefault(k, [0, t])[0] += 1
    return max(voix.values())[1] if voix else None


def _wikidata(titre, auteur, vers):
    """Titre dans l'autre langue, si une œuvre porte exactement ce titre dans celle de départ."""
    de = "en" if vers == "fr" else "fr"
    u = WIKIDATA + "?format=json&action="
    trouves = json.loads(web(u + "query&" + urllib.parse.urlencode({"list": "search", "srsearch": f"{titre} {auteur}", "srlimit": 8}), 15))["query"]["search"]
    ids = [x["title"] for x in trouves if re.fullmatch(r"Q\d+", x["title"])]
    if not ids:
        return None
    e = json.loads(web(u + "wbgetentities&" + urllib.parse.urlencode({"ids": "|".join(ids), "props": "labels|aliases|descriptions", "languages": "fr|en"}), 15))["entities"]
    for i in ids:
        x = e.get(i) or {}
        noms = [v["value"] for v in ([x["labels"][de]] if de in x.get("labels", {}) else []) + x.get("aliases", {}).get(de, [])]
        d = " ".join(v["value"] for v in x.get("descriptions", {}).values()).lower()
        if vers in x.get("labels", {}) and any(texte.norm(n) == texte.norm(titre) for n in noms) and re.search(r"novel|roman|book|livre|play|pièce|stor(y|ies)|nouvelle|œuvre|literary|poem|essa[iy]", d) \
                and not re.search(r"film|series|série|album|character|personnage|episode|game|jeu", re.sub(r"(book|novel) series", "", d)):
            return x["labels"][vers]["value"]
    return None


def norm_q(s):
    return re.sub(r'["()*?\\]', " ", s)


def _formes(titre):
    """Le titre entier, puis sans le cycle collé devant, puis sans un sous-titre banal (« X : roman »)."""
    p = [x.strip() for x in re.split(r"\s*:\s+|\s+[-–|]\s+", titre) if x.strip()]
    f = [titre]
    if len(p) > 1:
        f.append(p[-1])
        if len(p[-1].split()) < 3 or re.search(r"roman|prix|thriller|édition|bestseller|phénomène|nouveauté", p[-1], re.I):
            f.append(p[0])
    return f


def traduire_titre(titre, auteur, vers):
    """Le titre du livre dans l'autre langue, ou None si aucune source ne le connaît."""
    a, panne = texte.nom(auteur), None
    for t in _formes(titre):
        for source in (_bnf, _wikidata) if vers == "en" else (_wikidata,):
            try:
                r = source(t, a) if source is _bnf else source(t, a, vers)
                if r:
                    return r[0].upper() + r[1:]
            except (OSError, ValueError, KeyError) as e:
                panne = e
    if panne:
        raise Refus(T("Le titre anglais n'a pas pu être vérifié, réessaie dans un instant.")) from panne
    return None


_wiki_tour, _wiki_vu, PAUSE = threading.Lock(), [0.0], 4


def _wiki(action, **q):
    """Wikidata refuse les rafales : un appel toutes les 4 secondes, donc jamais pendant qu'une personne attend."""
    for essai in (1, 2):
        with _wiki_tour:
            time.sleep(max(0, _wiki_vu[0] + PAUSE - time.time()))
            _wiki_vu[0] = time.time()
        try:
            return json.loads(web(f"{WIKIDATA}?format=json&action={action}&" + urllib.parse.urlencode(q), 15))
        except urllib.error.HTTPError as e:
            if e.code != 429 or essai == 2:
                raise
            s = e.headers.get("Retry-After") or ""
            time.sleep(min(60, int(s) if s.isdigit() else 20) + 1)


def _liens(e, p):
    """[(valeur, numéro d'ordre)] d'une propriété Wikidata."""
    out = []
    for c in e.get("claims", {}).get(p, []):
        v = c["mainsnak"].get("datavalue", {}).get("value")
        o = [x.get("datavalue", {}).get("value") for x in c.get("qualifiers", {}).get("P1545", [])]
        if isinstance(v, dict) and v.get("id"):
            out.append((v["id"], int(o[0]) if o and re.fullmatch(r"[1-9]\d?", str(o[0])) else None))
    return out


PAS_LIVRE = {"Q3331189", "Q11424", "Q61855877", "Q21191270", "Q7889"}  # édition, film, épisodes, jeu vidéo


def cycle(titres, auteur):
    """Le cycle d'un livre d'après Wikidata : {"noms", "n", "tomes": {n: {"fr", "en"}}}, ou None."""
    def libelles(e):  # « mul » : nom valable dans toutes les langues
        d = {l: v["value"] for l, v in e.get("labels", {}).items()}
        return {l: d.get(l) or d["mul"] for l in ("fr", "en") if l in d or "mul" in d}

    def noms(e):
        return {texte.norm(v["value"]) for l in ("fr", "en", "mul") for v in ([e["labels"][l]] if l in e.get("labels", {}) else []) + e.get("aliases", {}).get(l, [])}
    try:
        for t in dict.fromkeys(f for t in titres for f in _formes(t)):
            r = _wiki("query", list="search", srsearch=f"{norm_q(t)} {texte.nom(auteur)}", srlimit=8)["query"]["search"]
            ids = [x["title"] for x in r if re.fullmatch(r"Q\d+", x["title"])]
            if not ids:
                continue
            es = _wiki("wbgetentities", ids="|".join(ids), props="labels|aliases|claims", languages="fr|en|mul")["entities"]
            bons = [(s, n) for i in ids if texte.norm(t) in noms(es[i]) and not PAS_LIVRE & {v for v, _ in _liens(es[i], "P31")}
                    for s, n in _liens(es[i], "P179") if n]
            if not bons:
                continue
            serie, n = bons[0]
            r = _wiki("query", list="search", srsearch=f"haswbstatement:P179={serie}", srlimit=49)["query"]["search"]
            es = _wiki("wbgetentities", ids="|".join([serie] + [x["title"] for x in r]), props="labels|claims", languages="fr|en|mul")["entities"]
            tomes = {}
            for i, e in es.items():
                k = next((n for s, n in _liens(e, "P179") if s == serie), None)
                if k and not PAS_LIVRE & {v for v, _ in _liens(e, "P31")}:
                    tomes.setdefault(k, libelles(e))
            return {"noms": libelles(es[serie]), "n": n, "tomes": tomes}
    except (OSError, ValueError, KeyError) as e:
        raise Refus(T("L'ordre des tomes n'a pas pu être vérifié.")) from e
    return None


def avis(titre, auteur, langue="fr"):
    """Note et avis écrits des lecteurs d'Apple Books, pris sur l'édition la plus notée du même livre."""
    pays = "gb" if langue == "en" else "fr"
    a = texte.nom(auteur)
    k = texte.cles(titre, auteur)
    if not a:
        return {}
    memes = [r for r in apple(f"{titre} {a}", pays=pays) if r.get("userRatingCount") and r.get("averageUserRating") and not ANNEXE.search(r.get("trackName", ""))
             and any(k & texte.cles(texte.propre(r["trackName"])[0], n) for n in re.split(r"\s*[&,]\s*", r.get("artistName", "")))]
    if not memes:
        return {}
    r = max(memes, key=lambda r: r["userRatingCount"])
    try:
        l = json.loads(web(f"{APPLE}/{pays}/rss/customerreviews/id={int(r['trackId'])}/sortby=mosthelpful/json"))["feed"].get("entry", [])
    except (OSError, ValueError, KeyError) as e:
        raise Refus(T("Les avis ne répondent pas, réessaie dans un instant.")) from e
    ecrits = []
    for x in l if isinstance(l, list) else [l]:
        try:
            t, d, n = x["title"]["label"].strip(), x["content"]["label"].strip(), int(x["im:rating"]["label"])
        except (KeyError, ValueError, TypeError):
            continue
        if len(d) >= 25 and (langue == "en" or texte.francais(d) != -1):
            ecrits.append({"n": min(5, max(1, n)), "t": t[:90], "d": d if len(d) <= 600 else d[:600].rsplit(" ", 1)[0] + "…"})
    ecrits.sort(key=lambda x: len(x["d"]) < 70)  # les avis développés d'abord, sinon l'ordre d'Apple (les plus utiles)
    return {"note": r["averageUserRating"], "nb": r["userRatingCount"], "url": r.get("trackViewUrl", ""), "avis": ecrits[:12]}
