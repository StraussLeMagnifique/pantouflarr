"""Les titres : recherche, fiche complète d'un film ou d'une série (TMDB et demandes par Seerr, fichier et visionnages par Jellyfin), et l'envoi d'une demande."""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor

from . import langue
from .langue import T
from .services import Refus

LANGUES = {"fra": "français", "fre": "français", "eng": "anglais", "jpn": "japonais", "kor": "coréen", "spa": "espagnol", "deu": "allemand", "ger": "allemand",
           "ita": "italien", "por": "portugais", "zho": "chinois", "chi": "chinois", "rus": "russe", "ara": "arabe", "swe": "suédois", "dan": "danois", "nor": "norvégien",
           "nld": "néerlandais", "dut": "néerlandais", "pol": "polonais", "hin": "hindi", "tur": "turc"}
SEMAINE = 7 * 86400


def fichier(sources):
    """Résume un ou plusieurs fichiers vidéo."""
    if not sources:
        return None
    pistes = [[p for p in s.get("MediaStreams") or []] for s in sources]
    video = Counter(next((p.get("DisplayTitle") for p in l if p["Type"] == "Video"), None) for l in pistes).most_common(1)[0][0]

    def langues(genre):
        c = Counter(T(LANGUES.get(x, x)) for l in pistes for x in {p.get("Language") for p in l if p["Type"] == genre} if x and x != "und")
        return [k for k, _ in c.most_common(6)]
    return {"video": video, "audio": langues("Audio"), "sous": langues("Subtitle"), "taille": sum(s.get("Size") or 0 for s in sources), "nb": len(sources)}


def etat_demande(r):
    m = r.get("media") or {}
    if r["status"] == 1:
        return "attente", T("À approuver")
    if r["status"] == 3:
        return "neutre", T("Refusée")
    if r["status"] == 4:
        return "souci", T("Échec")
    if r["status"] == 5 or m.get("status") == 5:
        return "ok", T("Arrivé")
    if m.get("downloadStatus"):
        return "neutre", T("Télécharge")
    return "neutre", T("En partie arrivé") if m.get("status") == 4 else T("En recherche")


