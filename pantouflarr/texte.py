"""Textes et choix : normalisation des titres, tri du catalogue Apple Books, choix du fichier à télécharger."""
import html
import re
import unicodedata

VIDES = set("le la les l un une des du de d et a au aux en the of and an".split())
LANG_FR = {"fr", "french", "vf", "francais", "vff", "multi", "truefrench", "fre", "fra"}
LANG_AUTRE = {"en", "eng", "english", "vo", "german", "ger", "deutsch", "de-de", "es", "spanish", "castellano", "ita", "italian",
              "nl", "dutch", "por", "portuguese"}
LANG_EN = {"en", "eng", "english", "vo", "anglais", "anglaise"}
LANG_TIERS = (LANG_AUTRE - LANG_EN) | {"svenska", "swedish", "rus", "russian", "polish", "italiano", "espanol", "deutsche", "nederlands", "portugues", "hindi"}
BRUIT_EN = {"by", "novel", "book", "ebook", "penguin", "classics", "classic", "kindle", "unabridged", "clean", "mo", "publishers", "international", "bestseller"}
PACK_EN = {"series", "trilogy", "books", "boxset", "box", "omnibus", "bundle", "summary", "workbook", "guide", "study", "sampler", "booklet"}
FORMATS = {"epub", "epub3", "mobi", "azw3", "azw", "kf8", "pdf"}
AUDIO = {"mp3", "m4b", "m4a", "aac", "audio", "audiobook", "audiobooks", "audiolivre", "flac", "kb", "kbps"}
BD = {"cbz", "cbr", "bd", "comics", "manga", "graphique"}
PACK = {"integrale", "pack", "coffret", "collection", "bibliographie", "complete", "oeuvres", "trilogie", "tomes", "livres", "ebooks",
        "romans", "recueil", "anthologie"}
BRUIT = {"ebook", "ebk", "livre", "roman", "retail", "notag", "tag", "ed", "edition", "editions", "folio", "poche", "cycle", "saga",
         "serie", "tome", "vol", "volume", "scan", "ocr", "v1", "v2", "v3", "v5", "version", "corrige", "relu", "nouvelle",
         "traduction", "sf", "web", "repack", "proper", "fixe", "reflow", "sw", "alexandriz", "team"}


