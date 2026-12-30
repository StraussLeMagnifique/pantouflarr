"""Ce que chacun vient de regarder, à enregistrer et à noter dans Letterboxd ou Refract.

Letterboxd : seulement un lien vers son appli iPhone, ouverte avec tout déjà rempli (https://github.com/Letterboxd/letterboxd-ios-x-callback-url). Le serveur
ne lit rien chez eux ; c'est la personne qui dit quand c'est fait. Refract a une API ouverte à tous : chacun y crée une clé, gardée ici et jamais renvoyée à la page.
Une extension peut ajouter un autre journal : une classe qui hérite de `Suivi` et change `vers`, `resume`, `relier`, `relire`, `deja`, `pour_fiche` et `completer`.
`qui` : identifiant Jellyfin de la personne.
"""
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from .langue import T
from .services import Refus

PAUSE = 60
RECENT = 7 * 86400  # au premier passage, ce qui a été vu cette semaine est proposé, sans sonner
GARDE = 21 * 86400  # au-delà, on ne propose plus
REVU = 3 * 3600  # rouvrir un titre déjà vu dans la foulée n'est pas le revoir
CALME = {"movie": 60, "tv": 600}  # une soirée de série ne sonne qu'une fois
EN_BLOC = 12  # autant d'épisodes d'un coup : cochés à la main comme vus, pas regardés
ZERO = "00000000-0000-0000-0000-000000000000"


def instant(s):
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", s or "")
    return datetime.fromisoformat(m[1]).replace(tzinfo=timezone.utc).timestamp() if m else 0


