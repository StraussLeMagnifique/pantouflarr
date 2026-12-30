"""Faire de la place : quand le disque sera plein, et ce qui peut partir d'après ce que chacun a regardé.

Tailles et suppressions passent par Sonarr et Radarr, les lectures viennent de Jellyfin. Avec qBittorrent, un titre n'est proposé que si son partage
obligatoire est fini, et ses torrents partent avec lui ; sans lui, seule la bibliothèque est touchée.
Dans le doute (Jellyfin ne connaît pas tout, un service ne répond pas), rien n'est proposé.
"""
import os
import shutil
import subprocess
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import langue
from .langue import T
from .services import Refus

RECENT = 60  # jours : un titre lu, ou une série suivie, depuis moins que ça n'est pas proposé
LAISSE = 90  # jours sans y revenir pour dire qu'un titre commencé est abandonné
GARDE = 900
LIMITE = 200  # propositions par genre
RAISONS = ("jamais", "vu", "laisse")


def quand(iso):
    return datetime.fromisoformat(iso[:19] + "+00:00").timestamp() if iso else 0


def go(o):
    if o >= 2**30:
        n = f"{o / 2**30:.1f}"
        return f"{n.replace('.', ',') if langue.code == 'fr' else n} {T('Go')}"
    return f"{max(1, round(o / 2**20))} {T('Mo')}"


def raison(vues, t, age):
    """vues : [(fini, commencé, dernière lecture)] par personne. Rend « jamais », « vu », « laisse » ou None."""
    actifs = [v for v in vues if v[0] or v[1]]
    dernier = max((v[2] for v in actifs), default=0)
    if age < RECENT:  # même vu tout de suite, un titre récent peut encore servir à d'autres
        return None
    if not actifs:
        return "jamais"
    if t - dernier < RECENT * 86400:
        return None
    if all(v[0] for v in actifs):
        return "vu"
    return "laisse" if t - dernier >= LAISSE * 86400 else None


def projeter(points, total):
    """points : [(jour, octets pris)]. Droite moyenne des 60 derniers jours. Rend (« pousse », « stable » ou « court », date du disque plein ou None)."""
    pts = [(time.mktime(time.strptime(j, "%Y-%m-%d")) / 86400, p) for j, p in points[-60:]]
    if len(pts) < 3:
        return "court", None
    mx, my = sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts)
    pente = sum((x - mx) * (y - my) for x, y in pts) / sum((x - mx) ** 2 for x, _ in pts)
    if pente <= 0:
        return "stable", None
    reste = max(0, total - pts[-1][1]) / pente
    return "pousse", time.strftime("%Y-%m-%d", time.localtime((pts[-1][0] + reste) * 86400)) if reste < 3 * 365 else None


