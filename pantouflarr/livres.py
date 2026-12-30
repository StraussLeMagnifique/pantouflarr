"""Les livres : la bibliothèque Calibre, les demandes téléchargées par Shelfmark, l'envoi sur Kindle par mail.

Calibre range lui-même ce que Shelfmark télécharge (son « ajout automatique »). Ici on ne fait que repérer l'arrivée du livre.
`qui` : identifiant Jellyfin de la personne.
"""
import json
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from .langue import T
from . import catalogue, langue, texte
from .calibre import Calibre
from .services import Refus

ACTIFS = ("recherche", "telechargement", "import")
ETATS = {"attente": ("attente", "À approuver"), "recherche": ("neutre", "En recherche"), "telechargement": ("neutre", "Télécharge"), "import": ("neutre", "Rangement"),
         "introuvable": ("souci", "Introuvable"), "erreur": ("souci", "Échec"), "refus": ("neutre", "Refusée"), "pret": ("ok", "Arrivé")}
LANGUES = {"fr": "français", "en": "anglais"}
MOIS, SEMAINE = 30 * 86400, 7 * 86400
KINDLE = re.compile(r"[\w.+-]{1,64}@(free\.)?kindle\.com", re.A | re.I)
POIDS = 40 << 20  # Amazon et la plupart des serveurs mail refusent au-delà


def journal(m):
    print(f"livres : {m}", flush=True)