def norm(s):
    s = unicodedata.normalize("NFD", (s or "").lower().replace("œ", "oe").replace("æ", "ae"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def mots(titre):
    """Mots qui comptent dans un titre ; tous si le titre n'est fait que de petits mots (« Ça »)."""
    m = norm(titre).split()
    return [x for x in m if x not in VIDES] or m


def nom(auteur):
    m = norm(re.split(r"\s*(?:&|,| et )\s*", auteur or "")[0]).split()
    return m[-1] if m else ""


def cle(titre, auteur):
    return norm(titre) + "|" + nom(auteur)


def cles(titre, auteur):
    """Clés d'un livre avec et sans sous-titre : « X - Prix Pulitzer » ou « X : roman » est le même livre que « X »."""
    return {cle(titre, auteur), cle(re.split(r"\s+[-–:|]\s+|\s*:\s+|\s*\(", titre)[0] or titre, auteur)}


def propre(titre):
    """(titre, série, tome) à partir d'un titre de boutique ou de fichier."""
    t = re.sub(r"\s+", " ", html.unescape(titre or "")).strip()
    t = re.sub(r"\s*[\(\[](?:enhanced|french|kindle|nouvelle|édition|edition|essais|roman|ebook|n\.? ?éd)[^\)\]]*[\)\]]", "", t, flags=re.I).strip()
    t = re.sub(r"\s*[\(\[,-]?\s*(?:nouvelle traduction|traduit|texte intégral)[\)\]]?$", "", t, flags=re.I).strip() or t
    t = re.sub(r",?\s*partie\s+[\wIVX]+\s*(?=\))", "", t, flags=re.I)
    m = re.match(r"^(.*?)\s*[\(\[,-]?\s*\b(?:tome|t\.|livre|vol\.?)\s*(\d{1,2})\s*[\)\]]?\s*[-:–,]\s*(.+)$", t, re.I)
    if m and m[1] and m[3]:
        return m[3].strip(), m[1].strip(" -:,("), int(m[2])
    m = re.match(r"^(.+?)\s*[\(\[]([^()\[\]]*[^()\[\]\s,:-])\s*[,:-]?\s*\b(?:tome|t\.|livre|vol\.?)\s*(\d{1,2})\s*[\)\]]$", t, re.I)  # « Titre (Cycle, tome 2) »
    if m:
        return m[1].strip(), m[2].strip(), int(m[3])
    m = re.match(r"^(.+?)\s*[-,:(]\s*(?:tome|t\.|livre|vol\.?)\s*(\d{1,2})\s*\)?$", t, re.I)
    if m:
        return f"{m[1].strip()}, tome {int(m[2])}", m[1].strip(), int(m[2])
    return t, None, None


def numero(titre):
    """(cycle, tome) quand le numéro est collé au nom : « Blackwater 2 – La Digue », « … [ Millénium 2 ] »."""
    m = re.match(r"^(\D+?) (\d{1,2})\s*[-–:]\s", titre or "") or re.search(r"\[\s*(\D+?) (\d{1,2})\s*\]$", titre or "")
    return (m[1].strip(), int(m[2])) if m else (None, None)


def morceaux(titre):
    """Toutes les façons de nommer un livre du catalogue : le titre entier et chacune de ses parties."""
    p = re.split(r"\s+[-–|]\s+|\s*:\s+|\s*[\(\[\]\)]\s*", titre or "")
    return {norm(titre)} | {re.sub(r"^(?:tome|t|livre|vol) ?\d+ ", "", norm(x)) for x in p} - {""}


def titre_calibre(titre):
    m = re.match(r"^(.+?) - (\d{1,2}) - (\D.*)$", titre or "")  # « Harry Potter - 4 - The Goblet of Fire »
    if m:
        return m[3].strip(), m[1].strip(), int(m[2])
    t, serie, tome = propre(re.sub(r"^\d{1,3}\s*-\s*(?=\D)", "", titre or ""))
    t = re.sub(r"\s*\([^)]*\)", "", t).strip() or t
    court = re.split(r"\s+: |\s+- ", t)[0].strip()
    return (court if len(court) > 3 else t), serie, tome


def auteur_calibre(noms):
    out = []
    for n in noms:
        n = n.replace("|", ",")
        if n.count(",") == 1:
            a, b = (x.strip() for x in n.split(","))
            n = f"{b} {a}" if b else a
        out.append(n)
    return ", ".join(out[:2])


FR = set("le la les des une est dans qui son sa ses pour sur avec pas plus ce cette il elle un du et au que par".split())


EN = set("the of and to in is was he she it that his her with for as on at by from but not they you had have this who be an are when".split())


def francais(texte):
    """1 : français, 0 : on ne sait pas, -1 : autre langue."""
    m = re.findall(r"[a-zàâçéèêëîïôûùü]+", (texte or "").lower())
    if len(m) < 12:
        return 0
    return 1 if sum(x in FR for x in m) / len(m) > .16 else -1


def sans_html(s, n=700):
    for _ in range(2):  # certains résumés contiennent du HTML échappé deux fois
        s = re.sub(r"(?i)<br\s*/?>|</p>", "\n", s or "")
        s = html.unescape(re.sub(r"</?[a-zA-Z][^>]*>", " ", s))
    s = re.sub(r"[ \t\xa0]+", " ", re.sub(r"\s*\n\s*", "\n", s)).strip()
    if len(s) > n:
        coupe = s[:n]
        fin = max(coupe.rfind(". "), coupe.rfind("! "), coupe.rfind("? "), coupe.rfind(".\n"))
        s = coupe[:fin + 1] if fin > n // 2 else coupe.rsplit(" ", 1)[0] + "…"
    return s


def anglais(texte):
    """1 : anglais, 0 : on ne sait pas, -1 : autre langue."""
    m = re.findall(r"[a-zàâçéèêëîïôûùü]+", (texte or "").lower())
    if len(m) < 12:
        return 0
    return 1 if sum(x in EN for x in m) / len(m) > .16 else -1


def note(rel, titre, auteur, serie=None, tome=None, langue="fr", autre_titre=None):
    """Note d'un résultat de recherche pour ce livre, ou (None, raison) s'il ne faut pas le prendre.
    autre_titre : en anglais, le titre français, pour repérer un fichier dont le nom ne dit pas la langue."""
    en, dite = langue == "en", norm(str(rel.get("language") or ""))  # la langue annoncée par la source, quand elle la connaît
    brut = rel.get("title") or ""
    r = norm(re.sub(r"-[A-Za-z0-9]{2,14}\s*$", " ", brut)).split()
    ens, extra = set(r), rel.get("extra") or {}
    m = re.match(r"^(.+), tome (\d+)$", titre)  # un tome sans titre propre : son numéro doit être là
    if m:
        titre, tome = m[1], int(m[2])
        if not ens & {str(tome), f"{tome:02d}", f"t{tome}", f"t{tome:02d}"}:
            return None, "autre tome"
    voulu, qui = mots(titre), nom(auteur)
    if dite and dite not in ("multi", "unknown") and not dite.startswith("en" if en else "fr"):
        return None, "autre langue"
    if ens & AUDIO:
        return None, "audio"
    if ens & BD and not set(voulu) & BD:
        return None, "bande dessinée"
    if (ens & (PACK | PACK_EN if en else PACK)) - set(norm(titre).split()):
        return None, "lot de livres"
    dit = ens - set(norm(titre).split())  # « en » ou « vo » peuvent faire partie du titre
    if en:
        if dit & (LANG_TIERS | LANG_FR - {"multi"}) and not dit & (LANG_EN - {"en"}):
            return None, "autre langue"
        if not dite and not dit & (LANG_EN - {"en"}) and sorted(norm(autre_titre).split()) == sorted(norm(titre).split()):
            return None, "langue inconnue"  # même titre dans les deux langues : rien ne dit laquelle c'est
    elif ens & LANG_AUTRE and not ens & LANG_FR:
        return None, "autre langue"
    manque = [m for m in voulu if m not in ens]
    if manque and len(manque) / len(voulu) > .15:
        return None, "autre titre"
    if qui and qui not in ens and qui not in norm(str(extra.get("author") or "")).split():
        return None, "auteur absent"
    if rel.get("seeders") == 0:
        return None, "aucune source"
    connu = set(norm(titre).split()) | set(norm(auteur).split()) | set(norm(serie).split()) | VIDES | BRUIT | FORMATS | (LANG_EN | BRUIT_EN if en else LANG_FR)
    reste = [x for x in r if x not in connu]
    chiffres = [int(x) for x in reste if x.isdigit() and int(x) < 60]
    lettres = [x for x in reste if not x.isdigit() and len(x) > 1 and not re.fullmatch(r"t\d+|\d+\w{1,2}", x)]
    if len(voulu) == 1 and ens & {"cycle", "saga", "serie"} and tome not in chiffres:
        return None, "série entière"
    if len(voulu) == 1 and (lettres or any(c > 1 and c != tome for c in chiffres)):
        return None, "autre livre du même nom"
    if len(voulu) == 2 and len(lettres) > 2 or len(lettres) > 6:
        return None, "titre trop différent"
    taille = rel.get("size_bytes") or 0
    if taille > 150e6:
        return None, "trop gros"
    fmt = next((f for f in ("epub", "azw3", "mobi", "pdf") if f in ens or f in str(rel.get("format") or "").lower()), None)
    if "epub3" in ens:
        fmt = "epub"
    n = {"epub": 40, "azw3": 14, "mobi": 10, None: 5, "pdf": -10}[fmt]
    n += min(5 if rel.get("seeders") is None else rel["seeders"], 20) / 2 - 3 * len(lettres) - 8 * len(manque)
    n += 6 if ens & (LANG_EN - {"en"} if en else LANG_FR) else 0
    n -= 25 if en and len(ens & {"epub", "mobi", "azw3", "pdf"}) > 1 else 0  # lot de formats : Calibre en ferait plusieurs livres
    n += 5 if tome and tome in chiffres else 0
    n -= 10 if taille > 30e6 else 0
    return n, fmt


def choisir(releases, titre, auteur, serie=None, tome=None, deja=(), langue="fr", autre_titre=None):
    bons = []
    for r in releases:
        if r.get("source_id") in deja:
            continue
        n, _ = note(r, titre, auteur, serie, tome, langue, autre_titre)
        if n is not None:
            bons.append((n, r))
    return max(bons, key=lambda x: x[0])[1] if bons else None
