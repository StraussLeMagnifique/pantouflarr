"""La famille : connexion avec le compte Jellyfin, invitations, comptes Jellyfin et Seerr.

Chacun garde le jeton que Jellyfin lui a donné : compte supprimé, désactivé ou mot de passe changé, Jellyfin l'annule et la session se ferme.
Un administrateur de Jellyfin est administrateur ici.
"""
import re
import secrets
import threading
import time
import unicodedata
import urllib.error

from .langue import T
from .services import Refus

VERIFIER = 300  # secondes entre deux contrôles d'un jeton auprès de Jellyfin
VALIDE = 7 * 86400
LETTRES = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans I, O, 0 ni 1
NOM = re.compile(r"[^\W_][\w .'-]{0,31}")
ADMIN, DEMANDER, D_OFFICE = 2, 32, 128  # droits de Seerr


def slug(nom):
    s = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def norme(i):
    """Jellyfin et Seerr n'écrivent pas toujours les identifiants avec les mêmes tirets."""
    return (i or "").replace("-", "").lower()


def verifier_mdp(mdp):
    if not isinstance(mdp, str) or not 8 <= len(mdp) <= 100 or "\n" in mdp:
        raise Refus(T("Le mot de passe doit faire entre 8 et 100 caractères."))


class Famille:
    comptes = ["Jellyfin", "Seerr"]

    def __init__(self, db, jellyfin, seerr):
        self.db, self.jellyfin, self.seerr = db, jellyfin, seerr
        self.vus, self.ids = {}, (0, {})  # jeton -> dernier contrôle ; compte Jellyfin -> numéro Seerr
        self.verrou = threading.Lock()
        self.oublis = []  # à appeler quand un compte est supprimé

    # --- connexion
    def identifier(self, nom, mdp):
        """{nom, jf, cle, admin}, ou None. « zoe » trouve « Zoé » si une seule personne correspond."""
        gens = self.jellyfin.gens()
        l = [u for u in gens if u["Name"].lower() == nom.lower()] or [u for u in gens if slug(nom) and slug(u["Name"]) == slug(nom)]
        if len(l) != 1 or not mdp:
            return None
        try:
            r = self.jellyfin.entrer(l[0]["Name"], mdp)
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                return None
            raise
        return {"nom": r["User"]["Name"], "jf": r["User"]["Id"], "cle": r["AccessToken"], "admin": bool(r["User"]["Policy"]["IsAdministrator"])}

    def valable(self, s):
        """Vrai si la session tient toujours. Met à jour s["admin"] si Jellyfin a changé ses droits."""
        if time.time() - self.vus.get(s["jeton"], 0) < VERIFIER:
            return True
        try:
            u = self.jellyfin("GET", "/Users/Me", jeton=s["cle"])
        except urllib.error.HTTPError as e:
            return e.code not in (401, 403, 404)
        except OSError:
            return True  # Jellyfin arrêté : la session continue, contrôle au prochain passage
        if norme(u["Id"]) != norme(s["jf"]) or u["Policy"]["IsDisabled"]:
            return False
        s["admin"] = int(bool(u["Policy"]["IsAdministrator"]))
        self.db.ecrire("UPDATE session SET admin=? WHERE jeton=?", s["admin"], s["jeton"])
        self.vus[s["jeton"]] = time.time()
        return True

    def fermer(self, q, *a):
        """Ferme les sessions choisies, et les notifications qui vont avec."""
        for s in self.db.tous(f"SELECT jeton FROM session WHERE {q}", *a):
            self.db.ecrire("DELETE FROM abonne WHERE jeton=?", s["jeton"])
            self.db.ecrire("DELETE FROM session WHERE jeton=?", s["jeton"])
            self.vus.pop(s["jeton"], None)

    def sortir(self, cle):
        try:
            self.jellyfin("POST", "/Sessions/Logout", jeton=cle)
        except OSError:
            pass

    def changer_mdp(self, moi, actuel, nouveau):
        """Rend le nouveau jeton de cet appareil : Jellyfin ferme toutes les connexions ouvertes."""
        verifier_mdp(nouveau)
        x = self.identifier(moi["nom"], actuel)
        if not x or x["jf"] != moi["jf"]:
            raise Refus(T("Le mot de passe actuel est incorrect."))
        if actuel == nouveau:
            raise Refus(T("C'est déjà ton mot de passe."))
        self.poser_mdp(moi["jf"], nouveau, True)
        n = self.identifier(moi["nom"], nouveau)
        if not n:
            raise Refus(T("Le mot de passe est changé, reconnecte-toi."))
        return n["cle"]

    def poser_mdp(self, jf, mdp, lui_meme=False):
        self.jellyfin("POST", f"/Users/Password?userId={jf}", {"NewPw": mdp})

    # --- Seerr
    def comptes_seerr(self):
        return {norme(u["jellyfinUserId"]): u for u in self.seerr("GET", "/user?take=1000&sort=created")["results"] if u.get("jellyfinUserId")}

    def numero(self, jf):
        """Numéro d'une personne dans Seerr, pour demander en son nom et avec ses droits. None si elle n'y est pas."""
        if time.time() - self.ids[0] > 600 or norme(jf) not in self.ids[1] and time.time() - self.ids[0] > 15:
            self.ids = (time.time(), {k: u["id"] for k, u in self.comptes_seerr().items()})
        return self.ids[1].get(norme(jf))

    def d_office(self, jf):
        """Ses demandes sont-elles acceptées sans attendre ? Le même droit que dans Seerr."""
        try:
            return bool((self.comptes_seerr().get(norme(jf)) or {}).get("permissions", 0) & (D_OFFICE | ADMIN))
        except (OSError, ValueError):
            return False

    def ouverte(self, jf):
        """Cette personne voit-elle toutes les bibliothèques, sans limite d'âge ? Sinon, elle ne voit pas les sorties à venir, que rien ne trie."""
        p = next((u["Policy"] for u in self.jellyfin.gens() if u["Id"] == jf), {})
        return bool(p.get("EnableAllFolders")) and p.get("MaxParentalRating") is None and not p.get("BlockedTags")

    def relier(self, jf, auto):
        """Importe le compte Jellyfin dans Seerr s'il n'y est pas, puis fixe ses droits."""
        u = self.comptes_seerr().get(norme(jf))
        if not u:
            self.seerr("POST", "/user/import-from-jellyfin", {"jellyfinUserIds": [norme(jf)]}, delai=40)
            u = self.comptes_seerr().get(norme(jf))
            if not u:
                raise Refus(T("Seerr n'a pas importé le compte. Vérifie sa connexion à Jellyfin."))
        self.ids = (0, {})
        if not u["permissions"] & ADMIN:
            droits = u["permissions"] & ~D_OFFICE | DEMANDER | (D_OFFICE if auto else 0)
            if droits != u["permissions"]:
                self.seerr("POST", f"/user/{u['id']}/settings/permissions", {"permissions": droits})

    # --- invitations
    def inviter(self, auto):
        code = "".join(secrets.choice(LETTRES) for _ in range(12))
        self.db.ecrire("DELETE FROM invitation WHERE fin<?", time.time() - 30 * 86400)
        self.db.ecrire("INSERT INTO invitation VALUES(?,?,?,?,NULL,NULL)", code, time.time(), time.time() + VALIDE, int(bool(auto)))
        return code

    @staticmethod
    def nettoyer(code):
        return re.sub(r"[^A-Z0-9]", "", str(code).upper())[:20]

    def invitation(self, code):
        i = self.db.un("SELECT * FROM invitation WHERE code=?", self.nettoyer(code))
        if not i or i["utilise"] or i["fin"] < time.time():
            raise Refus(T("Ce code n'est pas valable : il a déjà servi, il a expiré, ou il y a une faute de frappe."))
        return i

    def creer(self, nom, mdp, auto):
        """Crée le compte Jellyfin puis Seerr. Rend le nom retenu, et ce qui a manqué ensuite ou None."""
        nom = re.sub(r"\s+", " ", str(nom or "")).strip()
        if not NOM.fullmatch(nom) or not slug(nom):
            raise Refus(T("Écris un prénom avec des lettres, des chiffres ou des espaces."))
        verifier_mdp(mdp)
        if slug(nom) in {slug(u["Name"]) for u in self.jellyfin.gens()}:
            raise Refus(T("Ce prénom est déjà pris, ajoute par exemple une initiale."))
        try:
            u = self.jellyfin("POST", "/Users/New", {"Name": nom, "Password": mdp}, delai=40)
        except (OSError, ValueError) as e:
            # réponse perdue : le compte existe peut-être quand même
            u = None if isinstance(e, urllib.error.HTTPError) else next((u for u in self.jellyfin.gens() if u["Name"] == nom), None)
            if not u:
                print(f"compte {nom} : {type(e).__name__} {e}", flush=True)
                raise Refus(T("Le compte n'a pas pu être créé, réessaie."))
        print(f"compte créé : {nom}", flush=True)
        try:
            self.relier(u["Id"], auto)
        except (OSError, ValueError, Refus) as e:
            print(f"compte {nom}, Seerr : {type(e).__name__} {e}", flush=True)
            return nom, T("Le compte Jellyfin est créé, mais pas encore relié aux demandes.")
        return nom, None

    def inscrire(self, code, nom, mdp):
        """Le code sert une seule fois, même si deux personnes l'envoient en même temps."""
        with self.verrou:
            i = self.invitation(code)
            self.db.ecrire("UPDATE invitation SET utilise=?, nom=? WHERE code=?", time.time(), str(nom)[:60], i["code"])
            try:
                return self.creer(nom, mdp, i["auto"])[0]
            except BaseException:
                self.db.ecrire("UPDATE invitation SET utilise=NULL, nom=NULL WHERE code=?", i["code"])
                raise

    # --- gestion
    def lister(self):
        try:
            s, muet = self.comptes_seerr(), False
        except (OSError, ValueError):
            s, muet = {}, True
        droits = lambda u: (s.get(norme(u["Id"])) or {}).get("permissions", 0)
        return {"membres": [{"id": u["Id"], "nom": u["Name"], "admin": u["Policy"]["IsAdministrator"], "desactive": u["Policy"].get("IsDisabled", False), "vu": u.get("LastActivityDate") or u.get("LastLoginDate"),
                             "auto": bool(droits(u) & (D_OFFICE | ADMIN)), "seerr": muet or norme(u["Id"]) in s} for u in sorted(self.jellyfin.gens(), key=lambda u: slug(u["Name"]))],
                "muet": muet, "comptes": self.comptes,
                "invitations": [{"code": i["code"], "fin": i["fin"], "auto": bool(i["auto"])} for i in self.db.tous("SELECT * FROM invitation WHERE utilise IS NULL AND fin>? ORDER BY cree DESC", time.time())]}

    def membre(self, i):
        u = next((u for u in self.jellyfin.gens() if u["Id"] == i), None)
        if not u or u["Policy"]["IsAdministrator"]:
            raise Refus(T("Ce membre est introuvable."))
        return u

    def effacer(self, u):
        """Jellyfin en dernier : si Seerr refuse, le membre reste visible et on peut recommencer."""
        s = self.comptes_seerr().get(norme(u["Id"]))
        if s and s["permissions"] & ADMIN:
            raise Refus(T("Ce compte est administrateur dans Seerr : rien n'est supprimé."))
        if s:
            self.seerr("DELETE", f"/user/{s['id']}")
        self.jellyfin("DELETE", f"/Users/{u['Id']}")

    def supprimer(self, u):
        self.effacer(u)
        self.ids = (0, {})
        self.fermer("jf=?", u["Id"])
        for f in self.oublis:
            f(u["Id"])

    def autrement(self, quoi, u, d):
        """Une action ajoutée par une extension sur un membre. Rend vrai si elle est faite."""
        return False

    def agir(self, d):
        quoi = d.get("quoi")
        if quoi == "inviter":
            return {"code": self.inviter(d.get("auto") is not False)}
        if quoi == "annuler":
            self.db.ecrire("DELETE FROM invitation WHERE code=? AND utilise IS NULL", self.nettoyer(d.get("code")))
            return {}
        if quoi == "creer":
            with self.verrou:
                manque = self.creer(d.get("nom"), d.get("mdp"), d.get("auto") is not False)[1]
            return {"manque": manque}
        u = self.membre(d.get("id"))
        if quoi == "auto":
            self.relier(u["Id"], d.get("on") is True)
        elif quoi == "mdp":
            verifier_mdp(d.get("mdp"))
            self.poser_mdp(u["Id"], d["mdp"])
            self.fermer("jf=?", u["Id"])
        elif quoi == "supprimer":
            self.supprimer(u)
        elif not self.autrement(quoi, u, d):
            raise Refus(T("Action inconnue."))
        print(f"famille : {quoi} {u['Name']}", flush=True)
        return {}