class Titres:
    def __init__(self, db, jellyfin, seerr):
        self.db, self.seerr, self.jf = db, seerr, jellyfin
        self.ouvriers = ThreadPoolExecutor(10, "titre")
        self.notes_ouvriers = ThreadPoolExecutor(3, "note")
        self.carte_verrou, self._carte = threading.Lock(), (0, {}, {})

    def jellyfin(self, chemin):
        return self.jf("GET", chemin)

    def bref(self, genre, tmdb):
        """Titre français, affiche et image large, gardés une semaine."""
        cle = f"{genre}/{tmdb}"
        r = self.db.un("SELECT contenu, quand FROM titre WHERE cle=?", cle)
        if r and time.time() - r["quand"] < SEMAINE:
            return json.loads(r["contenu"])
        try:
            x = self.seerr("GET", f"/{genre}/{tmdb}?language={langue.code}")
        except (OSError, ValueError):
            if r:
                return json.loads(r["contenu"])
            raise
        f = {"titre": x.get("title") or x.get("name") or T("Sans titre"), "affiche": x.get("posterPath"), "fond": x.get("backdropPath")}
        self.db.ecrire("INSERT OR REPLACE INTO titre VALUES(?,?,?)", cle, json.dumps(f, ensure_ascii=False), time.time())
        return f

    # --- Jellyfin
    def carte(self):
        """(genre, tmdb) -> identifiant Jellyfin, et l'inverse."""
        with self.carte_verrou:
            if time.time() - self._carte[0] > 60:
                la, inv = {}, {}
                for x in self.jellyfin("/Items?Recursive=true&IncludeItemTypes=Movie,Series&Fields=ProviderIds&EnableImages=false")["Items"]:
                    t = (x.get("ProviderIds") or {}).get("Tmdb")
                    if t and t.isdigit():
                        cle = ("tv" if x["Type"] == "Series" else "movie", int(t))
                        la.setdefault(cle, x["Id"])
                        inv[x["Id"]] = cle
                self._carte = (time.time(), la, inv)
            return self._carte[1], self._carte[2]

    def spectateur(self, u, item, serie):
        i = self.jellyfin(f"/Items?userId={u['Id']}&ids={item}&Fields=RecursiveItemCount")["Items"]
        if not i:
            return None  # bibliothèque fermée à cette personne
        d = i[0]["UserData"]
        v = {"id": u["Id"], "nom": u["Name"], "etat": "non", "quand": d.get("LastPlayedDate")}
        if not serie:
            pct = round(d.get("PlayedPercentage") or 0)
            if d.get("PlaybackPositionTicks") and pct:
                v.update(etat="encours", pct=pct)
            elif d.get("Played"):
                v["etat"] = "vu"
            return v
        total = i[0].get("RecursiveItemCount") or 0
        vus = max(0, total - (d.get("UnplayedItemCount") or 0)) if not d.get("Played") else total
        r = self.jellyfin(f"/Items?userId={u['Id']}&ParentId={item}&Recursive=true&IncludeItemTypes=Episode&SortBy=DatePlayed&SortOrder=Descending&Limit=1")["Items"]
        x = r[0] if r and r[0]["UserData"].get("LastPlayedDate") else None
        if vus or x:
            v.update(etat="vu" if total and vus >= total else "encours", vus=vus, total=total, quand=x and x["UserData"]["LastPlayedDate"],
                     dernier=x and T("S{0} É{1}", x.get('ParentIndexNumber'), x.get('IndexNumber')))
        return v

    def chez_jellyfin(self, genre, tmdb):
        item = self.carte()[0].get((genre, tmdb))
        if not item:
            return {"present": False}
        serie = genre == "tv"
        gens = [u for u in self.jellyfin("/Users") if not u["Policy"]["IsDisabled"]]
        vus = list(self.ouvriers.map(lambda u: self.spectateur(u, item, serie), gens))
        q = f"ParentId={item}&Recursive=true&IncludeItemTypes=Episode" if serie else f"ids={item}"
        eps = self.jellyfin(f"/Items?{q}&Fields=MediaSources,DateCreated")["Items"]
        eps = [x for x in eps if x.get("MediaSources")]
        saisons = Counter(x.get("ParentIndexNumber") for x in eps) if serie else {}
        return {"present": bool(eps), "item": item, "arrive": max((x["DateCreated"] for x in eps), default=None), "fichier": fichier([x["MediaSources"][0] for x in eps]),
                "la": {str(k): n for k, n in saisons.items() if k is not None}, "vus": [v for v in vus if v]}

    # --- fiche
    def chercher(self, genre, q):
        """Films ou séries de TMDB, par Seerr, avec ce qu'on en a déjà."""
        q = re.sub(r"\s+", " ", q).strip()[:100]
        if len(q) < 2:
            return []
        # la recherche de Seerr mélange films, séries et personnes : trois pages pour en garder assez du bon genre
        with ThreadPoolExecutor(3) as ex:
            pages = list(ex.map(lambda n: self.seerr("GET", f"/search?language={langue.code}&page={n}&query={urllib.parse.quote(q, safe='')}")["results"], (1, 2, 3)))
        try:
            la = self.carte()[0]
        except Exception as e:  # sans Jellyfin, l'état vient de Seerr
            print(f"recherche, jellyfin : {e}", flush=True)
            la = {}
        out = {}
        for x in (x for p in pages for x in p):
            if x.get("mediaType") != genre or x["id"] in out:
                continue
            s = (x.get("mediaInfo") or {}).get("status")
            etat = "partie" if s == 4 else "la" if (genre, x["id"]) in la or s == 5 else "demande" if s in (2, 3) else ""
            out[x["id"]] = {"genre": genre, "tmdb": x["id"], "titre": x.get("title") or x.get("name") or T("Sans titre"), "annee": (x.get("releaseDate") or x.get("firstAirDate") or "")[:4],
                            "affiche": x.get("posterPath"), "etat": etat}
        # un titre sans affiche est presque toujours une fiche vide : à la fin
        return sorted(out.values(), key=lambda x: not x["affiche"])[:30]

    def lire(self, genre, tmdb):
        j = self.ouvriers2(self.chez_jellyfin, genre, tmdb)
        x = self.seerr("GET", f"/{genre}/{tmdb}?language={langue.code}")
        info = x.get("mediaInfo") or {}
        demandes = []
        for r in sorted(info.get("requests") or [], key=lambda r: r["createdAt"], reverse=True):
            r = {**r, "media": info}
            demandes.append({"numero": r["requestedBy"]["id"], "qui": r["requestedBy"]["displayName"], "quand": r["createdAt"], "genre": etat_demande(r)[0], "etat": etat_demande(r)[1],
                             "statut": r["status"], "saisons": sorted(s["seasonNumber"] for s in r.get("seasons") or [])})
        try:
            jf = j.result(25)
        except Exception as e:
            print(f"fiche {genre}/{tmdb}, jellyfin : {type(e).__name__} {e}", flush=True)
            jf = {"present": None}
        date = x.get("releaseDate") or x.get("firstAirDate") or ""
        cr = x.get("credits") or {}
        videos = [v for v in x.get("relatedVideos") or [] if v.get("site") == "YouTube" and v.get("type") == "Trailer"]
        f = {"genre": genre, "tmdb": tmdb, "titre": x.get("title") or x.get("name"), "original": x.get("originalTitle") or x.get("originalName"), "sortie": date, "annee": date[:4],
             "duree": x.get("runtime") or (x.get("episodeRunTime") or [None])[0], "genres": [g["name"] for g in x.get("genres") or []][:4], "resume": x.get("overview") or "",
             "fond": x.get("backdropPath"), "affiche": x.get("posterPath"),
             "de": [c["name"] for c in cr.get("crew") or [] if c.get("job") == "Director"][:3] if genre == "movie" else [c["name"] for c in x.get("createdBy") or []][:3],
             "acteurs": [{"nom": c["name"], "role": c.get("character") or "", "photo": c.get("profilePath")} for c in (cr.get("cast") or [])[:12]],
             "bande": f"https://www.youtube.com/watch?v={videos[0]['key']}" if videos and re.fullmatch(r"[\w-]{5,20}", videos[0].get("key") or "") else None,
             "tmdb_note": round(x["voteAverage"], 1) if x.get("voteCount") else None, "demandes": demandes, **jf}
        encours = {s for d in demandes if d["statut"] in (1, 2) for s in d["saisons"]}
        f["demande"] = any(d["statut"] in (1, 2) for d in demandes)
        if genre == "tv":
            f["finie"] = x.get("status") in ("Ended", "Canceled")
            la, suivi = jf.get("la") or {}, {s["seasonNumber"]: s["status"] for s in info.get("seasons") or []}
            f["saisons"] = []
            for s in x.get("seasons") or []:
                n, nb, ici = s["seasonNumber"], s.get("episodeCount") or 0, la.get(str(s["seasonNumber"]), 0)
                if n == 0:
                    continue
                etat = "la" if ici and (ici >= nb or suivi.get(n) == 5) else "demandee" if n in encours or suivi.get(n) in (2, 3) else "partie" if ici else "absente"
                f["saisons"].append({"n": n, "episodes": nb, "ici": ici, "etat": etat, "annee": (s.get("airDate") or "")[:4]})
        return f

    def ouvriers2(self, f, *a):
        """Un fil à part : la fiche utilise déjà les ouvriers pour les spectateurs."""
        r = Future()

        def faire():
            try:
                r.set_result(f(*a))
            except Exception as e:
                r.set_exception(e)
        threading.Thread(target=faire, daemon=True).start()
        return r

    # --- notes
    def notes(self, genre, tmdb, autres=()):
        """Les notes que Seerr rassemble, et celles des extensions (autres : fonctions de (genre, tmdb)). Une source muette ne cache pas les autres."""
        def sur(f, *a):
            try:
                return f(*a)
            except Exception as e:
                print(f"notes {genre}/{tmdb} : {type(e).__name__} {e}", flush=True)
                return None
        film = genre == "movie"
        plus = [self.notes_ouvriers.submit(sur, f, genre, tmdb) for f in autres]
        r = sur(self.seerr, "GET", f"/movie/{tmdb}/ratingscombined" if film else f"/tv/{tmdb}/ratings") or {}
        rt, im = (r.get("rt") or {}, r.get("imdb") or {}) if film else (r, {})
        out = {"imdb": im.get("criticsScore"), "critiques": rt.get("criticsScore"), "public": rt.get("audienceScore")}
        out["plus"] = []
        for x in plus:
            try:
                d = x.result(25) or {}
            except TimeoutError:  # elle traîne : la note sera là à la prochaine ouverture
                d = {}
            out["plus"] += d.pop("plus", [])
            out |= d
        return out

    # --- demande
    def tvdb(self, tmdb):
        """Le numéro TVDB à joindre quand TMDB ne le donne pas encore : sans lui, Seerr efface la demande.
        None si TMDB le donne déjà, 0 si aucune correspondance n'est sûre."""
        x = self.seerr("GET", f"/tv/{tmdb}?language={langue.code}")
        if (x.get("externalIds") or {}).get("tvdbId") or (x.get("mediaInfo") or {}).get("tvdbId"):
            return None
        n = {z["tvdbId"] for z in self.seerr("GET", f"/service/sonarr/lookup/{tmdb}", delai=40) if z.get("tmdbId") == tmdb and z.get("tvdbId")}
        return n.pop() if len(n) == 1 else 0

    def demander(self, genre, tmdb, saisons, comme):
        """Demande avec les droits du membre numéro `comme`. Rend vrai si elle attend un accord."""
        corps = {"mediaType": genre, "mediaId": tmdb}
        if genre == "tv":
            corps["seasons"] = saisons
        try:
            if genre == "tv" and (n := self.tvdb(tmdb)) is not None:
                if not n:
                    raise Refus(T("Série trop récente pour être reconnue : rien n'a été demandé. Demande-la dans Seerr, qui te fera choisir la bonne."))
                corps["tvdbId"] = n
            r = self.seerr("POST", "/request", corps, comme=comme, delai=40)
        except urllib.error.HTTPError as e:
            if e.code == 409:
                raise Refus(T("Ce titre est déjà demandé."))
            if e.code == 403:  # droit de demander absent, ou quota atteint
                raise Refus(T("Seerr n'accepte pas ta demande : ton compte n'en a pas le droit, ou tu as atteint ta limite."))
            print(f"demande {genre}/{tmdb} : HTTP {e.code} {e.read()[:200]}", flush=True)
            raise Refus(T("Seerr a refusé la demande."))
        if not isinstance(r, dict) or not r.get("id"):
            raise Refus(T("Rien de nouveau à demander : c'est déjà en route."))
        print(f"demandé : {genre}/{tmdb} {saisons or ''} par {comme}", flush=True)
        return r.get("status") == 1
