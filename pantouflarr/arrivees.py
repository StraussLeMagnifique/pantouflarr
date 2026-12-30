"""Prévenir quand une demande est arrivée.

Chaque vidéo de Jellyfin est retenue une fois pour toutes (table `arrivee`) : un fichier remplacé par une meilleure version ne sonne pas.
Au premier passage, tout ce qui est déjà là est retenu sans rien dire.
"""
import threading
import time

from .langue import T

PAUSE = 60
CALME = 180  # on attend que plus rien n'arrive, pour annoncer une saison d'un coup
AU_PLUS = 900
ABANDON = 86400  # une notification impossible à envoyer pendant un jour n'intéresse plus personne
DEBUT = "debut"  # retenu une fois le premier passage fait
PARTI = 3600  # absent aussi longtemps = vraiment supprimé : redemandé, il sonnera de nouveau


def episodes(nums):
    nums = sorted(set(nums))
    if len(nums) == 1:
        return T("l'épisode {0} est arrivé", nums[0])
    if len(nums) == 2:
        return T("les épisodes {0} et {1} sont arrivés", nums[0], nums[1])
    if nums == list(range(nums[0], nums[-1] + 1)):
        return T("les épisodes {0} à {1} sont arrivés", nums[0], nums[-1])
    return T("{0} épisodes sont arrivés", len(nums))


class Arrivees:
    def __init__(self, db, envoyer, videos, demandes, titre, livres=None):
        """videos() : clés « movie/12 » ou « tv/12/saison/épisode » ; demandes() : [{genre, tmdb, saisons, numero, nom}] acceptées ; livres() : [{id, titre, qui, nom, pret, lien, quand}]"""
        self.db, self.envoyer, self.videos, self.demandes, self.titre, self.livres = db, envoyer, videos, demandes, titre, livres
        self.absents = {}

    def noter(self, l):
        self.db.ecrire_tous("INSERT OR REPLACE INTO arrivee VALUES(?,?,?,?,?)", l)

    def relever_videos(self, t):
        ici = set(self.videos())
        if not ici:
            return
        connus = {x["cle"] for x in self.db.tous("SELECT cle FROM arrivee WHERE cle NOT LIKE 'livre/%'")}
        if DEBUT not in connus:
            return self.noter([(c, t, t, None, None) for c in ici] + [(DEBUT, t, t, None, None)])
        neufs = ici - connus
        if neufs:
            qui = {}
            for d in self.demandes():
                for c in neufs:
                    p = c.split("/")
                    if p[0] == d["genre"] and int(p[1]) == d["tmdb"] and (p[0] == "movie" or int(p[2]) in d["saisons"]):
                        qui.setdefault(c, (d["numero"], d["nom"]))
            self.noter([(c, t, None if c in qui else t, *qui.get(c, (None, None))) for c in neufs])
        partis = {c for c in connus if c not in ici and c != DEBUT}
        self.absents = {c: self.absents.get(c, t) for c in partis}
        vieux = [c for c, quand in self.absents.items() if t - quand > PARTI]
        if len(partis) <= max(50, len(connus) // 10):  # au-delà, c'est une bibliothèque momentanément illisible
            for c in vieux:
                self.db.ecrire("DELETE FROM arrivee WHERE cle=?", c)

    def relever_livres(self, t):
        """Un livre demandé ici sonne une fois, quand il est prêt."""
        l = self.livres()  # d'abord : la source peut noter ce qui était déjà là
        connus = {x["cle"] for x in self.db.tous("SELECT cle FROM arrivee WHERE cle LIKE 'livre/%'")}
        self.noter([(f"livre/{x['id']}", t, None, x["qui"], x["nom"]) for x in l if x["pret"] and f"livre/{x['id']}" not in connus])

    def annoncer(self, t):
        g = {}
        for x in self.db.tous("SELECT * FROM arrivee WHERE dit IS NULL ORDER BY vu"):
            p = x["cle"].split("/")
            g.setdefault(((x["qui"], x["nom"]), "/".join(p[:3]) if p[0] == "tv" else x["cle"]), []).append(x)
        prets = {}
        for (qui, groupe), l in g.items():
            if groupe.startswith("livre/") or t - l[-1]["vu"] >= CALME or t - l[0]["vu"] >= AU_PLUS:
                prets.setdefault(qui, []).append((groupe, l))
        for qui, groupes in prets.items():
            mots = [self.dire(groupe, l) for groupe, l in groupes]
            if len(mots) > 3:
                ok = self.envoyer(T("{0} demandes arrivées", len(mots)), ", ".join(dict.fromkeys(m[0] for m in mots)) + ".", "arrivees", lien="#demandes", pour=qui)
                bons = [ok] * len(mots)
            else:
                bons = [self.envoyer(titre, texte, l[0]["cle"], lien=lien, pour=qui) for (titre, texte, lien), (_, l) in zip(mots, groupes)]
            for ok, (_, l) in zip(bons, groupes):
                if ok or t - l[0]["vu"] > ABANDON:
                    self.noter([(x["cle"], x["vu"], t, *qui) for x in l])

    def dire(self, groupe, l):
        p = groupe.split("/")
        if p[0] == "livre":
            x = next((x for x in self.livres() if str(x["id"]) == p[1]), None)
            return (x["titre"], T("Le livre est arrivé."), x["lien"]) if x else (T("Livre"), T("Un livre demandé est arrivé."), "#demandes")
        titre = self.titre(p[0], int(p[1]))
        if p[0] == "movie":
            return titre, T("Le film est arrivé."), f"#fiche/movie/{p[1]}"
        return titre, T("Saison {0} : {1}.", p[2], episodes([int(x['cle'].split('/')[3]) for x in l])), f"#fiche/tv/{p[1]}/{p[2]}"

    def passer(self, t):
        for f in (self.relever_videos, *([self.relever_livres] if self.livres else []), self.annoncer):  # Jellyfin arrêté n'empêche pas d'annoncer un livre
            try:
                f(t)
            except Exception as e:
                print(f"arrivées, {f.__name__} : {type(e).__name__} {e}", flush=True)

    def demarrer(self):
        def f():
            time.sleep(20)  # le temps que tout soit levé
            while True:
                self.passer(time.time())
                time.sleep(PAUSE)
        threading.Thread(target=f, daemon=True).start()