class Suivi:
    refract_url, noms = "https://getrefract.app/v1", {"letterboxd": "Letterboxd", "refract": "Refract"}

    def __init__(self, db, jellyfin, fuseau, carte, jouent, titre, liste, envoyer, anglais):
        """carte() : identifiant Jellyfin -> (genre, tmdb) ; jouent() : {(nom, genre, tmdb)} lus en ce moment ; titre(genre, tmdb) : fiche brève ;
        liste([1, 2]) : « Épisodes 1 et 2 » ; anglais(tmdb) : le titre du film que Letterboxd connaît."""
        self.db, self.jellyfin, self.fuseau, self.carte, self.jouent, self.titre = db, jellyfin, fuseau, carte, jouent, titre
        self.liste, self.envoyer, self.anglais, self.titres_anglais, self.un_seul = liste, envoyer, anglais, {}, threading.Lock()

    def jour(self, t):
        """Jour du visionnage. Un film fini à 1 h du matin est celui de la veille au soir."""
        return (datetime.fromtimestamp(t, self.fuseau) - timedelta(hours=4)).date().isoformat()

    # --- comptes reliés
    def compte(self, qui):
        return self.db.un("SELECT * FROM compte WHERE qui=?", qui) or {"qui": qui, "letterboxd": None, "refract": None, "rappel": 1, "debut": None}

    def resume(self, qui):
        c = self.compte(qui)
        return {"letterboxd": bool(c["letterboxd"]), "refract": bool(c["refract"]), "rappel": bool(c["rappel"])}

    def poser(self, qui, champ, valeur):
        assert champ.isalpha()
        with self.db.verrou, self.db.c:
            self.db.c.execute("INSERT OR IGNORE INTO compte(qui) VALUES(?)", (qui,))
            self.db.c.execute(f"UPDATE compte SET {champ}=? WHERE qui=?", (valeur, qui))

    def oublier(self, qui):
        for t in ("compte", "vu", "donnee"):
            self.db.ecrire(f"DELETE FROM {t} WHERE qui=?", qui)

    def relier(self, qui, d):
        quoi = d.get("quoi")
        if quoi == "rappel":
            return self.poser(qui, "rappel", int(d.get("on") is True))
        v = str(d.get("valeur") or "").strip()
        if quoi == "letterboxd":
            return self.poser(qui, "letterboxd", "-" if v else None)
        if quoi == "refract":
            if not v:
                self.db.ecrire("DELETE FROM donnee WHERE qui=?", qui)
                return self.poser(qui, "refract", None)
            if not re.fullmatch(r"rfk_[\w-]{4,200}", v, re.A):
                raise Refus(T("La clé Refract commence par « rfk_ ». Copie-la en entier."))
            # suppressions sans objet : elles ne touchent à rien, et disent si la clé a le droit d'écrire
            for methode, chemin, droit in (("GET", "/search/tmdb/603?type=movie", "library:read"), ("DELETE", f"/history/movies/{ZERO}", "history:write"), ("DELETE", f"/ratings/movies/{ZERO}", "ratings:write")):
                try:
                    self.refract(v, methode, chemin)
                except urllib.error.HTTPError as e:
                    if e.code == 401:
                        raise Refus(T("Refract ne reconnaît pas cette clé. Copie-la en entier, ou crée-en une nouvelle."))
                    if e.code == 403:
                        raise Refus(T("Il manque à cette clé le droit « {0} ». Crée-en une nouvelle avec les trois droits.", droit))
                    if e.code != 404:
                        raise Refus(T("Refract ne répond pas pour l'instant, réessaie plus tard."))
                except OSError:
                    raise Refus(T("Refract ne répond pas pour l'instant, réessaie plus tard."))
            self.poser(qui, "refract", v)
            threading.Thread(target=self.essayer, args=(self.passer,), daemon=True).start()
            return
        raise Refus(T("Compte inconnu."))

    def essayer(self, f, *a):
        try:
            return f(*a)
        except Exception as e:
            print(f"suivi, {f.__name__} : {type(e).__name__} {e}", flush=True)

    # --- ce qu'un autre journal peut changer
    def vers(self, c, genre):
        """Où ce genre se note pour ce compte, une clé de `noms`, ou None."""
        return "letterboxd" if genre == "movie" and c["letterboxd"] else "refract" if c["refract"] else None

    def relire(self, qui, force=False):
        """Relit le journal de la personne, s'il est tenu ailleurs."""

    def deja(self, qui, tmdb):
        """Ce film est-il déjà dans son journal ?"""
        return False

    def completer(self, qui, l):
        """Dernière main sur la liste des titres à noter : le nom sous lequel Letterboxd cherche le film."""
        return [x | {"nom": self.nom_anglais(x["tmdb"]) or x["titre"]} if x["vers"] == "letterboxd" else x for x in l]

    def nom_anglais(self, tmdb):
        if tmdb not in self.titres_anglais and (n := self.essayer(self.anglais, tmdb)):
            self.titres_anglais[tmdb] = n
        return self.titres_anglais.get(tmdb)

    def finir(self, qui, cles, etat, quand=None):
        for c in cles:
            self.db.ecrire("UPDATE vu SET etat=?, fini=?, dit=COALESCE(dit,?) WHERE qui=? AND cle=? AND quand=COALESCE(?,quand)", etat, time.time(), time.time(), qui, c, quand)

    # --- Refract
    def refract(self, cle, methode, chemin, corps=None, **entetes):
        h = {"Authorization": f"Bearer {cle}", "Accept": "application/json", "User-Agent": "pantouflarr/1", **{k.replace("_", "-"): v for k, v in entetes.items()}}
        if corps is not None:
            h["Content-Type"] = "application/json"
        r = urllib.request.Request(self.refract_url + chemin, None if corps is None else json.dumps(corps).encode(), h, method=methode)
        with urllib.request.urlopen(r, timeout=15) as f:
            brut = f.read()
        return json.loads(brut) if brut else None

    def episode(self, cle, tmdb, s, n):
        """(identifiant de la série, saison, épisode) chez Refract, qui compte comme TMDB ; Sonarr compte comme TheTVDB."""
        for ordre in ("tvdb", "tmdb"):
            d = self.refract(cle, "GET", f"/search/tmdb/{tmdb}?" + urllib.parse.urlencode({"type": "episode", "season": s, "number": n, "numbering": ordre}))["data"]
            if d:
                return d[0]["show"]["ids"]["refract"], d[0]["episode"]["season"], d[0]["episode"]["number"]
        raise Refus(T("Refract ne connaît pas encore l'épisode {0} de la saison {1}.", n, s))

    def envoyer_refract(self, qui, cle, notes):
        """Enregistre le visionnage puis la note. notes : {"2/4": 7} par épisode, "serie" pour la série, "film" pour un film."""
        jeton, (genre, tmdb) = self.compte(qui)["refract"], cle.split("/")
        l = [x for x in self.a_noter(qui) if "/".join(x["cle"].split("/")[:2]) == cle]
        if not jeton or not l:
            raise Refus(T("Il n'y a plus rien à enregistrer pour ce titre."))
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            if genre == "movie":
                d = self.refract(jeton, "GET", f"/search/tmdb/{tmdb}?type=movie")["data"]
                if not d:
                    raise Refus(T("Refract ne connaît pas encore ce film."))
                i, x = d[0]["ids"]["refract"], l[0]
                # même visionnage, même clé : un nouvel essai après une coupure ne l'enregistre pas deux fois
                self.refract(jeton, "POST", "/history/movies", {"movie_id": i, "watched_at": iso(x["quand"])}, Idempotency_Key='"%s"' % hashlib.sha256(f"{qui}|{cle}|{x['quand']}".encode()).hexdigest()[:36])
                if notes.get("film"):
                    self.refract(jeton, "PUT", f"/ratings/movies/{i}", {"value": notes["film"]})
                    self.retenir(qui, cle, notes["film"])
                return self.finir(qui, [x["cle"]], "fait", x["quand"])
            serie = None
            for x in l:
                s, n = x["cle"].split("/")[2:]
                serie, s2, n2 = self.episode(jeton, tmdb, s, n)
                self.refract(jeton, "PUT", f"/history/episodes/{serie}/{s2}/{n2}", {"watched_at": iso(x["quand"])})
                if notes.get(f"{s}/{n}"):
                    self.refract(jeton, "PUT", f"/ratings/episodes/{serie}/{s2}/{n2}", {"value": notes[f"{s}/{n}"]})
                if x is not l[-1]:
                    self.finir(qui, [x["cle"]], "fait", x["quand"])
            if notes.get("serie"):
                self.refract(jeton, "PUT", f"/ratings/shows/{serie}", {"value": notes["serie"]})
                self.retenir(qui, cle, notes["serie"])
            self.finir(qui, [l[-1]["cle"]], "fait", l[-1]["quand"])
        except urllib.error.HTTPError as e:
            print(f"refract {cle} : HTTP {e.code} {e.read()[:200]}", flush=True)
            raise Refus(T("Refract refuse ta clé. Crée-en une nouvelle et remets-la dans ton profil.") if e.code in (401, 403) else T("Refract n'a pas tout enregistré, réessaie dans un instant."))
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"refract {cle} : {type(e).__name__} {e}", flush=True)
            raise Refus(T("Refract n'a pas tout enregistré, réessaie dans un instant."))

    # --- depuis la fiche : un titre vu il y a longtemps, ici ou ailleurs
    def retenir(self, qui, cle, note):
        self.db.ecrire("INSERT OR REPLACE INTO donnee VALUES(?,?,?)", qui, cle, note)

    def pour_fiche(self, qui, genre, tmdb, relire=False):
        """Où ce titre se note, et la dernière note donnée d'ici (sur 10)."""
        vers = self.vers(self.compte(qui), genre)
        d = self.db.un("SELECT note FROM donnee WHERE qui=? AND cle=?", qui, f"{genre}/{tmdb}") if vers == "refract" else None
        return {"vers": vers, "note": d and d["note"], **({"nom": self.nom_anglais(tmdb)} if vers == "letterboxd" else {})}

    def noter_seul(self, qui, cle, note):
        """La note sans toucher à l'historique : le titre a déjà été vu, peut-être déjà enregistré."""
        jeton, (genre, tmdb) = self.compte(qui)["refract"], cle.split("/")
        if self.vers(self.compte(qui), genre) != "refract":
            raise Refus(T("Relie Refract dans ton profil pour noter ce titre."))
        if type(note) is not int or not 1 <= note <= 10:
            raise Refus(T("Choisis une note."))
        try:
            d = self.refract(jeton, "GET", f"/search/tmdb/{tmdb}?type={'movie' if genre == 'movie' else 'show'}")["data"]
            if not d:
                raise Refus(T("Refract ne connaît pas encore ce titre."))
            self.refract(jeton, "PUT", f"/ratings/{'movies' if genre == 'movie' else 'shows'}/{d[0]['ids']['refract']}", {"value": note})
        except urllib.error.HTTPError as e:
            print(f"refract {cle} : HTTP {e.code} {e.read()[:200]}", flush=True)
            raise Refus(T("Refract refuse ta clé. Crée-en une nouvelle et remets-la dans ton profil.") if e.code in (401, 403) else T("La note n'est pas passée, réessaie dans un instant."))
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"refract {cle} : {type(e).__name__} {e}", flush=True)
            raise Refus(T("La note n'est pas passée, réessaie dans un instant."))
        self.retenir(qui, cle, note)

    # --- ce qui vient d'être vu
    def relever(self, c, u, t):
        qui, debut = c["qui"], c["debut"]
        l = self.jellyfin("GET", f"/Items?userId={u['Id']}&Recursive=true&IncludeItemTypes=Movie,Episode&Filters=IsPlayed&SortBy=DatePlayed&SortOrder=Descending&Limit=100&EnableImages=false")["Items"]
        inv, connus, neufs = self.carte(), {x["cle"]: x for x in self.db.tous("SELECT * FROM vu WHERE qui=?", qui)}, []
        for x in l:
            quand, serie = instant(x["UserData"].get("LastPlayedDate")), x["Type"] == "Episode"
            cle, n = inv.get(x.get("SeriesId") if serie else x["Id"]), (x.get("ParentIndexNumber"), x.get("IndexNumber"))
            if not cle or not quand or serie and None in n:
                continue
            cle = "/".join(map(str, cle + n if serie else cle))
            k = connus.get(cle)
            if k and quand <= k["quand"] + REVU or cle in {y[0] for y in neufs}:
                continue
            neufs.append((cle, quand, bool(k)))
        groupes = {}
        for cle, *_ in neufs:
            g = "/".join(cle.split("/")[:2])
            groupes[g] = groupes.get(g, 0) + 1
        for cle, quand, revu in neufs:
            g = "/".join(cle.split("/")[:2])
            vieux = quand < (debut or t) - RECENT or debut and groupes[g] > EN_BLOC and cle.startswith("tv/")
            revu = revu or bool(cle.startswith("movie/") and self.deja(qui, int(cle.split("/")[1])))
            self.db.ecrire("INSERT OR REPLACE INTO vu VALUES(?,?,?,?,?,?,?,NULL)", qui, cle, quand, t, None if debut and not vieux else t, "ancien" if vieux else "noter", int(revu))
        if not debut:
            self.poser(qui, "debut", t)
        return any(c.startswith("movie/") for c, *_ in neufs)

    def a_noter(self, qui):
        """Du plus récent au plus ancien titre ; les épisodes dans l'ordre."""
        c = self.compte(qui)
        l = [x for x in self.db.tous("SELECT * FROM vu WHERE qui=? AND etat IN ('noter','ouvert') AND quand>? ORDER BY quand", qui, time.time() - GARDE) if self.vers(c, x["cle"].split("/")[0])]
        return sorted(l, key=lambda x: [int(n) for n in x["cle"].split("/")[1:]])

    def annoncer(self, c, nom, jouent, t):
        g = {}
        for x in self.db.tous("SELECT * FROM vu WHERE qui=? AND dit IS NULL AND etat='noter' ORDER BY quand", c["qui"]):
            g.setdefault(tuple(x["cle"].split("/")[:2]), []).append(x)
        for (genre, tmdb), l in g.items():
            vers = self.vers(c, genre)
            if vers and c["rappel"] and t - l[0]["detecte"] < 86400:
                if (nom, genre, int(tmdb)) in jouent:
                    for x in l:  # toujours devant : le calme se compte à partir de la fin
                        self.db.ecrire("UPDATE vu SET detecte=? WHERE qui=? AND cle=?", t, c["qui"], x["cle"])
                    continue
                if t - max(x["detecte"] for x in l) < CALME[genre]:
                    continue
                ou = self.noms[vers]
                if genre == "movie":
                    texte = T("Tu viens de le voir. Enregistre-le et note-le dans {0}.", ou)
                else:
                    s = {}
                    for x in l:
                        s.setdefault(int(x["cle"].split("/")[2]), []).append(int(x["cle"].split("/")[3]))
                    texte = " ".join(T("Saison {0}, {1}{2}.", k, self.liste(v)[0].lower(), self.liste(v)[1:]) for k, v in sorted(s.items())) + T(" À enregistrer et noter dans {0}.", ou)
                if not self.envoyer(self.titre(genre, int(tmdb))["titre"], texte, f"vu:{genre}/{tmdb}", lien="#noter", jf=c["qui"]):
                    continue
            for x in l:
                self.db.ecrire("UPDATE vu SET dit=? WHERE qui=? AND cle=? AND quand=?", t, c["qui"], x["cle"], x["quand"])

    def passer(self, t=None):
        with self.un_seul:
            t = t or time.time()
            comptes = [c for c in self.db.tous("SELECT * FROM compte") if self.vers(c, "movie") or self.vers(c, "tv")]
            if not comptes:
                return
            gens, jouent = self.jellyfin("GET", "/Users"), self.jouent()
            for c in comptes:
                u = next((u for u in gens if u["Id"] == c["qui"]), None)
                if not u:
                    if gens:  # compte supprimé : sa clé et son historique partent avec
                        self.oublier(c["qui"])
                    continue
                try:
                    film = self.relever(c, u, t)
                    self.essayer(self.relire, c["qui"], film)  # déjà enregistré par la personne : ne pas sonner
                    self.annoncer(c, u["Name"], jouent, t)
                except Exception as e:
                    print(f"suivi de {u['Name']} : {type(e).__name__} {e}", flush=True)

    # --- page
    def faits(self, qui, c):
        """Ce qui vient d'être enregistré et se montre encore un moment."""
        return []

    def lister(self, qui):
        c = self.compte(qui)
        g = {}
        for x in self.a_noter(qui) + self.faits(qui, c):
            g.setdefault("/".join(x["cle"].split("/")[:2]), []).append(x)
        out = []
        for cle, l in g.items():
            genre, tmdb = cle.split("/")
            f = self.essayer(self.titre, genre, int(tmdb)) or {"titre": T("Titre indisponible"), "affiche": None}
            quand, vers = max(x["quand"] for x in l), self.vers(c, genre)
            x = {"cle": cle, "genre": genre, "tmdb": int(tmdb), "titre": f["titre"], "affiche": f["affiche"], "quand": datetime.fromtimestamp(quand, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "jour": self.jour(quand),
                 "vers": vers, "revu": bool(l[0]["revu"]), "ouvert": l[0]["etat"] == "ouvert", "fait": l[0]["etat"] == "fait"}
            if genre == "tv":
                x["episodes"] = [[int(n) for n in y["cle"].split("/")[2:]] for y in l]
            out.append(x)
        return sorted(sorted(self.completer(qui, out), key=lambda x: x["quand"], reverse=True), key=lambda x: x["fait"])

    def agir(self, qui, d):
        cle, quoi = str(d.get("cle")), d.get("quoi")
        if not re.fullmatch(r"(movie|tv)/\d{1,9}", cle):
            raise Refus(T("Titre inconnu."))
        miens = [x["cle"] for x in self.a_noter(qui) if "/".join(x["cle"].split("/")[:2]) == cle]
        if quoi == "ouvert":
            self.db.ecrire("UPDATE vu SET etat='ouvert' WHERE qui=? AND cle=? AND etat='noter'", qui, cle)
        elif quoi in ("fait", "ignorer"):
            self.finir(qui, miens, "ignore")
        elif quoi == "refract":
            notes = d.get("notes") if isinstance(d.get("notes"), dict) else {}
            if not all(type(v) is int and 0 <= v <= 10 for v in notes.values()):
                raise Refus(T("Note illisible."))
            self.envoyer_refract(qui, cle, notes)
        elif quoi == "note":
            self.noter_seul(qui, cle, d.get("note"))
        else:
            raise Refus(T("Action inconnue."))

    def demarrer(self):
        def f():
            time.sleep(40)
            while True:
                self.essayer(self.passer)
                time.sleep(PAUSE)
        threading.Thread(target=f, daemon=True).start()
