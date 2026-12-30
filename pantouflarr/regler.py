"""« À régler », pour l'administrateur : ce qui demande une décision, avec le bouton qui la règle.

Services qui ne répondent plus, avec leur relance si une commande est donnée, trackers que Prowlarr a mis de côté, téléchargements que Sonarr ou Radarr n'arrivent pas à ranger.
La page n'envoie qu'une clé et un choix ; ce qui est exécuté est décidé ici, d'après la liste en cours.
"""
import json
import re
import subprocess
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import langue
from .langue import T
from .services import Refus

GARDE = 30  # secondes entre deux relevés
RELANCE = 150  # secondes laissées à une appli pour revenir
PANNE = 6 * 3600  # une coupure de tracker plus courte se règle toute seule
MOIS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
BLOQUES = {"importPending", "importBlocked", "failedPending", "failed"}
SAISON = re.compile(r"\bS(\d{1,2})(?:\s?E(\d{1,3}))?\b", re.I)
COUPE = re.compile(r"\b(?:19|20)\d\d\b|\b(?:multi|french|truefrench|vostfr|vff|vfq|vf2|proper|repack|integrale?|1080p|2160p|720p|bluray|web|webrip|x264|x265)\b", re.I)


def propre(nom):
    """« New.Girl.S02.Multi.WEBRip… » devient « New Girl, saison 2 »."""
    n = re.sub(r"\.(mkv|mp4|avi|iso|zip)$", "", nom, flags=re.I)
    n = re.sub(r"[._\s]+", " ", re.sub(r"^\s*\[[^\]]*\]\s*", "", n))
    s, c = SAISON.search(n), COUPE.search(n, 1)
    t = n[:min([m.start() for m in (s, c) if m and m.start() > 0] or [len(n)])].strip(" -([") or nom
    if s and s.start() > 0:
        t += T(", saison {0}", int(s[1])) + (T(", épisode {0}", int(s[2])) if s[2] else "")
    return t


def jour(d):
    return f"{d.day}{'er' * (d.day == 1 and langue.code == 'fr')} {T(MOIS[d.month - 1])}"