def lire_quota():
    """(pris, total) d'après la commande `quota`, celle des machines partagées."""
    for ligne in subprocess.run(["quota", "-w"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL).stdout.splitlines():
        m = ligne.split()
        if len(m) >= 4 and m[0].startswith("/") and all(x.rstrip("*").isdigit() for x in m[1:4]):
            total = int(m[3]) or int(m[2])
            if total:
                return int(m[1].rstrip("*")) * 1024, total * 1024
    raise OSError(T("la commande quota ne donne rien ici"))


def en_vrac(x):
    """Un torrent sans dossier à lui : son contenu est mélangé à celui des autres, on n'y touche pas."""
    chemin, dossier = ((x.get(k) or "").rstrip("/") for k in ("content_path", "save_path"))
    return not chemin or chemin == dossier


class Place:
    def __init__(self, db, jellyfin, carte, demandes, travaux, sonarr=None, radarr=None, qbit=None, jours=10, mesure="", voulus=set):
        """carte() : identifiant Jellyfin -> (genre, tmdb) ; demandes() : demandes acceptées ; jours : partage à finir avant de proposer ; voulus() : {(genre, tmdb)} que quelqu'un veut voir"""
        self.db, self.jellyfin, self.carte, self.demandes, self.travaux = db, jellyfin, carte, demandes, travaux
        self.sonarr, self.radarr, self.qbit, self.jours, self.mesure = sonarr, radarr, qbit, jours, mesure
        self.voulus, self.verrou, self.cache = voulus, threading.Lock(), (0, None)

    # --- disque
    def disque(self):
        """(pris, total), et un point par jour pour savoir à quel rythme ça se remplit."""
        if self.mesure == "quota":
            pris, total = lire_quota()
        elif self.mesure:
            u = shutil.disk_usage(self.mesure)
            pris, total = u.total - u.free, u.total
        else:
            pris, total = self.disque_arr()
        self.db.ecrire("INSERT OR REPLACE INTO mesure VALUES(?,?)", time.strftime("%Y-%m-%d"), pris)
        return {"pris": pris, "total": total}

    def disque_arr(self):
        """Le disque qui porte la bibliothèque, vu par Radarr ou Sonarr."""
        for a in (self.radarr, self.sonarr):
            if a:
                racines = [x["path"] for x in a("GET", "/rootfolder")]
                l = [d for d in a("GET", "/diskspace") if d.get("totalSpace") and any(r.startswith(d["path"]) for r in racines)]
                if l:
                    d = max(l, key=lambda d: len(d["path"]))
                    return d["totalSpace"] - d["freeSpace"], d["totalSpace"]
        raise OSError(T("ni Sonarr ni Radarr ne donne la taille du disque"))

    # --- ce qui peut partir
    def lire(self):
        with self.verrou:
            if time.time() - self.cache[0] > GARDE:
                self.cache = (time.time(), self.calculer())
            return self.cache[1]

    def oublier(self):
        self.cache = (0, None)

    def unites(self):
        """Tout ce que Sonarr et Radarr rangent : {clé: {genre, id, tmdb, saison, taille, nb}}. Une clé = un film, ou une saison."""
        out = {}
        for m in self.radarr("GET", "/movie", delai=60) if self.radarr else ():
            if m.get("hasFile") and m.get("tmdbId"):
                out["movie", m["tmdbId"], None] = {"id": m["id"], "titre": m["title"], "taille": m.get("sizeOnDisk") or 0, "nb": 1, "chemin": (m.get("movieFile") or {}).get("path")}
        for s in self.sonarr("GET", "/series", delai=60) if self.sonarr else ():
            for n in s.get("seasons") or []:
                x = n.get("statistics") or {}
                if x.get("episodeFileCount") and s.get("tmdbId"):
                    out["tv", s["tmdbId"], n["seasonNumber"]] = {"id": s["id"], "titre": s["title"], "taille": x.get("sizeOnDisk") or 0, "nb": x["episodeFileCount"]}
        return out

    def lectures(self):
        """{clé: {"item", "titre", "arrive", "eps": {épisode: {personne: (fini, commencé, dernière)}}}}, et les clés à ne pas toucher (favoris, séries suivies)."""
        inv, gens = self.carte(), [u for u in self.jellyfin("GET", "/Users") if not u["Policy"]["IsDisabled"]]
        with ThreadPoolExecutor(6) as ex:
            listes = list(ex.map(lambda u: self.jellyfin("GET", f"/Items?userId={u['Id']}&Recursive=true&IncludeItemTypes=Movie,Episode,Series&EnableImages=false&Fields=DateCreated", delai=60)["Items"], gens))
        out, aimes, suivies = {}, set(), {}
        for u, l in zip(gens, listes):
            for x in l:
                d, porteur = x.get("UserData") or {}, x["Id"] if x["Type"] != "Episode" else x.get("SeriesId")
                titre = inv.get(porteur)
                if not titre:
                    continue
                if d.get("IsFavorite"):
                    aimes.add(titre)
                if x["Type"] == "Series" or x.get("LocationType") == "Virtual":
                    continue
                lu = quand(d.get("LastPlayedDate"))
                suivies[titre] = max(suivies.get(titre, 0), lu)
                cle = (*titre, x.get("ParentIndexNumber") if titre[0] == "tv" else None)
                e = out.setdefault(cle, {"item": porteur, "titre": x.get("SeriesName") or x["Name"], "arrive": 0, "eps": {}, "ids": set()})
                e["arrive"] = max(e["arrive"], quand(x.get("DateCreated")))
                e["ids"].add(x["Id"])
                # deux fichiers du même film comptent pour un : le voir une fois suffit
                v, avant = e["eps"].setdefault(x.get("IndexNumber") if titre[0] == "tv" else 0, {}), (False, False, 0)
                avant = v.get(u["Name"], avant)
                v[u["Name"]] = (avant[0] or bool(d.get("Played")), avant[1] or bool(d.get("PlaybackPositionTicks")), max(avant[2], lu))
        return out, aimes, suivies

    def attaches(self, cles, unites):
        """Les torrents de chaque titre et ce que chacun porte d'autre : {clé: {hash}}, {hash: {clé}}, {hash: torrent}."""
        actifs = {t["hash"].lower(): t for t in self.qbit.torrents()}
        douteux = set()
        par_id = {(k[0], u["id"], k[2]): k for k, u in unites.items()}

        def importes(a, chemin, **q):
            l = a("GET", chemin, delai=60, **q)
            return [h for h in (l if isinstance(l, list) else l["records"]) if h["eventType"] == "downloadFolderImported" and h.get("downloadId")]

        def siens(cle):
            i = unites[cle]["id"]
            l = importes(self.radarr, "/history/movie", movieId=i) if cle[0] == "movie" else importes(self.sonarr, "/history/series", seriesId=i, seasonNumber=cle[2])
            anciens = {h["downloadId"].lower() for h in l}
            if not anciens & actifs.keys() and self.lie_ailleurs(cle, unites[cle], bool(anciens)):
                douteux.add(cle)
            return anciens & actifs.keys()

        def porte(h):
            """Tous les titres venus de ce torrent. Un titre disparu de la bibliothèque ne compte plus."""
            out = {par_id.get(("movie", x["movieId"], None)) for x in (importes(self.radarr, "/history", page=1, pageSize=1000, downloadId=h.upper()) if self.radarr else ())}
            out |= {par_id.get(("tv", x["seriesId"], (x.get("episode") or {}).get("seasonNumber"))) for x in (importes(self.sonarr, "/history", page=1, pageSize=1000, downloadId=h.upper(), includeEpisode=True) if self.sonarr else ())}
            return out - {None}
        with ThreadPoolExecutor(6) as ex:
            liens = dict(zip(cles, ex.map(siens, cles)))
            hs = sorted(set().union(*liens.values()))
            contenu = dict(zip(hs, ex.map(porte, hs)))
        # le même fichier partagé sur plusieurs trackers : effacer l'un casserait les autres, ils vont ensemble
        lieux = {}
        for h, x in actifs.items():
            if not en_vrac(x):
                lieux.setdefault(x["content_path"], set()).add(h)
        for cle, l in liens.items():
            for h in list(l):
                for j in set() if en_vrac(actifs[h]) else lieux[actifs[h]["content_path"]]:
                    if j not in contenu:
                        contenu[j] = porte(j)
                    l.add(j)
        return liens, contenu, actifs, douteux

    def lie_ailleurs(self, cle, u, connu):
        """Aucun torrent retrouvé : le fichier est-il quand même partagé ? Un fichier qui a un deuxième nom sur le disque l'est sans doute encore.
        Fichier hors de portée d'ici : on se fie à l'historique, s'il y en a un."""
        chemins = [u.get("chemin")] if cle[0] == "movie" else [f.get("path") for f in self.sonarr("GET", "/episodefile", seriesId=u["id"], delai=60) if f["seasonNumber"] == cle[2]]
        try:
            return any(os.stat(c or "").st_nlink > 1 for c in chemins) or not chemins
        except OSError:
            return not connu

    def calculer(self):
        t = time.time()
        unites, (lus, aimes, suivies), demandes = self.unites(), self.lectures(), self.demandes()
        try:
            disque = self.disque()
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            print(f"place, taille du disque : {type(e).__name__} {e}", flush=True)
            disque = None

        def juger(cles):
            """La raison de proposer ces titres d'un bloc, et (fini, commencé, dernière lecture) par personne."""
            eps = [v for k in cles for v in lus[k]["eps"].values()]
            gens = {n for v in eps for n in v}
            vues = {n: (all(v.get(n, (0,))[0] for v in eps), any(any(v[n][:2]) for v in eps if n in v), max(v[n][2] for v in eps if n in v)) for n in gens}
            return raison(vues.values(), t, (t - max(lus[k]["arrive"] for k in cles)) / 86400), vues
        voulus = self.voulus()
        # tout doit être connu de Jellyfin : dans le doute, on ne propose pas
        bons = [k for k, u in unites.items() if k in lus and len(lus[k]["ids"]) >= u["nb"] and k[:2] not in aimes and t - suivies.get(k[:2], 0) >= RECENT * 86400 and juger([k])[0]]
        bons = [k for k in bons if k[:2] not in voulus or juger([k])[0] != "jamais"]
        bons = [k for g in RAISONS for k in sorted((k for k in bons if juger([k])[0] == g), key=lambda k: -unites[k]["taille"])[:LIMITE]]
        liens, contenu, actifs, douteux = self.attaches(bons, unites) if self.qbit else ({}, {}, {}, set())
        bons = [k for k in bons if k not in douteux]
        # un torrent qui porte plusieurs saisons les lie : elles partent ensemble, ou pas du tout
        groupe = {k: {k} for k in bons}
        for k in bons:
            for h in liens.get(k, ()):
                g = groupe[k].union(*(groupe.get(x, {x}) for x in contenu[h]))
                for x in g:
                    groupe[x] = g
        out, faits = [], set()
        for k in bons:
            g = sorted(groupe[k], key=lambda x: (x[0], x[1], x[2] or 0))
            if k in faits:
                continue
            faits |= set(g)
            hs = set().union(*(liens.get(x, set()) for x in g))
            if not set(g) <= set(bons) or any(en_vrac(actifs[h]) or (actifs[h].get("seeding_time") or 0) < self.jours * 86400 for h in hs):
                continue
            # un torrent bien plus gros que le titre porte autre chose, que l'historique ne dit pas
            if any((actifs[h].get("size") or 0) > 1.3 * sum(unites[x]["taille"] for x in g) for h in hs):
                continue
            pour, vues = juger(g)
            if not pour:
                continue
            titres, saisons = {x[:2] for x in g}, [x[2] for x in g if x[0] == "tv"]
            x = lus[g[0]]
            out.append({"nom": " ".join("/".join(str(y) for y in x if y is not None) for x in g), "titre": x["titre"] if len(titres) == 1 else T("{0} et {1} autres", x["titre"], len(titres) - 1) if len(titres) > 2 else T("{0} et 1 autre", x["titre"]),
                        "taille": sum(unites[y]["taille"] for y in g), "pour": pour, "age": int((t - max(lus[y]["arrive"] for y in g)) / 86400), "saison": saisons[0] if len(saisons) == 1 else None, "saisons": len(saisons),
                        "image": f"affiche/{x['item']}", "vu": sorted(n for n, v in vues.items() if v[0]), "commence": sorted(n for n, v in vues.items() if v[1] and not v[0]),
                        "dernier": max((v[2] for v in vues.values()), default=0) or None,
                        "qui": next((d["nom"] for d in demandes if (d["genre"], d["tmdb"]) == g[0][:2] and (not saisons or d["saisons"] & set(saisons))), None),
                        "lien": f"#fiche/{g[0][0]}/{g[0][1]}" if len(titres) == 1 else None, "seul": bool(hs) and all((actifs[h].get("num_complete") or 0) <= 1 for h in hs),
                        "_cles": g, "_hashes": sorted(hs)})
        out.sort(key=lambda x: -x["taille"])
        films, series = (sum(u["taille"] for k, u in unites.items() if k[0] == g) for g in ("movie", "tv"))
        parts = [(T("Films"), films), (T("Séries"), series), (T("Le reste"), disque["pris"] - films - series if disque else 0)]
        etat, plein = projeter([(x["jour"], x["pris"]) for x in self.db.tous("SELECT * FROM mesure ORDER BY jour")], disque["total"]) if disque else ("court", None)
        return {"disque": disque, "plein": plein, "etat": etat, "parts": [{"nom": n, "taille": x} for n, x in parts if x > 2 ** 30], "torrents": bool(self.qbit),
                "depuis": min((v[2] for x in lus.values() for e in x["eps"].values() for v in e.values() if v[2]), default=None), "liste": out, "quand": t}

    def page(self):
        r = self.lire()
        return {**r, "encours": self.travaux.encours.get("place"), "faits": self.travaux.recents(), "liste": [{k: v for k, v in x.items() if k[0] != "_"} for x in r["liste"]]}

    # --- suppression
    def effacer(self, x):
        """Sonarr et Radarr d'abord, qui cessent aussi de surveiller le titre ; les torrents ensuite."""
        ids = self.unites()
        for k in x["_cles"]:
            u = ids.get(k)
            if not u:
                raise Refus(T("ce titre a changé entre-temps"))
            if k[0] == "movie":
                self.radarr("DELETE", f"/movie/{u['id']}", deleteFiles=True, addImportExclusion=False, delai=120)
                continue
            # ne plus surveiller avant d'effacer : sinon Sonarr retélécharge aussitôt
            s = self.sonarr("GET", f"/series/{u['id']}")
            for n in s["seasons"]:
                if n["seasonNumber"] == k[2]:
                    n["monitored"] = False
            self.sonarr("PUT", f"/series/{u['id']}", s, 60)
            eps = self.sonarr("GET", "/episode", seriesId=u["id"], seasonNumber=k[2])
            self.sonarr("PUT", "/episode/monitor", {"episodeIds": [e["id"] for e in eps], "monitored": False}, 60)
            fichiers = [f["id"] for f in self.sonarr("GET", "/episodefile", seriesId=u["id"]) if f["seasonNumber"] == k[2]]
            if fichiers:
                self.sonarr("DELETE", "/episodefile/bulk", {"episodeFileIds": fichiers}, 120)
        if x["_hashes"]:
            self.qbit.supprimer(x["_hashes"])

    def liberer(self, noms):
        """Refait tout le calcul : seul ce qui est encore proposé est supprimé. Un par un : un échec n'arrête pas les autres."""
        self.oublier()
        ici, faits = {x["nom"]: x for x in self.lire()["liste"]}, []
        for n in dict.fromkeys(noms):
            if n not in ici:
                continue
            try:
                self.effacer(ici[n])
                faits.append(ici[n])
                print(f"place : {ici[n]['titre']} ({n}) supprimé, {go(ici[n]['taille'])}", flush=True)
            except (OSError, ValueError, KeyError, Refus) as e:
                print(f"place, {n} : {type(e).__name__} {e} {e.read()[:200] if isinstance(e, urllib.error.HTTPError) else ''}", flush=True)
        self.oublier()
        rates, dit = len(set(noms)) - len(faits), go(sum(x["taille"] for x in faits))
        if not faits:
            raise Refus(T("Rien n'a été supprimé : ces titres ne sont plus à proposer, ou un service a refusé."))
        return (T("{0} titres supprimés, {1}", len(faits), dit) if len(faits) > 1 else T("1 titre supprimé, {0}", dit)) + (T(", {0} en échec", rates) if rates else "")

    def demander(self, noms, apres=lambda: None):
        if not isinstance(noms, list) or not 0 < len(noms) <= 50 or not all(isinstance(x, str) for x in noms):
            raise Refus(T("Choisis au moins un titre."))
        self.travaux.lancer("place", T("Suppression de {0}", langue.pluriel(len(noms), "titre")), lambda: self.liberer(noms), apres)
