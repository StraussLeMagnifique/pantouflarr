"""Le serveur web : les pages, l'API et qui a le droit à quoi. Sans dépendance, à mettre derrière un serveur HTTPS (nginx, Caddy, Traefik)."""
import gzip
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import socketserver
import sqlite3
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import arrivees, calibre, extensions, famille, langue, livres, notifs, place, regler, sorties, suivi, titres, transferts
from .base import Base
from .langue import T
from .services import ACle, Jellyfin, QBit, Refus, Seerr, ouvrir

STATIQUE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
DUREE = 180 * 86400
TMDB = "https://image.tmdb.org/t/p/"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' https://image.tmdb.org%s; "
       "connect-src 'self'; manifest-src 'self'; worker-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".webmanifest": "application/manifest+json"}
# un membre n'a droit qu'à ceci : toute adresse absente de ces listes est fermée, sauf aux administrateurs
MEMBRE_GET = {"/api/etat", "/api/notifs", "/api/chercher", "/api/fiche", "/api/notes", "/affiche", "/api/livre", "/api/livre/avis", "/api/livres", "/couverture", "/epub", "/icone"}
MEMBRE_POST = {"/api/sortir", "/api/notifs", "/api/demander", "/api/mdp", "/api/relier", "/api/noter", "/api/livre/demander", "/api/livre/demande", "/api/livre/envoyer", "/api/kindle"}
LIVRES = {"/couverture", "/epub", "/api/livres", "/api/livre", "/api/kindle"}  # et tout ce qui commence par /api/livre/


def liste(nums):
    nums = sorted(set(nums))
    if len(nums) == 1:
        return T("Épisode {0}", nums[0])
    if len(nums) == 2:
        return T("Épisodes {0} et {1}", nums[0], nums[1])
    if nums == list(range(nums[0], nums[-1] + 1)):
        return T("Épisodes {0} à {1}", nums[0], nums[-1])
    return T("{0} épisodes", len(nums))


def image(chemin, taille):
    return f"{TMDB}{taille}{chemin}" if chemin else None


def lien_fiche(genre, tmdb, saison=None):
    return f"#fiche/{genre}/{tmdb}" + (f"/{saison}" if saison is not None else "")


def titre_demande(genre, i):
    if genre not in ("movie", "tv") or not re.fullmatch(r"\d{1,9}", str(i)):
        raise Refus(T("Titre inconnu."))
    return genre, int(i)


def repond(url):
    """Une appli dont on ne sait rien : elle marche si elle répond, même pour demander un mot de passe."""
    try:
        with ouvrir(urllib.request.Request(url + ("" if url.startswith("unix:") else "/")), 8):
            pass
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            raise


def sha(x):
    return hashlib.sha256(x.encode()).hexdigest()