def depuis(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()


def cause(e):
    """Pourquoi un tracker refuse, d'après la réponse de Prowlarr à son test."""
    try:
        m = " ".join(f"{x.get('errorMessage')} {x.get('detailedDescription')}" for x in json.loads(e.read()))
    except (ValueError, AttributeError, TypeError):
        m = ""
    if re.search(r"\b40[13]\b|unauthorized|forbidden|api ?key", m, re.I):
        return T("accès refusé, la clé est sans doute à renouveler dans Prowlarr")
    return T("la connexion est coupée") if re.search(r"HTTP/2|aborted|connect|timed? ?out", m, re.I) else T("il répond par une erreur")


def version(dit):
    v = (dit.get("version") or dit.get("Version")) if isinstance(dit, dict) else dit
    m = re.match(r"v?(\d+(?:\.\d+){0,2})", v) if isinstance(v, str) else None
    return m[1] if m else None


class Travaux:
    """Les actions longues : en arrière-plan, une à la fois par sujet ; leur résultat s'affiche en bas de la page."""

    def __init__(self):
        self.verrou, self.encours, self.faits, self.numero = threading.Lock(), {}, [], 0

    def lancer(self, cle, texte, f, apres=lambda: None):
        with self.verrou:
            if cle in self.encours:
                raise Refus(T("C'est déjà en cours."))
            self.encours[cle] = texte

        def travail():
            try:
                ok, dit = True, f()
            except Refus as e:
                ok, dit = False, str(e)
            except Exception as e:
                print(f"{cle} : {type(e).__name__} {e}", flush=True)
                ok, dit = False, T("L'action n'a pas abouti, réessaie.")
            print(f"{cle} : {dit}", flush=True)
            apres()
            with self.verrou:
                self.encours.pop(cle, None)
                if dit:
                    self.numero += 1
                    self.faits = [*self.faits[-9:], {"n": f"{int(time.time())}-{self.numero}", "ok": ok, "texte": dit, "quand": time.time()}]
        threading.Thread(target=travail, daemon=True).start()

    def recents(self):
        return [f for f in self.faits if time.time() - f["quand"] < 120]


class Regler:
    def __init__(self, travaux, essais, sonarr=None, radarr=None, prowlarr=None, relances=None, coupure=lambda nom: ""):
        """essais : {nom: fonction qui échoue si le service ne répond pas}. relances : {nom: commande}. coupure(nom) : qui serait interrompu."""
        self.relances, self.coupure, self.relancees, self.etats = relances or {}, coupure, {}, {}
        self.extensions, self.fixes = {}, []  # fixes : ce qui ne changera pas avant un redémarrage
        self.travaux, self.essais, self.prowlarr = travaux, essais, prowlarr
        self.arrs = {n: a for n, a in (("Sonarr", sonarr), ("Radarr", radarr)) if a}
        self.verrou, self.vu, self.causes, self.rates = threading.Lock(), (0, [], set()), {}, {}
        self.ouvriers = ThreadPoolExecutor(10, "regler")

    # --- relevé
    def releve(self):
        """(problèmes, genres dont l'état est vraiment connu)"""
        with self.verrou:
            if time.time() - self.vu[0] > GARDE:
                pannes = list(self.ouvriers.map(self.essayer, self.essais))
                muets = {p["titre"] for p in pannes if p}
                out, lus = self.fixes + [p for p in pannes if p], {"extension"} | {f"app:{n}" for n in self.essais if n not in self.rates}  # un premier raté laisse dans le doute
                sources = [("tracker", self.trackers)] if self.prowlarr and "Prowlarr" not in muets else []
                sources += [(f"file:{n}", lambda n=n: self.bloques(n)) for n in self.arrs if n not in muets]
                sources += [(f"ext-{n}", p.lignes) for n, p in self.extensions.items() if p.sources]
                for genre, f in [(g, self.ouvriers.submit(f)) for g, f in sources]:
                    try:
                        out += f.result(40)
                        lus.add(genre)
                    except Exception as e:  # une extension peut échouer de toutes les façons
                        print(f"à régler, {genre} : {type(e).__name__} {e}", flush=True)
                for p in self.extensions.values():
                    for f in p.retouches:
                        try:
                            f(out)
                        except Exception as e:
                            print(f"à régler, {p.nom} : {type(e).__name__} {e}", flush=True)
                self.vu = (time.time(), out, lus)
            return self.vu[1], self.vu[2]

    def oublier(self):
        self.vu = (0, *self.vu[1:])

    def essayer(self, nom):
        try:
            dit = self.essais[nom]()
            self.rates.pop(nom, None)
            self.relancees.pop(nom, None)
            self.etats[nom] = {"etat": "ok", "version": version(dit)}
            return None
        except urllib.error.HTTPError as e:
            raison = T("Refuse la clé des réglages") if e.code in (401, 403) else T("Répond par une erreur")
        except PermissionError:
            raison = T("Refuse le mot de passe des réglages")
        except (OSError, ValueError):
            raison = T("Ne répond plus")
        n = self.rates[nom] = self.rates.get(nom, 0) + 1
        attente = time.time() - self.relancees.get(nom, 0) < RELANCE
        self.etats[nom] = {"etat": "attente" if attente or n < 2 else "panne", "raison": T("Relancé, en attente") if attente else T("Réponse en attente") if n < 2 else raison}
        if n < 2:  # un seul raté ne veut rien dire
            return None
        return {"cle": f"app:{nom}", "genre": "panne", "titre": nom, "raison": self.etats[nom]["raison"], "ouvrir": nom, "choix": [] if attente or nom not in self.relances else [
            ("relancer", T("Relancer"), self.question(nom, False), T("Relance en cours"), lambda: self.relancer(nom))]}

    # --- applis
    def question(self, nom, toujours=True):
        c = self.coupure(nom)
        return T("{0} Relancer {1} quand même ?", c, nom) if c else T("Relancer {0} ? L'appli s'arrête un instant.", nom) if toujours else None

    def relancer(self, nom):
        c = subprocess.run(self.relances[nom], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=300)
        if c.returncode:
            print(f"relance de {nom} : code {c.returncode} {(c.stdout + c.stderr)[-500:]}", flush=True)
            raise Refus(T("{0} n'a pas pu être relancé", nom))
        self.relancees[nom] = time.time()
        return T("{0} est relancé", nom)

    def applis(self):
        self.releve()
        return {"liste": [{"nom": n, **self.etats.get(n, {"etat": "attente", "raison": T("Réponse en attente")}), "encours": self.travaux.encours.get(f"app:{n}"),
                           "question": self.question(n) if n in self.relances else None} for n in self.essais], "faits": self.travaux.recents()}

    def demander_relance(self, nom, apres):
        if nom not in self.relances or nom not in self.essais:
            raise Refus(T("Cette appli ne peut pas être relancée d'ici."))

        def fini():
            self.oublier()
            apres()
        self.travaux.lancer(f"app:{nom}", T("Relance en cours"), lambda: self.relancer(nom), fini)

    def trackers(self):
        """Trackers que Prowlarr a mis de côté : Sonarr et Radarr ne voient plus ce qui y sort."""
        etats, out = self.prowlarr("GET", "/indexerstatus"), []
        noms = {i["id"]: i["name"] for i in self.prowlarr("GET", "/indexer") if i["enable"]} if etats else {}
        for x in etats:
            i, nom = x["indexerId"], noms.get(x["indexerId"])
            if not nom or not x.get("disabledTill") or not x.get("initialFailure") or time.time() - depuis(x["initialFailure"]).timestamp() < PANNE:
                continue
            d = depuis(x["initialFailure"])
            out.append({"cle": f"tracker:{i}", "genre": "panne", "titre": nom, "raison": T("Tracker en panne depuis le {0}", jour(d)) + (f" : {self.causes[i]}" if i in self.causes else ""), "ouvrir": "Prowlarr",
                        "choix": [("reessayer", T("Réessayer"), None, T("Essai en cours"), lambda i=i, n=nom: self.reessayer(i, n))]})
        return out

    def reessayer(self, i, nom):
        """Le bouton « Tester » de Prowlarr, qui remet le tracker en service s'il répond. Sonarr et Radarr tiennent leur propre mise à l'écart : même essai chez eux."""
        try:
            self.prowlarr("POST", "/indexer/test", self.prowlarr("GET", f"/indexer/{i}"), 60)
        except urllib.error.HTTPError as e:
            self.causes[i] = cause(e)
            raise Refus(T("{0} ne marche toujours pas : {1}", nom, self.causes[i]))
        self.causes.pop(i, None)
        for n, a in self.arrs.items():
            try:
                for x in a("GET", "/indexer"):
                    if x["name"] == f"{nom} (Prowlarr)" and x["enableRss"]:
                        a("POST", "/indexer/test", x, 60)
            except (OSError, ValueError) as e:
                print(f"à régler, {nom} dans {n} : {type(e).__name__} {e}", flush=True)
        return T("{0} remarche", nom)

    def bloques(self, service):
        """Téléchargements que Sonarr ou Radarr n'arrive pas à ranger. Une saison compte pour un seul."""
        g, out = {}, []
        for x in self.arrs[service]("GET", "/queue", page=1, pageSize=500, delai=30)["records"]:
            if x.get("trackedDownloadState") in BLOQUES or x.get("trackedDownloadStatus") in ("warning", "error"):
                g.setdefault(x.get("downloadId") or x["id"], []).append(x)
        for ident, l in g.items():
            x, moins_bien = l[0], None
            msg = " ".join(dict.fromkeys(m for y in l for m in [y.get("errorMessage")] + [m for s in y.get("statusMessages") or [] for m in s.get("messages") or [s.get("title")]] if m))
            titre, ids = propre(x.get("title") or T("Téléchargement")), [y["id"] for y in l]
            laisser = ("laisser", T("Ne plus signaler"), None, T("Un instant"), lambda s=service, i=ids, t=titre: self.laisser(s, i, t))
            if x.get("size") and not x.get("sizeleft") and x.get("outputPath"):
                moins_bien = re.search(r"upgrade for existing", msg, re.I)
                raison = T("Pas mieux que la version déjà là") if moins_bien else T("Aucun fichier vidéo trouvé") if "no files found" in msg.lower() else msg[:140] or T("Import bloqué")
                importer = ("importer", T("Importer quand même") if moins_bien else T("Importer"), T("Importer « {0} » ?", titre) + (T(" Il remplacera la version actuelle.") if moins_bien else ""), T("Import en cours"),
                            lambda x=x, s=service, t=titre: self.importer(s, x, t))
                choix = [laisser, importer] if moins_bien else [importer, laisser]
            else:
                raison = T("Le téléchargement n'avance pas") if "stalled" in msg.lower() else msg[:140] or T("Téléchargement en échec")
                choix = [("autre", T("Autre version"), T("Abandonner ce téléchargement de « {0} » et en chercher un autre ?", titre), T("Nouvelle recherche"), lambda s=service, i=ids, t=titre: self.autre(s, i, t)), laisser]
            out.append({"cle": f"file:{service}:{ident}", "genre": "file", "titre": titre, "raison": raison, "choix": choix, "ouvrir": service, "ident": str(ident), "moins_bien": bool(moins_bien)})
        return out

    # --- actions
    def retirer(self, service, ids, titre, abandon):
        for i, n in enumerate(ids):  # le premier retire le téléchargement, les autres épisodes n'ont plus qu'à quitter la file
            try:
                self.arrs[service]("DELETE", f"/queue/{n}", removeFromClient=abandon, blocklist=abandon, skipRedownload=not abandon, delai=60)
            except urllib.error.HTTPError as e:
                if not i and e.code != 404:
                    raise Refus(T("« {0} » n'a pas pu être retiré", titre))

    def autre(self, service, ids, titre):
        self.retirer(service, ids, titre, True)
        return T("« {0} » : une autre version est recherchée", titre)

    def laisser(self, service, ids, titre):
        """Le téléchargement quitte la file, mais ses fichiers et son partage restent."""
        self.retirer(service, ids, titre, False)
        return T("« {0} » n'est plus signalé", titre)

    def importer(self, service, x, titre):
        a, ident = self.arrs[service], x.get("downloadId")
        l = []
        for f in a("GET", "/manualimport", folder=x["outputPath"], filterExistingFiles=True, delai=120, **({"downloadId": ident} if ident else {})) or []:
            commun = {k: f[k] for k in ("path", "quality", "languages", "releaseGroup", "indexerFlags", "releaseType") if f.get(k) is not None}
            if service == "Radarr" and f.get("movie"):
                l.append({**commun, "movieId": f["movie"]["id"], "downloadId": ident})
            elif service == "Sonarr" and f.get("series") and f.get("episodes"):
                l.append({**commun, "seriesId": f["series"]["id"], "episodeIds": [e["id"] for e in f["episodes"]], "downloadId": ident})
        if not l:
            raise Refus(T("« {0} » n'est pas reconnu, à importer depuis {1}", titre, service))
        avant = {h["id"] for h in self.imports(a, ident)}
        # « copy » : un lien vers le même fichier si le réglage est actif, et le partage continue
        c = a("POST", "/command", {"name": "ManualImport", "importMode": "copy", "files": l}, 60)
        fin = time.time() + 180
        while c.get("status") not in ("completed", "failed", "aborted", "cancelled") and time.time() < fin:
            time.sleep(1)
            c = a("GET", f"/command/{c['id']}")
        if ident and not {h["id"] for h in self.imports(a, ident)} - avant:
            raise Refus(T("« {0} » n'a pas été importé, la raison est dans {1}", titre, service))
        return T("« {0} » est importé", titre)

    @staticmethod
    def imports(a, ident):
        return [h for h in a("GET", "/history", page=1, pageSize=500, downloadId=ident)["records"] if h["eventType"] == "downloadFolderImported"] if ident else []

    # --- page
    def liste(self):
        l, _ = self.releve()
        return {"liste": [{**{k: x[k] for k in ("cle", "genre", "titre", "raison")}, "ouvrir": x.get("ouvrir"), "encours": self.travaux.encours.get(x["cle"]) or x.get("encours"),
                           "choix": [{"quoi": c[0], "texte": c[1], "question": c[2]} for c in x["choix"]]} for x in l], "faits": self.travaux.recents()}

    def problemes(self):
        """Ce qui mérite une notification : pas les simples informations des extensions."""
        l, lus = self.releve()
        return [x for x in l if x["genre"] != "info"], lus

    def agir(self, cle, quoi, apres=lambda: None):
        c = next((c for x in self.vu[1] if x["cle"] == cle for c in x["choix"] if c[0] == quoi), None)
        if not c:
            raise Refus(T("C'est déjà réglé, ou la liste a changé."))

        def fini():
            self.oublier()
            apres()
        self.travaux.lancer(cle, c[3], c[4], fini)