def iso(x):
    """Dates en secondes, ou texte de Calibre, sous une forme que tous les navigateurs lisent."""
    if not x:
        return None
    return datetime.fromtimestamp(x, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(x, (int, float)) else str(x)[:19].replace(" ", "T") + "Z"


def langue_item(x):
    """Langue d'une fiche du catalogue, d'après son résumé."""
    return "en" if texte.anglais(x["resume"]) == 1 else "fr"


def ressemble(l, x):
    a, b = set(texte.mots(l["titre"])), set(texte.mots(x["titre"].split(", tome ")[0]))
    return texte.nom(l["auteur"]) == texte.nom(x["auteur"]) and (a <= b or b <= a) or len(a & b) >= max(1, .7 * len(b))


def prochaine_nuit():
    n = datetime.now()
    c = n.replace(hour=3, minute=secrets.randbelow(50), second=0)
    return (c if c > n + timedelta(hours=1) else c + timedelta(days=1)).timestamp()


class Livres:
    def __init__(self, db, dossier, shelfmark=None, courriel=None, d_office=lambda qui: False):
        """courriel : {serveur, port, nom, mdp, de}, ou None ; d_office(qui) : ses demandes sont-elles acceptées sans attendre ?"""
        self.db, self.shelfmark, self.courriel, self.d_office = db, shelfmark, courriel, d_office
        self.calibre = Calibre(dossier, self.memoire)
        self.reveil, self.encours, self.chercheurs, self.fond = threading.Event(), set(), ThreadPoolExecutor(2, "livre"), ThreadPoolExecutor(1, "cycle")

    def memoire(self, genre, cle, duree, f, vide=None, passe=True):
        """Garde le résultat de f. vide : durée quand le résultat est vide. passe : en cas de panne, rendre l'ancien résultat."""
        r, t = self.db.un("SELECT * FROM memoire WHERE genre=? AND cle=?", genre, cle), time.time()
        if r and t - r["quand"] < (duree if vide is None or json.loads(r["contenu"]) else vide):
            return json.loads(r["contenu"])
        try:
            v = f()
        except Refus:
            if r and passe:
                return json.loads(r["contenu"])
            raise
        self.db.ecrire("INSERT OR REPLACE INTO memoire VALUES(?,?,?,?)", genre, cle, json.dumps(v, ensure_ascii=False), t)
        return v

    # --- catalogue
    def ranger(self, items):
        self.db.ecrire_tous("INSERT OR REPLACE INTO catalogue(id,titre,auteur,serie,tome,resume,genre,image) VALUES(?,?,?,?,?,?,?,?)",
                            [[x[k] for k in ("id", "titre", "auteur", "serie", "tome", "resume", "genre", "image")] for x in items])

    def item(self, i):
        return self.db.un("SELECT * FROM catalogue WHERE id=?", i)

    def chercher(self, q, attribut=None):
        q = re.sub(r"\s+", " ", q).strip()[:100]

        def f():
            l = catalogue.catalogue(q, attribut, langue.pays())
            self.ranger(l)
            return [x["id"] for x in l]
        return [x for x in map(self.item, self.memoire("recherche", (attribut or "") + ":" + texte.norm(q), SEMAINE, f)) if x]

    def possede(self, x, langue=None):
        langue, k, tous = langue or langue_item(x), texte.cles(x["titre"], x["auteur"]), self.calibre.livres()
        l = next((l for l in tous if l["langue"] == langue and texte.cle(l["titre"], l["auteur"]) in k), None)
        if not l and x.get("id"):  # rangé sous un autre titre, mais arrivé par une demande de cette fiche
            siens = {r["livre"] for r in self.db.tous("SELECT livre FROM livre_demande WHERE item=? AND etat='pret'", str(x["id"]))}
            l = next((l for l in tous if l["id"] in siens and l["langue"] == langue), None)
        return l

    def version(self, x, langue):
        """La fiche telle qu'il faut la chercher dans cette langue."""
        if langue == langue_item(x):
            return x
        t = self.memoire("titre", f"{langue}|{texte.cle(x['titre'], x['auteur'])}", 1e10, lambda: catalogue.traduire_titre(x["titre"], x["auteur"], langue), vide=SEMAINE, passe=False)
        return dict(x, titre=t or x["titre"], serie=None, tome=None) if t or langue == "en" else x

    def recherche(self, q):
        """Ceux de la bibliothèque, puis le catalogue : les titres qui commencent par la recherche d'abord, sauf si c'est un auteur qu'on cherche."""
        n = texte.norm(q)
        if len(n) < 2:
            return {"livres": [], "items": []}
        siens = [l for l in self.calibre.livres() if all(m in texte.norm(f"{l['titre']} {l['auteur']} {l['serie'] or ''}") for m in n.split())]
        autres = [x for x in self.chercher(q) if not self.possede(x)] if self.shelfmark else []
        if sum(set(n.split()) <= set(texte.norm(x["auteur"]).split()) for x in autres) * 2 < len(autres):
            autres.sort(key=lambda x: not f"{texte.norm(x['titre'])} ".startswith(n + " "))
        return {"livres": [self.court(l) for l in siens[:40]], "items": [self.court(x) for x in autres]}

    # --- cycles : l'ordre vient du catalogue, sinon de Wikidata
    def cycle(self, x):
        """{"nom", "n", "tomes": [{"n", "id", "t"}]} si on le connaît déjà. Sinon {} tout de suite, et le calcul part en arrière-plan : il prend une dizaine de secondes."""
        langue = x.get("langue") or langue_item(x)
        k = f"{langue}|{texte.cle(x['titre'], x['auteur'])}"
        r = self.db.un("SELECT * FROM memoire WHERE genre='cycle' AND cle=?", k)
        c = json.loads(r["contenu"]) if r else {}
        if (not r or time.time() - r["quand"] > (MOIS if c else SEMAINE)) and k not in self.encours:
            self.encours.add(k)

            def f():
                try:
                    self.memoire("cycle", k, MOIS, lambda: self.calculer_cycle(x, langue), vide=SEMAINE)
                except Exception as e:
                    journal(f"cycle de {x['titre']} : {type(e).__name__} {e}")
                finally:
                    self.encours.discard(k)
            self.fond.submit(f)
        return c

    def calculer_cycle(self, x, langue):
        d = self.db.un("SELECT item FROM livre_demande WHERE livre=? AND etat='pret'", x["id"]) if x.get("chemin") else None
        d = d and self.item(d["item"])
        titres, qui = [x["titre"]] + ([d["titre"]] if d else []), texte.nom(x["auteur"])
        siens = {y["id"]: y for y in self.chercher(f"{x.get('serie') or titres[-1]} {qui}") + self.chercher(x["auteur"].split(", ")[0], "authorTerm")
                 if texte.nom(y["auteur"]) == qui and (y["genre"] != "BD" or x.get("genre") == "BD") and not catalogue.ANNEXE.search(y["titre"])}.values()

        def place(y):
            return (y["serie"], y["tome"]) if y.get("serie") and y.get("tome") else texte.numero(y["titre"])

        def fiche(nom):
            n = texte.norm(nom)
            return next((y for y in siens if texte.norm(y["titre"]) == n), None) or next((y for y in siens if n in texte.morceaux(y["titre"])), None)
        nom, n = place(x)
        if not n:
            nom, n = next((place(y) for y in map(fiche, titres) if y and place(y)[1]), (None, None))
        tomes = {}
        for y in siens if n else ():
            a, b = place(y)
            if b and texte.norm(a) == texte.norm(nom) and langue_item(y) == "fr":
                tomes.setdefault(b, {"n": b, "id": y["id"], "t": y["titre"] if langue == "fr" else None})
        if not n or n + 1 not in tomes:
            w = catalogue.cycle(titres, x["auteur"])
            if w and len(w["tomes"]) > len(tomes):
                nom, n, tomes = w["noms"].get(langue) or w["noms"].get("fr") or w["noms"].get("en"), w["n"], {}
                for b, noms in sorted(w["tomes"].items()):
                    y = next((y for v in ("fr", "en") if v in noms and (y := fiche(noms[v]))), None)
                    if not y and b == n + 1:
                        for v, pays in (("fr", "fr"), ("en", "gb")):
                            if not y and v in noms and (v == "fr" or langue == "en") and (y := catalogue.trouver(noms[v], x["auteur"], pays)):
                                self.ranger([y])
                    if y:
                        tomes[b] = {"n": b, "id": y["id"], "t": noms.get(langue)}
        return {"nom": nom, "n": n, "tomes": [tomes[b] for b in sorted(tomes) if b != n]} if nom and n and set(tomes) - {n} else {}

    def suite(self, l):
        """Le tome qui suit un livre de la bibliothèque, ou None."""
        c = self.cycle(l)
        t = next((t for t in c.get("tomes", ()) if t["n"] == c["n"] + 1), None)
        y = t and self.item(t["id"])
        if not y:
            return None
        la = self.possede(y, l["langue"]) or t["t"] and self.possede(dict(y, titre=t["t"]), l["langue"]) or None
        d = self.db.un("SELECT * FROM livre_demande WHERE item=? AND langue=? ORDER BY id DESC", y["id"], l["langue"])
        return {"n": t["n"], "nom": c["nom"], "t": t["t"] or y["titre"], "en": l["langue"] == "en", "item": self.court(la or y), "demande": d and self.demande(d)}

    def famille(self, x):
        """Autres tomes du même cycle, sinon autres livres de l'auteur."""
        c = self.cycle(x)
        if c:
            return T("Dans le même cycle"), [y for y in (self.item(t["id"]) for t in c["tomes"]) if y][:14]
        qui = texte.nom(x["auteur"])
        return T("Du même auteur"), [y for y in self.chercher(x["auteur"], "authorTerm") if texte.nom(y["auteur"]) == qui and texte.cle(y["titre"], y["auteur"]) != texte.cle(x["titre"], x["auteur"])][:12]

    def avis(self, x):
        """Avis des lecteurs, gardés un mois (une semaine quand il n'y en a pas)."""
        return self.memoire("avis", texte.cle(x["titre"], x["auteur"]), MOIS, lambda: catalogue.avis(x["titre"], x["auteur"], x.get("langue") or langue_item(x)), vide=SEMAINE)

    # --- pour la page
    def court(self, x):
        la = bool(x.get("chemin"))
        img = (f"couverture/{x['id']}?v={x['version']}" if x["version"] else None) if la else (x["image"] or "").replace("600x900bb", "300x450bb") or None
        return {"id": x["id"], "t": x["titre"], "a": x["auteur"], "img": img, "own": la, "en": (x["langue"] if la else langue_item(x)) == "en", "lien": f"#livre/{'b' if la else 'i'}/{x['id']}"}

    def demande(self, d):
        x, (genre, mot) = self.item(d["item"]), ETATS[d["etat"]]
        mot = T(mot)
        if d["etat"] == "telechargement" and d["pct"]:
            mot = T("Télécharge, {0} %", d['pct'])
        return {"id": d["id"], "titre": x["titre"] if x else T("Titre indisponible"), "affiche": (x["image"] or "").replace("600x900bb", "120x180bb") if x else "", "numero": d["qui"], "qui": d["nom"],
                "quand": iso(d["creee"]), "genre": genre, "etat": mot, "brut": d["etat"], "en": d["langue"] == "en", "msg": d["message"],
                "lien": f"#livre/b/{d['livre']}" if d["etat"] == "pret" and d["livre"] else f"#livre/i/{d['item']}"}

    @staticmethod
    def discrete(d, qui):
        """Une demande vue par un membre : à approuver, elle n'est pour lui qu'en attente ; celle d'un autre ne dit pas de qui elle vient."""
        d = dict(d, genre="neutre", etat=T("En attente d'accord")) if d["genre"] == "attente" else d
        return d if d["numero"] == qui else dict(d, numero="", qui="", msg="")

    def resume(self, moi):
        q, a = ("1", ()) if moi["admin"] else ("qui=?", (moi["jf"],))
        l = self.db.tous(f"SELECT * FROM livre_demande WHERE {q} AND etat='attente' ORDER BY id DESC", *a) + self.db.tous(f"SELECT * FROM livre_demande WHERE {q} AND etat!='attente' ORDER BY id DESC LIMIT 30", *a)
        l = [self.demande(d) for d in l]
        return {"livres": [dict(self.court(b), quand=iso(b["ajout"])) for b in self.calibre.livres()[:12]], "demandes": l if moi["admin"] else [self.discrete(d, moi["jf"]) for d in l]}

    def trouver(self, q):
        """Un livre rangé (b=23) ou une fiche du catalogue (i=a123), qu'on possède peut-être."""
        b, i = str(q.get("b") or ""), str(q.get("i") or "")
        x = self.calibre.livre(int(b)) if re.fullmatch(r"\d{1,9}", b) else self.item(i) if re.fullmatch(r"a\d{1,20}", i) else None
        if not x:
            raise Refus(T("Ce livre est introuvable."))
        return x if x.get("chemin") else self.possede(x) or x

    def dossier(self, x, moi):
        """Tout sur un livre : qui l'a demandé, qui l'a reçu, la suite, les livres voisins. Un membre ne voit que ce qui le concerne."""
        la, chef = bool(x.get("chemin")), moi["admin"]
        d = [self.demande(d) for d in self.db.tous(f"SELECT * FROM livre_demande WHERE {'livre' if la else 'item'}=? ORDER BY id DESC", x["id"])]
        noms = {s["jf"]: s["nom"] for s in self.db.tous("SELECT jf, nom FROM session")}
        recus = [{"qui": noms.get(e["qui"], T("Un membre")), "quand": iso(e["quand"]), "moi": e["qui"] == moi["jf"]} for e in self.db.tous("SELECT * FROM envoi WHERE livre=? ORDER BY quand DESC", x["id"])] if la else []
        s = self.suite(x) if la else None
        if s and s["demande"] and not chef:
            s["demande"] = self.discrete(s["demande"], moi["jf"])
        try:
            titre, l = self.famille(x) if self.shelfmark else ("", [])
        except Refus:  # le catalogue en ligne ne répond pas : le reste de la fiche s'affiche quand même
            titre, l = "", []
        encours = next((y for y in d if y["brut"] not in ("pret", "refus")), None)
        return {**self.court(x), "g": x.get("genre"), "d": x["resume"], "s": x["serie"], "n": x["tome"], "f": sorted(x["formats"]) if la else [], "quand": iso(x.get("ajout")),
                "demandes": d if chef else [self.discrete(y, moi["jf"]) for y in d if y["numero"] == moi["jf"]], "demande": encours and (encours if chef else self.discrete(encours, moi["jf"])),
                "recus": recus if chef else [r for r in recus if r["moi"]], "moi": any(r["moi"] for r in recus), "suite": s, "liseuse": self.liseuse(moi),
                "voisins": {"titre": titre, "items": [self.court(self.possede(y) or y) for y in l]}}

    # --- demandes
    def noter(self, d, **k):
        k["change"] = time.time()
        self.db.ecrire(f"UPDATE livre_demande SET {','.join(x + '=?' for x in k)} WHERE id=?", *k.values(), d["id"])
        d.update(k)

    def demander(self, moi, x, langue, auto):
        if not self.shelfmark:
            raise Refus(T("Les demandes de livres ne sont pas activées ici."))
        if langue not in LANGUES:
            raise Refus(T("Choisis une langue."))
        if x.get("chemin"):  # déjà là dans une langue, demandé dans l'autre
            if x["langue"] == langue:
                raise Refus(T("Ce livre est déjà dans la bibliothèque."))
            y = catalogue.trouver(x["titre"], x["auteur"], "gb" if x["langue"] == "en" else "fr")
            if not y:
                raise Refus(T("Le catalogue ne connaît pas ce livre dans l'autre langue."))
            self.ranger([y])
            x = y
        if self.possede(x, langue):
            raise Refus(T("Ce livre est déjà dans la bibliothèque."))
        d = self.db.un("SELECT * FROM livre_demande WHERE qui=? AND item=? AND langue=? AND etat NOT IN ('pret','refus') ORDER BY id DESC", moi["jf"], x["id"], langue)
        direct, t = bool(moi["admin"] or self.d_office(moi["jf"])), time.time()
        if d:
            self.noter(d, auto=int(auto))
            if d["etat"] in ("introuvable", "erreur"):
                self.noter(d, etat="recherche", message="", nuits=0)
        else:
            if self.db.un("SELECT count(*) n FROM livre_demande WHERE qui=? AND etat NOT IN ('pret','refus')", moi["jf"])["n"] >= 30:
                raise Refus(T("Tu as déjà beaucoup de demandes en cours, attends qu'elles arrivent."))
            self.db.ecrire("INSERT INTO livre_demande(qui,nom,item,langue,etat,auto,base,creee,change) VALUES(?,?,?,?,?,?,?,?,?)", moi["jf"], moi["nom"], x["id"], langue, "recherche" if direct else "attente",
                           int(auto), max([l["id"] for l in self.calibre.livres()], default=0), t, t)
            journal(f"{x['titre']} / {x['auteur']} demandé en {LANGUES[langue]} par {moi['nom']}")
        self.reveil.set()
        return not direct

    def repondre(self, moi, i, quoi):
        d = self.db.un("SELECT * FROM livre_demande WHERE id=?", i)
        if not d or not moi["admin"] and d["qui"] != moi["jf"]:
            raise Refus(T("Cette demande n'existe plus."))
        if quoi in ("accepter", "refuser"):
            if not moi["admin"]:
                raise Refus(T("Réservé à l'administrateur."))
            if d["etat"] != "attente":
                raise Refus(T("Cette demande a déjà reçu une réponse."))
            self.noter(d, etat="recherche" if quoi == "accepter" else "refus")
        elif quoi in ("reessayer", "francais") and d["etat"] in ("introuvable", "erreur"):
            self.noter(d, etat="recherche", message="", nuits=0, livre=None, **({"langue": "fr", "deja": "[]"} if quoi == "francais" else {}))
        else:
            raise Refus(T("C'est déjà réglé, ou la liste a changé."))
        self.reveil.set()

    def telecharger(self, x, langue, deja, autre):
        """Cherche le meilleur fichier et lance son téléchargement. Rend son identifiant, ou None si rien ne convient."""
        t, a = x["titre"], x["auteur"]
        qui, sig, essais, erreur, vu = texte.nom(a), " ".join(texte.mots(t)), [], None, False
        for q in (f"{t} {qui}", t if len(sig) > 6 else "") if langue == "en" else (f"{t} {qui}", f"{sig} {qui}", t):
            if q and texte.norm(q) not in [texte.norm(y) for y in essais]:
                essais.append(q)
        for q in essais:
            try:
                l = self.shelfmark("GET", "/releases", provider="manual", book_id="pantouflarr", title=t, author=a, manual_query=q, content_type="ebook", languages=langue, delai=240)["releases"]
            except (OSError, ValueError, KeyError) as e:
                erreur = e
                continue
            vu, r = True, texte.choisir(l or [], t, a, x.get("serie"), x.get("tome"), deja, langue, autre)
            if r:
                self.shelfmark("POST", "/releases/download", dict(r, content_type="ebook", title=t, author=a, preview=x.get("image")), 60)
                journal(f"{t} <- {r.get('indexer') or r.get('source')} « {r.get('title')} »")
                return r["source_id"]
        if not vu:
            raise erreur
        return None

    def etape_recherche(self, d):
        try:
            x, langue = self.item(d["item"]), d["langue"]
            jumelle = self.db.un("SELECT * FROM livre_demande WHERE item=? AND langue=? AND id!=? AND etat IN ('telechargement','import')", d["item"], langue, d["id"])
            if jumelle:
                return self.noter(d, etat=jumelle["etat"], tache=jumelle["tache"], base=jumelle["base"])
            y = self.version(x, langue)
            if l := self.possede(x, langue) or self.possede(y, langue):
                return self.noter(d, etat="import", livre=l["id"])
            deja = json.loads(d["deja"])
            tache = self.telecharger(y, langue, deja, x["titre"] if langue_item(x) == "fr" else None)
            if not tache:
                return self.noter(d, etat="introuvable", prochain=prochaine_nuit(), nuits=d["nuits"] + 1, message="")
            self.noter(d, etat="telechargement", pct=0, tache=tache, deja=json.dumps(deja + [tache]))
        except Refus as e:
            self.noter(d, etat="introuvable", prochain=time.time() + 1800, message=str(e))
        except (OSError, ValueError, KeyError) as e:
            journal(f"recherche : {type(e).__name__} {e}")
            self.noter(d, etat="introuvable", prochain=time.time() + 1800, message=T("Le service de téléchargement ne répond pas."))
        except Exception:
            traceback.print_exc()
            self.noter(d, etat="introuvable", prochain=time.time() + 3600, message=T("Problème inattendu"))
        finally:
            self.encours.discard(d["id"])
            self.reveil.set()

    def etape_telechargement(self, d, statut):
        casier, t = next(((k, v[d["tache"]]) for k, v in statut.items() if isinstance(v, dict) and d["tache"] in v), (None, None))
        if casier == "complete":
            self.noter(d, etat="import", pct=100)
        elif casier in ("error", "cancelled") or casier is None and time.time() - d["change"] > 180:
            journal(f"échec du téléchargement (demande {d['id']}, {casier})")
            if len(json.loads(d["deja"])) >= 4:
                self.noter(d, etat="introuvable", prochain=prochaine_nuit(), nuits=d["nuits"] + 1, message=T("Les fichiers trouvés ne fonctionnent pas"))
            else:
                self.noter(d, etat="recherche", pct=0)
        elif t:
            p = max(d["pct"], min(99, int(t.get("progress") or 0) if isinstance(t, dict) else 0))
            if p != d["pct"]:
                self.noter(d, pct=p)

    def etape_import(self, d):
        x, l, langue = self.item(d["item"]), d["livre"] and self.calibre.livre(d["livre"]), d["langue"]
        if not l:
            try:
                y = self.version(x, langue)
            except Refus:
                y = x
            neufs = [l for l in self.calibre.livres() if l["id"] > d["base"]]
            l = next((l for l in neufs if ressemble(l, y)), None)
            pris = {r["livre"] for r in self.db.tous("SELECT livre FROM livre_demande WHERE livre IS NOT NULL")}
            libres = [l for l in neufs if l["id"] not in pris]
            if not l and len(libres) == 1 and time.time() - d["change"] > 90:  # titre très différent dans le fichier
                l = libres[0]
            if not l:
                if time.time() - d["change"] > 900:
                    self.noter(d, etat="erreur", message=T("Téléchargé, mais Calibre ne l'a pas rangé"))
                return
        surprise = "" if l["langue"] == langue else T("Le fichier reçu est en {0}", T(LANGUES[l['langue']]))
        self.noter(d, etat="pret", livre=l["id"], message=surprise)
        journal(f"arrivé : {l['titre']} (livre {l['id']}, demande {d['id']}) {surprise}")
        if d["auto"] and not surprise:
            try:
                self.envoyer(d["qui"], l)
            except Refus as e:
                self.noter(d, message=T("Pas envoyé : {0}", e))

    def avancer(self):
        """Fait avancer chaque demande d'un pas. Rend vrai s'il en reste en route."""
        self.db.ecrire("UPDATE livre_demande SET etat='recherche' WHERE etat='introuvable' AND prochain<? AND nuits<=30", time.time())
        l = self.db.tous("SELECT * FROM livre_demande WHERE etat IN ('recherche','telechargement','import') ORDER BY id")
        statut = self.shelfmark("GET", "/status", delai=60) if any(d["etat"] == "telechargement" for d in l) else {}
        for d in l:
            if d["etat"] == "recherche" and d["id"] not in self.encours:
                self.encours.add(d["id"])
                self.chercheurs.submit(self.etape_recherche, d)
            elif d["etat"] == "telechargement":
                self.etape_telechargement(d, statut)
            elif d["etat"] == "import":
                self.etape_import(d)
        return bool(l)

    def demarrer(self):
        def f():
            while True:
                actif = False
                try:
                    actif = self.avancer()
                except Exception as e:
                    journal(f"suivi : {type(e).__name__} {e}")
                    time.sleep(20)
                self.reveil.wait(3 if actif else 30)
                self.reveil.clear()
        threading.Thread(target=f, daemon=True).start()

    # --- Kindle
    def mail(self, qui):
        r = self.db.un("SELECT mail FROM liseuse WHERE qui=?", qui)
        return r and r["mail"]

    def poser_mail(self, qui, mail):
        """Seulement une adresse Kindle : l'app ne doit pas pouvoir écrire à n'importe qui."""
        mail = str(mail or "").strip()
        if not mail:
            return self.db.ecrire("DELETE FROM liseuse WHERE qui=?", qui)
        if not KINDLE.fullmatch(mail):
            raise Refus(T("Écris l'adresse de ta Kindle, elle finit par @kindle.com."))
        self.db.ecrire("INSERT OR REPLACE INTO liseuse VALUES(?,?)", qui, mail)

    def envoyer(self, qui, l):
        c, mail = self.courriel, self.mail(qui)
        if not c or not mail:
            raise Refus(T("Ajoute d'abord l'adresse de ta Kindle dans ton profil.") if c else T("L'envoi par mail n'est pas réglé ici."))
        fmt = next((f for f in ("EPUB", "PDF") if self.calibre.fichier(l, f)), None)
        if not fmt:
            raise Refus(T("Ce livre est en {0}, un format qu'Amazon refuse par mail.", next(iter(l['formats']))))
        p = self.calibre.fichier(l, fmt)
        if os.path.getsize(p) > POIDS:
            raise Refus(T("Ce livre est trop lourd pour partir par mail."))
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = c["de"], mail, re.sub(r"\s+", " ", l["titre"])
        m.set_content(T("Envoyé par Pantouflarr."))
        with open(p, "rb") as f:
            m.add_attachment(f.read(), maintype="application", subtype="epub+zip" if fmt == "EPUB" else "pdf", filename=self.nom_fichier(l, fmt))
        try:
            with (smtplib.SMTP_SSL(c["serveur"], c["port"], timeout=60, context=ssl.create_default_context()) if c["port"] == 465 else smtplib.SMTP(c["serveur"], c["port"], timeout=60)) as s:
                if c["port"] != 465:
                    s.ehlo()
                    if s.has_extn("starttls"):
                        s.starttls(context=ssl.create_default_context())
                    elif c["nom"]:
                        raise smtplib.SMTPException(T("connexion non chiffrée, mot de passe pas envoyé"))
                if c["nom"]:
                    s.login(c["nom"], c["mdp"])
                s.send_message(m)
        except (OSError, smtplib.SMTPException) as e:
            journal(f"envoi : {type(e).__name__} {e}")
            raise Refus(T("Le serveur mail a refusé l'envoi."))
        self.db.ecrire("INSERT OR REPLACE INTO envoi VALUES(?,?,?)", qui, l["id"], time.time())
        journal(f"livre {l['id']} envoyé")

    @staticmethod
    def nom_fichier(l, fmt):
        return (texte.norm(l["titre"]).replace(" ", "-")[:60] or "livre") + "." + fmt.lower()

    def ouvert(self, moi):
        """Cette personne a-t-elle accès aux livres ?"""
        return True

    def liseuse(self, moi):
        return "kindle" if self.courriel and self.mail(moi["jf"]) else None

    def oublier(self, qui):
        """Compte supprimé : son adresse et ses demandes partent avec."""
        for t in ("liseuse", "envoi", "livre_demande"):
            self.db.ecrire(f"DELETE FROM {t} WHERE qui=?", qui)

    # --- pour les notifications
    def arrivees(self):
        """[{id, titre, qui, nom, pret, lien, quand}]"""
        l = [(d, self.demande(d)) for d in self.db.tous("SELECT * FROM livre_demande WHERE etat NOT IN ('attente','refus') ORDER BY id DESC LIMIT 200")]
        return [{"id": d["id"], "titre": x["titre"], "qui": d["qui"], "nom": d["nom"], "pret": d["etat"] == "pret", "lien": x["lien"], "quand": d["creee"]} for d, x in l]