class Application:
    """Tout ce qui fait une installation. Rien n'est partagé entre deux objets : les essais en lancent autant qu'ils veulent."""

    def __init__(self, reglages):
        self.r = reglages
        os.makedirs(reglages["donnees"], mode=0o700, exist_ok=True)
        langue.choisir(reglages.get("serveur_langue", "fr"))
        self.db = Base(os.path.join(reglages["donnees"], "pantouflarr.sqlite"))
        avant = self.db.un("SELECT contenu FROM memoire WHERE genre='app' AND cle='langue'")
        if (avant["contenu"] if avant else "fr") != langue.code:  # ce qui est gardé en base est dans l'ancienne langue
            self.db.ecrire("DELETE FROM titre")
            self.db.ecrire("DELETE FROM memoire WHERE genre='recherche'")
        self.db.ecrire("INSERT OR REPLACE INTO memoire VALUES('app','langue',?,?)", langue.code, time.time())
        self.jellyfin, self.seerr = Jellyfin(reglages["jellyfin_url"], reglages["jellyfin_cle"]), Seerr(reglages["seerr_url"], reglages["seerr_cle"])
        self.famille = famille.Famille(self.db, self.jellyfin, self.seerr)
        self.titres = titres.Titres(self.db, self.jellyfin, self.seerr)
        self.notifs = notifs.Notifs(self.db, os.path.join(reglages["donnees"], "vapid.pem"), lambda s: self.famille.valable(s), lambda jf: self.famille.numero(jf))
        self.sur_moi, self.notes_en_plus, self.voulus = [], [], []  # ce que des extensions ajoutent : sur la personne, sur la fiche d'un titre, aux titres à garder
        self.monter(reglages)
        self.extensions, ratees = extensions.charger(self, reglages["extensions_dossier"], reglages["extensions"])
        self.famille.oublis += [m.oublier for m in (self.suivi, self.livres) if m]
        self.raccourcis = [dict(x, icone=self.icone(x["nom"]) and f"icone/{famille.slug(x['nom'])}") for x in reglages["raccourcis"]]
        self.arrivees = arrivees.Arrivees(self.db, self.notifs.envoyer, self.videos, self.demandes_acceptees, lambda g, i: self.titres.bref(g, i)["titre"], self.livres and self.livres.arrivees)
        # nom : (lecture, secondes gardées, pour les membres aussi)
        self.blocs = {"arrives": (self.bloc_arrives, 60, True), "demandes": (self.bloc_demandes, 25, True),
                      "regarde": (self.bloc_regarde, 10, False), "famille": (lambda moi: self.famille.lister(), 15, False)}
        if self.sonarr or self.radarr:
            self.blocs["sorties"] = self.bloc_sorties, 900, True
            self.blocs["place"] = lambda moi: dict(self.place.page(), voulus=bool(self.voulus)), 3, False
            self.blocs["disque"] = lambda moi: self.place.disque(), 300, False
        if self.regler:
            self.blocs["regler"] = lambda moi: self.regler.liste(), 3, False
            self.blocs["applis"] = lambda moi: self.regler.applis(), 3, False
        if self.qbit:
            self.blocs["transferts"] = lambda moi: transferts.lire(self.qbit), 4, False
        if self.suivi:
            self.blocs["noter"] = lambda moi: self.suivi.lister(moi["jf"]), 10, True
        if self.livres:
            self.blocs["livres"] = lambda moi: self.livres.resume(moi), 4, True
        self.cache, self.verrous, self.verrou = {}, {}, threading.Lock()
        self.ouvriers = ThreadPoolExecutor(12, "bloc")
        self.echecs = []
        for p in self.extensions.values():
            self.blocs |= p.blocs
        if self.regler:
            self.regler.extensions = self.extensions
            for nom, raison in ratees.items():
                self.regler.fixes.append({"cle": f"extension:{nom}", "genre": "panne", "titre": T("Extension {0}", nom), "raison": raison, "choix": []})

    def monter(self, r):
        """Les services facultatifs. Sans réglage, le module n'existe pas : ni bloc, ni adresse, ni écran."""
        a = {n: ACle(n, r[f"{n}_url"], r[f"{n}_cle"], v) if r[f"{n}_url"] else None for n, v in (("sonarr", "/api/v3"), ("radarr", "/api/v3"), ("prowlarr", "/api/v1"), ("shelfmark", "/api"))}
        self.sonarr, self.radarr, self.shelfmark = a["sonarr"], a["radarr"], a["shelfmark"]
        self.qbit = QBit(r["qbittorrent_url"], r["qbittorrent_nom"], r["qbittorrent_mdp"]) if r["qbittorrent_url"] else None
        self.services = {"Jellyfin": lambda: self.jellyfin("GET", "/System/Info", delai=8), "Seerr": lambda: self.seerr("GET", "/settings/public", delai=8)}
        for n in ("sonarr", "radarr", "prowlarr"):
            if a[n]:
                self.services[n.capitalize()] = lambda s=a[n]: s("GET", "/system/status", delai=8)
        if self.qbit:
            self.services["qBittorrent"] = lambda: self.qbit("app/version", delai=8)
        if self.shelfmark:
            self.services["Shelfmark"] = lambda: self.shelfmark("GET", "/status", delai=8)
        for x in r["applis"]:
            self.services[x["nom"]] = lambda u=x["url"]: repond(u)
        self.travaux, carte = regler.Travaux(), lambda: self.titres.carte()[1]
        self.regler = regler.Regler(self.travaux, self.services, self.sonarr, self.radarr, a["prowlarr"], r["relances"], self.coupure) if len(self.services) > 2 or r["relances"] or r["extensions"] else None
        self.place = place.Place(self.db, self.jellyfin, carte, self.demandes_acceptees, self.travaux, self.sonarr, self.radarr, self.qbit, r["qbittorrent_jours"], r["place_mesure"], self.titres_voulus) if self.sonarr or self.radarr else None
        def anglais(tmdb):
            x = self.seerr("GET", f"/movie/{tmdb}?language=en")
            return x.get("title") or x.get("originalTitle")
        self.suivi = suivi.Suivi(self.db, self.jellyfin, r["fuseau"], carte, self.jouent, self.titres.bref, liste, self.notifs.envoyer, anglais) if r["affichage_notes"] else None
        courriel = {k: r[f"courriel_{k}"] for k in ("serveur", "port", "nom", "mdp", "de")} if r["courriel_serveur"] else None
        self.livres = livres.Livres(self.db, r["livres_calibre"], self.shelfmark, courriel, lambda jf: self.famille.d_office(jf)) if r["livres_calibre"] else None
        self.csp = CSP % (" https://*.mzstatic.com" if self.livres else "")
        self.modules = {"sorties": bool(self.place), "regler": bool(self.regler), "applis": bool(self.regler), "transferts": bool(self.qbit), "place": bool(self.place), "notes": bool(self.suivi), "livres": bool(self.livres),
                        "demandes_livres": bool(self.livres and self.shelfmark), "kindle": bool(self.livres and courriel)}

    def demarrer(self):
        """Ce qui tourne en arrière-plan."""
        self.arrivees.demarrer()
        if self.regler:
            self.notifs.demarrer(self.regler.problemes)
        if self.suivi:
            self.suivi.demarrer()
        for p in self.extensions.values():
            for f in p.departs:
                threading.Thread(target=f, daemon=True).start()
        if self.livres and self.livres.shelfmark:
            self.livres.demarrer()
        if self.place:
            def mesurer():  # un point par jour, même si personne n'ouvre la page
                while True:
                    try:
                        self.place.disque()
                    except Exception as e:
                        print(f"taille du disque : {type(e).__name__} {e}", flush=True)
                    time.sleep(6 * 3600)
            threading.Thread(target=mesurer, daemon=True).start()

    def coupure(self, nom):
        """Qui serait interrompu par l'arrêt de cette appli."""
        l = self.bloc("regarde", {"jf": "", "admin": True}) or [] if nom == "Jellyfin" else []
        return ", ".join(T("{0} regarde {1}", x["qui"], x["titre"]) for x in l) + T(" en ce moment, la lecture sera coupée.") if l else ""

    def jouent(self):
        """{(nom, genre, tmdb)} de ce qui est lu en ce moment"""
        return {(x["qui"], x["lien"].split("/")[1], int(x["lien"].split("/")[2])) for x in self.bloc("regarde", {"jf": "", "admin": True}) or [] if x["lien"]}

    def moi(self, moi):
        """Ce que la page doit savoir de la personne."""
        m = {"nom": moi["nom"], "admin": bool(moi["admin"])}
        if self.suivi:
            m["suivi"] = self.suivi.resume(moi["jf"])
        if self.modules["kindle"]:
            m["kindle"], m["expediteur"] = self.livres.mail(moi["jf"]), self.r["courriel_de"]
        for f in self.sur_moi:
            try:
                d = f(moi)
                m |= {**d, "raccourcis": m.get("raccourcis", []) + d.get("raccourcis", [])}  # plusieurs extensions peuvent en ajouter
            except Exception as e:
                print(f"extension, profil : {type(e).__name__} {e}", flush=True)
        return m

    def ouverts(self, moi):
        """Les modules pour cette personne : une bibliothèque de livres peut lui être fermée."""
        return self.modules if not self.livres or self.livres.ouvert(moi) else dict(self.modules, livres=False, demandes_livres=False, kindle=False)

    def titres_voulus(self):
        return set().union(*(f() for f in self.voulus))

    def icone(self, nom):
        """Le dessin d'une appli, déposé par l'administrateur dans le dossier des données : icones/sonarr.svg ou .png."""
        base = os.path.join(self.r["donnees"], "icones", famille.slug(nom))
        return next((base + x for x in (".svg", ".png") if os.path.isfile(base + x)), None)

    # ---------------------------------------------------------------- blocs de la page
    def bloc_sorties(self, moi):
        if not moi["admin"] and not self.famille.ouverte(moi["jf"]):
            return []
        return [{"titre": titre, "detail": detail, "quand": quand, "fond": image(f.get("fond"), "w1280"), "lien": lien_fiche(genre, tmdb) if tmdb else "#accueil"}
                for quand, genre, tmdb, titre, detail, f in sorties.prochaines(self.sonarr, self.radarr, self.r["fuseau"], self.titres.bref)]

    def bloc_arrives(self, moi):
        """Les derniers arrivés, dans les bibliothèques ouvertes à cette personne."""
        r = self.jellyfin("GET", f"/Items?userId={moi['jf']}&SortBy=DateCreated&SortOrder=Descending&Recursive=true&IncludeItemTypes=Movie,Episode&Limit=250&Fields=DateCreated")
        g = {}
        for x in r["Items"]:
            if x.get("LocationType") == "Virtual":
                continue
            serie = x["Type"] == "Episode"
            cle = (x.get("SeriesId"), x.get("ParentIndexNumber")) if serie else x["Id"]
            e = g.setdefault(cle, {"titre": x.get("SeriesName") if serie else x["Name"], "id": x.get("SeriesId") if serie else x["Id"],
                                   "quand": x["DateCreated"], "saison": x.get("ParentIndexNumber") if serie else None, "nums": []})
            # un arrivage = ce qui est entré dans les deux jours autour du dernier épisode
            if serie and x.get("IndexNumber") is not None and x["DateCreated"][:10] >= (datetime.fromisoformat(e["quand"][:10]) - timedelta(days=2)).date().isoformat():
                e["nums"].append(x["IndexNumber"])
        out, inv = [], self.titres.carte()[1]
        for e in list(g.values())[:12]:
            n, cle = len(set(e["nums"])), inv.get(e["id"])
            public = self.r["jellyfin_public"]
            out.append({"titre": e["titre"], "quand": e["quand"][:19] + "Z", "detail": None if e["saison"] is None else T("Saison {0}", e['saison']) if n > 3 else liste(e["nums"]) if n else None,
                        "affiche": f"affiche/{e['id']}", "fond": None,
                        "lien": lien_fiche(*cle, e["saison"]) if cle else f"{public}/web/#/details?id={e['id']}" if public else "#accueil"})
            if len(out) == 1 and cle:  # le premier est montré en grand
                try:
                    out[0]["fond"] = image(self.titres.bref(*cle)["fond"], "w1280")
                except (OSError, ValueError) as x:
                    print(f"titre {cle} : {x}", flush=True)
        return out

    def bloc_regarde(self, moi):
        """Lectures en cours sur Jellyfin, tous appareils confondus."""
        out, inv, limite = [], None, (datetime.now(timezone.utc) - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S")
        for s in self.jellyfin("GET", "/Sessions"):
            x = s.get("NowPlayingItem")
            if not x or not s.get("UserName") or max(s.get("LastPlaybackCheckIn") or "", s.get("LastActivityDate") or "") < limite:
                continue  # sans nouvelle depuis dix minutes : l'appareil s'est éteint sans prévenir
            serie = x.get("Type") == "Episode"
            inv = self.titres.carte()[1] if inv is None else inv
            cle, titre = inv.get(x.get("SeriesId") if serie else x["Id"]), x.get("SeriesName") if serie else x["Name"]
            try:
                titre = self.titres.bref(*cle)["titre"] if cle else titre
            except (OSError, ValueError) as e:
                print(f"titre {cle} : {e}", flush=True)
            n = x.get("ParentIndexNumber"), x.get("IndexNumber")
            out.append({"qui": s["UserName"], "titre": titre, "detail": T("S{0} É{1}", n[0], n[1]) if serie and None not in n else None,
                        "pause": bool((s.get("PlayState") or {}).get("IsPaused")), "lien": lien_fiche(*cle, n[0] if serie else None) if cle else None})
        return [x for i, x in enumerate(out) if x not in out[:i]]

    def bloc_demandes(self, moi):
        """Toutes les demandes pour un administrateur, les siennes seulement pour un membre."""
        if moi["admin"]:
            l = self.seerr("GET", "/request?take=50&sort=added&filter=pending")["results"] + self.seerr("GET", "/request?take=25&sort=added&filter=all")["results"]
        else:
            i = self.famille.numero(moi["jf"])
            # revérifié ici : ce qui sort ne dépend pas du seul filtre de Seerr
            l = [x for x in self.seerr("GET", f"/request?take=50&sort=added&filter=all&requestedBy={int(i)}")["results"] if x["requestedBy"]["id"] == i] if i else []
        vus, out = set(), []
        for x in l:
            if x["id"] in vus:
                continue
            vus.add(x["id"])
            genre, tmdb = x["type"], x["media"]["tmdbId"]
            try:
                f = self.titres.bref(genre, tmdb)
            except (OSError, ValueError):
                f = {"titre": T("Titre indisponible")}
            sorte, mot = titres.etat_demande(x)
            if sorte == "attente" and not moi["admin"]:
                sorte, mot = "neutre", T("En attente d'accord")
            saisons = sorted(s["seasonNumber"] for s in x.get("seasons") or [])
            out.append({"id": x["id"], "titre": f["titre"], "affiche": image(f.get("affiche"), "w185"), "qui": x["requestedBy"]["displayName"],
                        "quand": x["createdAt"], "genre": sorte, "etat": mot, "brut": x["status"],
                        "saisons": "" if genre != "tv" or not saisons else T("saison {0}", saisons[0]) if len(saisons) == 1 else langue.pluriel(len(saisons), "saison"), "lien": lien_fiche(genre, tmdb)})
        return out

    def bloc(self, nom, moi):
        """Un service en panne ne vide que son propre bloc."""
        f, ttl, _ = self.blocs[nom]
        cle = (nom, moi["jf"], bool(moi["admin"]))
        with self.verrou:
            if len(self.verrous) > 2000:
                self.verrous, self.cache = {}, {}
            v = self.verrous.setdefault(cle, threading.Lock())
        with v:
            c = self.cache.get(cle)
            if c and time.time() - c[0] < (ttl if c[1] is not None else min(ttl, 15)):
                return c[1]
            debut = time.time()
            try:
                r = f(moi)
            except Exception as e:
                print(f"{nom} : {type(e).__name__} {e}", flush=True)
                r = None
            self.cache[cle] = (debut, r)
            return r

    def oublier(self, nom):
        for k in [k for k in list(self.cache) if k[0] == nom]:
            self.cache.pop(k, None)

    def etat(self, noms, moi):
        noms = [n for n in noms if n in self.blocs and (moi["admin"] or self.blocs[n][2]) and (n != "livres" or self.livres.ouvert(moi))]
        return dict(zip(noms, self.ouvriers.map(lambda n: self.bloc(n, moi), noms)))

    def fiche(self, genre, i, moi):
        f = self.titres.lire(genre, i)
        if moi["admin"]:
            return f
        # un membre ne voit ni ce que les autres ont vu, ni ce qu'ils ont demandé
        vus, n = [v for v in f.get("vus") or [] if v["id"] == moi["jf"]], self.famille.numero(moi["jf"])
        f = dict(f, vus=vus, demandes=[dict(d, genre="neutre", etat=T("En attente d'accord")) if d["genre"] == "attente" else d for d in f["demandes"] if d["numero"] == n])
        if f["present"] and not vus:  # dans une bibliothèque qui ne lui est pas ouverte
            f.update(ferme=True, item=None, fichier=None, arrive=None)
        return f

    # ---------------------------------------------------------------- pour les arrivées
    def videos(self):
        """Clés de tout ce qui est sur Jellyfin. Un titre pas encore identifié attend le passage suivant."""
        inv, out = self.titres.carte()[1], []
        for x in self.jellyfin("GET", "/Items?Recursive=true&IncludeItemTypes=Movie,Episode&EnableImages=false&EnableUserData=false", delai=60)["Items"]:
            serie = x["Type"] == "Episode"
            cle, n = inv.get(x.get("SeriesId") if serie else x["Id"]), (x.get("ParentIndexNumber"), x.get("IndexNumber"))
            if cle and x.get("LocationType") != "Virtual" and not (serie and None in n):
                out.append("/".join(map(str, cle + n if serie else cle)))
        return out

    def demandes_acceptees(self):
        return [{"genre": x["type"], "tmdb": x["media"]["tmdbId"], "saisons": {s["seasonNumber"] for s in x.get("seasons") or []}, "numero": x["requestedBy"]["id"], "nom": x["requestedBy"]["displayName"]}
                for x in self.seerr("GET", "/request?take=200&sort=added&filter=all")["results"] if x["status"] not in (1, 3)]

    # ---------------------------------------------------------------- connexion
    def compter(self, quoi, ou=""):
        """Limite les essais. Par nom depuis une adresse, et par adresse : qui essaie des mots de passe ne ferme la porte qu'à lui-même. Par nom depuis partout, contre
        qui change d'adresse. Compté d'avance : des essais simultanés ne passent pas sous la limite."""
        t = (time.time(), quoi, ou)
        with self.verrou:
            self.echecs[:] = [x for x in self.echecs if t[0] - x[0] < 600]
            if sum(x[1:] == t[1:] for x in self.echecs) >= 12 or sum(x[2] == ou for x in self.echecs) >= 60 or sum(x[1] == quoi for x in self.echecs) >= 40 or len(self.echecs) >= 5000:
                raise Refus(T("Trop d'essais. Attends quelques minutes."))
            self.echecs.append(t)
        return t

    def reussi(self, t):
        with self.verrou:
            if t in self.echecs:
                self.echecs.remove(t)

    def ouvrir(self, x):
        j = secrets.token_urlsafe(32)
        self.famille.fermer("vue<?", time.time() - DUREE)
        self.db.ecrire("INSERT INTO session(jeton,vue,nom,jf,cle,admin) VALUES(?,?,?,?,?,?)", sha(j), time.time(), x["nom"], x["jf"], x["cle"], int(x["admin"]))
        return j

    def connexion(self, nom, mdp, ou=""):
        nom = nom.strip()[:60]
        t = self.compter(famille.slug(nom), ou)
        x = self.famille.identifier(nom, mdp[:200])
        if not x:
            raise Refus(T("Prénom ou mot de passe incorrect."))
        self.reussi(t)
        return self.ouvrir(x)

    def session(self, jeton):
        j = sha(jeton)
        s = self.db.un("SELECT * FROM session WHERE jeton=? AND vue>?", j, time.time() - DUREE)
        if not s:
            return None
        if not self.famille.valable(s):
            self.famille.fermer("jeton=?", j)
            return None
        if time.time() - s["vue"] > 86400:
            self.db.ecrire("UPDATE session SET vue=? WHERE jeton=?", time.time(), j)
        return s


class Requete(BaseHTTPRequestHandler):
    protocol_version, server_version, sys_version = "HTTP/1.1", "Pantouflarr", ""
    timeout = 10  # une connexion inactive occupe un fil, et une machine partagée en donne peu

    @property
    def a(self):
        return self.server.application

    def log_message(self, *a):
        pass

    def rendre(self, code, corps=b"", ctype="application/json; charset=utf-8", **h):
        if isinstance(corps, (dict, list)):
            corps = json.dumps(corps, ensure_ascii=False, separators=(",", ":"))
        if isinstance(corps, str):
            corps = corps.encode()
        if len(corps) > 2000 and "gzip" in self.headers.get("Accept-Encoding", "") and ctype.startswith(("application/json", "text/")):
            corps, h["Content_Encoding"], h["Vary"] = gzip.compress(corps, 5), "gzip", "Accept-Encoding"
        self.send_response(code)
        if self.close_connection:
            h["Connection"] = "close"
        h = {"Cache_Control": "no-store", "Content_Type": ctype, "Content_Length": len(corps), "X_Content_Type_Options": "nosniff",
             "Referrer_Policy": "no-referrer", "Content_Security_Policy": self.a.csp, **h}
        for k, v in h.items():
            self.send_header(k.replace("_", "-"), str(v))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corps)

    def cookie(self, v, duree=DUREE):
        return f"pantouflarr={v}; Path={self.a.r['chemin']}; Max-Age={duree}; HttpOnly; SameSite=Lax" + ("; Secure" if self.a.r["https"] else "")

    def adresse(self):
        """D'où vient la requête, d'après le proxy : il ajoute à la fin l'adresse qu'il voit, ce qui est devant peut être inventé. Vide si le proxy ne dit rien.
        En IPv6, chacun dispose d'un réseau /64 entier : il compte pour une adresse."""
        try:
            i = ipaddress.ip_address((self.headers.get_all("X-Forwarded-For") or [""])[-1].split(",")[-1].strip())
        except ValueError:
            return ""
        return str(ipaddress.ip_network((i, 64), False) if i.version == 6 else i)

    def autorise(self, p, permis):
        """Connecté, et pour un membre, seulement ce qui est dans `permis` : tout le reste est fermé par défaut."""
        c = dict(x.strip().split("=", 1) for x in self.headers.get("Cookie", "").split(";") if "=" in x)
        self.moi = self.a.session(c.get("pantouflarr", ""))
        if not self.moi:
            self.rendre(401, {"erreur": T("Connexion requise.")})
        elif not self.moi["admin"] and p not in permis:
            self.rendre(403, {"erreur": T("Réservé à l'administrateur.")})
        elif (p in LIVRES or p.startswith("/api/livre/")) and self.a.livres and not self.a.livres.ouvert(self.moi):
            self.rendre(403, {"erreur": T("Les livres ne te sont pas ouverts.")})
        else:
            return True

    def garder(self, f):
        u = urllib.parse.urlsplit(self.path)
        self.q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            f(u.path)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Refus as e:
            self.rendre(400, {"erreur": str(e)})
        except urllib.error.HTTPError as e:
            print(f"{u.path} : HTTP {e.code} {e.url}", flush=True)
            self.rendre(502, {"erreur": T("Jellyfin ou Seerr a refusé, réessaie.")})
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"{u.path} : {type(e).__name__} {e}", flush=True)
            self.rendre(502, {"erreur": T("Jellyfin ou Seerr ne répond pas pour l'instant.")})
        except Exception:
            traceback.print_exc()
            self.rendre(500, {"erreur": T("Problème inattendu, réessaie.")})

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        # un corps ici n'a pas de sens, et n'est pas lu : la connexion se ferme, sinon il passerait pour la requête suivante
        if self.headers.get("Transfer-Encoding") or self.headers.get_all("Content-Length", ["0"]) != ["0"]:
            self.close_connection = True
        self.garder(self.get)

    def do_POST(self):
        self.garder(self.post)

    def statique(self, p):
        """Un fichier de `static`, par son nom exact : aucun chemin venu de l'adresse n'est suivi."""
        nom = "index.html" if p == "/" else p[1:]
        if nom == "langue.js":
            self.rendre(200, langue.script(), TYPES[".js"], Cache_Control="public, max-age=31536000, immutable" if "v" in self.q else "no-cache")
            return True
        if not re.fullmatch(r"(polices/)?[a-z-]+\.(html|css|js|svg|png|woff2|webmanifest)", nom) or not os.path.isfile(os.path.join(STATIQUE, nom)):
            return False
        with open(os.path.join(STATIQUE, nom), "rb") as f:
            brut = f.read()
        if nom == "index.html":
            html = brut.decode().replace('lang="fr"', f'lang="{langue.code}"').replace("langue.js?v=", f"langue.js?v={langue.code}{langue.empreinte()}").replace("Cette page a besoin de JavaScript.", T("Cette page a besoin de JavaScript."))
            brut = extensions.page(html, self.a.extensions).encode()
        self.rendre(200, brut, TYPES[os.path.splitext(nom)[1]], Cache_Control="public, max-age=31536000, immutable" if "v" in self.q or nom.endswith(".woff2") else "no-cache")
        return True

    def get(self, p):
        if p == "/healthz":
            return self.rendre(200, "ok", "text/plain")
        if self.statique(p):
            return
        plus = re.fullmatch(r"/ext/([a-z0-9_]+)/(page\.(?:js|css))", p)
        if plus and plus[1] in self.a.extensions and plus[2] in dict(self.a.extensions[plus[1]].fichiers()):
            with open(os.path.join(self.a.extensions[plus[1]].dossier, plus[2]), "rb") as f:
                return self.rendre(200, f.read(), TYPES[os.path.splitext(plus[2])[1]], Cache_Control="public, max-age=31536000, immutable" if "v" in self.q else "no-cache")
        renvoi = re.fullmatch(r"/renvoi/([a-z0-9_]+)/([a-z_]+)", p)
        renvoi = renvoi and renvoi[1] in self.a.extensions and self.a.extensions[renvoi[1]].renvois.get(renvoi[2])
        if renvoi:
            return self.autorise(p, {p} if renvoi[1] else ()) and self.rendre(302, b"", "text/plain", Location=renvoi[0](self.moi, self.q))
        icone = re.fullmatch(r"/icone/([a-z0-9-]+)", p)
        affiche = re.fullmatch(r"/affiche/([0-9a-f]{32})", p)
        livre = re.fullmatch(r"/(couverture|epub)/(\d{1,9})", p) if self.a.livres else None
        if not p.startswith("/api/") and not affiche and not livre and not icone:
            return self.rendre(404, {"erreur": T("Introuvable.")})
        if not self.autorise("/affiche" if affiche else "/icone" if icone else f"/{livre[1]}" if livre else p, MEMBRE_GET):
            return
        a, moi = self.a, self.moi
        if icone:
            f = a.icone(icone[1])
            if not f:
                return self.rendre(404, {"erreur": T("Introuvable.")})
            with open(f, "rb") as x:
                return self.rendre(200, x.read(), TYPES[os.path.splitext(f)[1]], Cache_Control="private, max-age=86400")
        if affiche:
            try:
                i = a.jellyfin.affiche(affiche[1])
            except urllib.error.HTTPError:
                i = None
            return self.rendre(200, i[1], i[0], Cache_Control="private, max-age=86400") if i else self.rendre(404, {"erreur": T("Introuvable.")})
        if livre:
            return self.fichier_livre(livre[1], a.livres.calibre.livre(int(livre[2])))
        if p == "/api/etat":
            noms = self.q.get("blocs", "").split(",") if self.q.get("blocs") else ["arrives", "sorties", "demandes", "regarde", "regler", "noter", "livres", "disque", "transferts", "applis"]
            return self.rendre(200, dict(a.etat(noms, moi), moi=a.moi(moi), modules=a.ouverts(moi), liens={"jellyfin": a.r["jellyfin_public"], "infuse": a.r["affichage_infuse"],
                                                                                                              "applis": [x for x in a.raccourcis if moi["admin"] or x["membres"]]}))
        if p == "/api/notifs":
            return self.rendre(200, {"cle": a.notifs.publique})
        if p == "/api/chercher":
            return self.rendre(200, {"titres": a.titres.chercher(titre_demande(self.q.get("genre"), 0)[0], self.q.get("q", ""))})
        if p in ("/api/fiche", "/api/notes"):
            genre, i = titre_demande(self.q.get("genre"), self.q.get("id"))
            if p == "/api/notes":
                n = a.titres.notes(genre, i, a.notes_en_plus)
                if a.suivi:
                    n["noter"] = a.suivi.pour_fiche(moi["jf"], genre, i, bool(self.q.get("relire")))
                return self.rendre(200, n)
            try:
                return self.rendre(200, a.fiche(genre, i, moi))
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                raise Refus(T("Ce titre est introuvable."))
        if a.livres and p == "/api/livres":
            return self.rendre(200, a.livres.recherche(str(self.q.get("q", ""))[:100]))
        if a.livres and p == "/api/livre":
            return self.rendre(200, a.livres.dossier(a.livres.trouver(self.q), moi))
        if a.livres and p == "/api/livre/avis":
            return self.rendre(200, a.livres.avis(a.livres.trouver(self.q)))
        self.rendre(404, {"erreur": T("Introuvable.")})

    def fichier_livre(self, quoi, l):
        c = self.a.livres.calibre
        chemin = l and (c.couverture(l) if quoi == "couverture" else c.fichier(l, "EPUB"))
        if not chemin:
            return self.rendre(404, {"erreur": T("Introuvable.")})
        with open(chemin, "rb") as f:
            octets = f.read()
        if quoi == "couverture":
            return self.rendre(200, octets, "image/jpeg", Cache_Control="private, max-age=31536000, immutable")
        self.rendre(200, octets, "application/epub+zip", Content_Disposition=f'attachment; filename="{self.a.livres.nom_fichier(l, "EPUB")}"')

    def post_module(self, p, d, moi):
        """Les actions des services facultatifs. Rend faux si l'adresse n'existe pas ici."""
        a = self.a
        if a.suivi and p in ("/api/relier", "/api/noter"):
            try:
                (a.suivi.relier if p == "/api/relier" else a.suivi.agir)(moi["jf"], d)
            finally:
                a.oublier("noter")
            self.rendre(200, dict(a.etat(["noter"], moi), suivi=a.suivi.resume(moi["jf"])))
        elif a.regler and p == "/api/regler":
            a.regler.agir(str(d.get("cle")), str(d.get("quoi")), lambda: a.oublier("regler"))
            a.oublier("regler")
            self.rendre(200, a.etat(["regler"], moi))
        elif a.regler and p == "/api/relancer":
            a.regler.demander_relance(str(d.get("nom")), lambda: [a.oublier(n) for n in ("applis", "regler")])
            a.oublier("applis")
            self.rendre(200, a.etat(["applis"], moi))
        elif a.place and p == "/api/place":
            a.place.demander(d.get("noms"), lambda: [a.oublier(n) for n in ("place", "arrives", "disque")])
            a.oublier("place")
            self.rendre(200, {"ok": True})
        elif a.livres and p == "/api/kindle" and a.modules["kindle"]:
            a.livres.poser_mail(moi["jf"], d.get("mail"))
            self.rendre(200, {"moi": a.moi(moi)})
        elif a.livres and p.startswith("/api/livre/"):
            plus = {}
            try:
                if p == "/api/livre/demander":
                    plus["attente"] = a.livres.demander(moi, a.livres.trouver(d), d.get("langue"), d.get("auto") is True)
                elif p == "/api/livre/envoyer":
                    x = a.livres.trouver(d)
                    if not x.get("chemin"):
                        raise Refus(T("Ce livre n'est pas encore là."))
                    a.livres.envoyer(moi["jf"], x)
                elif p == "/api/livre/demande" and type(d.get("id")) is int:
                    a.livres.repondre(moi, d["id"], d.get("quoi"))
                else:
                    return False
            finally:
                a.oublier("livres")
            self.rendre(200, {**a.etat(["livres"], moi), **plus})
        else:
            return False
        return True

    def post(self, p):
        l = self.headers.get_all("Content-Length", ["0"])
        n = l[0]
        if len(l) > 1 or not re.fullmatch(r"[0-9]{1,9}", n) or int(n) > 5000 or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return self.rendre(413, {"erreur": T("Requête trop grosse.")})
        brut = self.rfile.read(int(n))
        # le type JSON et l'origine empêchent un autre site d'agir à la place de la personne
        if self.headers.get_content_type() != "application/json" or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return self.rendre(403, {"erreur": T("Requête refusée.")})
        try:
            d = json.loads(brut)
        except (ValueError, RecursionError):
            d = None
        if not isinstance(d, dict):
            return self.rendre(400, {"erreur": T("Requête illisible.")})
        a = self.a
        if p == "/api/connexion":
            return self.rendre(200, {"ok": True}, Set_Cookie=self.cookie(a.connexion(str(d.get("nom", "")), str(d.get("mdp", "")), self.adresse())))
        if p in ("/api/invitation", "/api/inscription"):
            t = a.compter("invitation", self.adresse())
            a.famille.invitation(d.get("code"))
            a.reussi(t)
            if p == "/api/invitation":
                return self.rendre(200, {"ok": True})
            nom = a.famille.inscrire(d.get("code"), d.get("nom"), d.get("mdp"))
            a.oublier("famille")
            x = a.famille.identifier(nom, d["mdp"])
            if not x:
                raise Refus(T("Ton compte est créé, connecte-toi avec."))
            return self.rendre(200, {"ok": True}, Set_Cookie=self.cookie(a.ouvrir(x)))
        ext = re.fullmatch(r"/api/ext/([a-z0-9_]+)/([a-z_]+)", p)
        ext = ext and a.extensions.get(ext[1]) and (a.extensions[ext[1]], ext[2])
        if not self.autorise(p, MEMBRE_POST | {p} if ext and ext[0].actions.get(ext[1], (0, False))[1] else MEMBRE_POST):
            return
        moi = self.moi
        if ext:
            try:
                r = ext[0].agir(ext[1], moi, d)
            finally:
                for n in ext[0].blocs:
                    a.oublier(n)
            return self.rendre(404, {"erreur": T("Introuvable.")}) if r is None else self.rendre(200, r)
        if p == "/api/sortir":
            a.famille.sortir(moi["cle"])
            a.famille.fermer("jeton=?", moi["jeton"])
            return self.rendre(200, {"ok": True}, Set_Cookie=self.cookie("", 0))
        if p == "/api/mdp":
            if moi["admin"]:
                raise Refus(T("Le mot de passe d'un administrateur se change dans Jellyfin."))
            t = a.compter(famille.slug(moi["nom"]), self.adresse())
            cle = a.famille.changer_mdp(moi, str(d.get("actuel", ""))[:200], d.get("nouveau"))
            a.reussi(t)
            a.db.ecrire("UPDATE session SET cle=? WHERE jeton=?", cle, moi["jeton"])
            a.famille.fermer("jf=? AND jeton!=?", moi["jf"], moi["jeton"])
            return self.rendre(200, {"ok": True})
        if p == "/api/notifs":
            if d.get("arreter"):
                a.notifs.oublier(d["arreter"], moi["jeton"])
                return self.rendre(200, {"ok": True})
            ab = d.get("abonnement") if isinstance(d.get("abonnement"), dict) else {}
            demandes = a.notifs.abonner(dict(ab, demandes=d.get("demandes")), moi["jeton"], moi["admin"])
            if not demandes:
                raise Refus(T("Ce navigateur n'est pas pris en charge."))
            if d.get("essai") and not a.notifs.envoyer(T("Notifications activées"), T("Tu seras prévenu ici quand une demande arrive."), "essai", ab["endpoint"]):
                raise Refus(T("La notification d'essai n'est pas partie, réessaie dans un instant."))
            return self.rendre(200, {"ok": True, "demandes": demandes})
        if p == "/api/demander":
            genre, i = titre_demande(d.get("genre"), d.get("id"))
            saisons = d.get("saisons") or []
            if not isinstance(saisons, list) or not all(type(x) is int and 0 < x < 1000 for x in saisons) or (genre == "tv") != bool(saisons):
                raise Refus(T("Choisis au moins une saison."))
            comme = a.famille.numero(moi["jf"])
            if not comme:
                raise Refus(T("Ton compte n'est pas relié à Seerr : connecte-toi une fois dans Seerr avec ce compte.") if moi["admin"] else T("Ton compte n'est pas encore relié aux demandes, préviens l'administrateur."))
            try:
                return self.rendre(200, {"ok": True, "attente": a.titres.demander(genre, i, saisons, comme)})
            finally:
                a.oublier("demandes")
        if p == "/api/demande" and type(d.get("id")) is int and d.get("reponse") in ("approve", "decline"):
            try:
                if a.seerr("GET", f"/request/{d['id']}")["status"] != 1:
                    raise Refus(T("Cette demande a déjà reçu une réponse."))
                a.seerr("POST", f"/request/{d['id']}/{d['reponse']}", delai=40)
                print(f"demande {d['id']} : {d['reponse']} par {moi['nom']}", flush=True)
            finally:
                a.oublier("demandes")
            return self.rendre(200, a.etat(["demandes"], moi))
        if p == "/api/famille":
            try:
                plus = a.famille.agir(d)
            finally:
                a.oublier("famille")
            return self.rendre(200, {**a.etat(["famille"], moi), **plus})
        if self.post_module(p, d, moi):
            return
        self.rendre(404, {"erreur": T("Introuvable.")})


class Serveur(ThreadingHTTPServer):
    daemon_threads, request_queue_size = True, 64

    def __init__(self, application):
        self.application, ou = application, application.r["serveur_ecoute"]
        self.unix = ou.startswith("unix:")
        if self.unix:
            self.address_family, adresse = socket.AF_UNIX, ou[5:]
        else:
            hote, port = ou.rsplit(":", 1)
            adresse = hote.strip("[]"), int(port)
            self.address_family = socket.AF_INET6 if ":" in adresse[0] else socket.AF_INET
        super().__init__(adresse, Requete)

    def server_bind(self):
        if not self.unix:
            return super().server_bind()
        if os.path.exists(self.server_address):
            os.unlink(self.server_address)
        socketserver.TCPServer.server_bind(self)
        os.chmod(self.server_address, 0o600)
        self.server_name, self.server_port = "pantouflarr", 0

    def get_request(self):
        s, qui = self.socket.accept()
        return s, qui or ("local", 0)


def verifier(r):
    """Essaie chaque service et dit en clair ce qui ne va pas."""
    def essai(nom, f):
        try:
            print(T("{0} : {1}", nom, f()))
            return True
        except urllib.error.HTTPError as e:
            print(T("{0} : la clé est refusée", nom) if e.code in (401, 403) else T("{0} : réponse {1}, l'adresse est-elle complète ?", nom, e.code))
        except PermissionError as e:
            print(e)
        except OSError as e:
            print(T("{0} : injoignable ({1})", nom, getattr(e, "reason", e)))
        except (ValueError, LookupError, TypeError, sqlite3.Error):
            print(T("{0} : ce qui répond à cette adresse n'est pas {0}", nom))
        return False
    j, s = Jellyfin(r["jellyfin_url"], r["jellyfin_cle"]), Seerr(r["seerr_url"], r["seerr_cle"])
    bons = [essai("Jellyfin", lambda: "ok, " + langue.pluriel(len([u["Name"] for u in j.gens()]), "compte")),
            essai("Seerr", lambda: "ok, " + langue.pluriel(len([u["id"] for u in s("GET", "/user?take=1000")["results"]]), "compte"))]
    for n, v, chemin in (("sonarr", "/api/v3", "/system/status"), ("radarr", "/api/v3", "/system/status"), ("prowlarr", "/api/v1", "/system/status"), ("shelfmark", "/api", "/status")):
        if r[f"{n}_url"]:
            bons.append(essai(n.capitalize(), lambda n=n, v=v, chemin=chemin: "ok" if isinstance(ACle(n, r[f"{n}_url"], r[f"{n}_cle"], v)("GET", chemin), dict) else [][0]))
    if r["qbittorrent_url"]:
        bons.append(essai("qBittorrent", lambda: f"ok, {len(QBit(r['qbittorrent_url'], r['qbittorrent_nom'], r['qbittorrent_mdp']).torrents())} torrents"))
    for x in r["applis"]:
        bons.append(essai(x["nom"], lambda u=x["url"]: repond(u) or "ok"))
    if r["livres_calibre"]:
        bons.append(essai("Calibre", lambda: "ok, " + langue.pluriel(len(calibre.Calibre(r["livres_calibre"], lambda *a, **k: "").lire()), "livre")))
    return all(bons)


def servir(a):
    s = Serveur(a)
    a.demarrer()
    print(T("Pantouflarr écoute sur {0}", a.r["serveur_ecoute"]), flush=True)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        sys.exit()
