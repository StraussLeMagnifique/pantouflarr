"""Les réglages d'une installation : un fichier TOML, que des variables d'environnement peuvent compléter ou remplacer."""
import os
import re
import shlex
import tomllib
import urllib.parse
from zoneinfo import ZoneInfo

from . import langue
from .langue import T

# (partie, nom) : valeur par défaut, None si elle est obligatoire
CHAMPS = {("serveur", "langue"): "fr", ("serveur", "adresse"): None, ("serveur", "ecoute"): "127.0.0.1:8787", ("serveur", "donnees"): "donnees",
          ("jellyfin", "url"): None, ("jellyfin", "cle"): None, ("jellyfin", "public"): "",
          ("seerr", "url"): None, ("seerr", "cle"): None,
          ("affichage", "infuse"): False, ("affichage", "notes"): True, ("affichage", "fuseau"): "Europe/Paris",
          # à partir d'ici, chaque service est facultatif : sans lui, ses écrans n'existent pas
          ("sonarr", "url"): "", ("sonarr", "cle"): "", ("radarr", "url"): "", ("radarr", "cle"): "", ("prowlarr", "url"): "", ("prowlarr", "cle"): "",
          ("qbittorrent", "url"): "", ("qbittorrent", "nom"): "", ("qbittorrent", "mdp"): "", ("qbittorrent", "jours"): 10,
          ("place", "mesure"): "",
          ("livres", "calibre"): "", ("shelfmark", "url"): "", ("shelfmark", "cle"): "",
          ("courriel", "serveur"): "", ("courriel", "port"): 587, ("courriel", "nom"): "", ("courriel", "mdp"): "", ("courriel", "de"): ""}
RELANCABLES = {"jellyfin": "Jellyfin", "seerr": "Seerr", "sonarr": "Sonarr", "radarr": "Radarr", "prowlarr": "Prowlarr", "qbittorrent": "qBittorrent", "shelfmark": "Shelfmark"}
CHAMPS |= {(s, k): "" for s in RELANCABLES for k in ("relance", "public")}
GROUPES = {"jellyfin": "Regarder et lire", "seerr": "Regarder et lire", "sonarr": "Films et séries", "radarr": "Films et séries", "prowlarr": "Téléchargement", "qbittorrent": "Téléchargement", "shelfmark": "Téléchargement"}
AVEC_CLE = ("sonarr", "radarr", "prowlarr", "shelfmark")


class Erreur(Exception):
    """Réglage absent ou mal écrit."""


def variable(partie, nom):
    return f"PANTOUFLARR_{partie}_{nom}".upper()


def adresse(nom, v, prise=False):
    """Une adresse http(s) sans barre finale ; prise : ou un socket, unix:/chemin/app.sock:/prefixe."""
    if prise and re.fullmatch(r"unix:/[^:\s]+(:/[\w./-]*)?", v):
        return (v if v.count(":") > 1 else v + ":").rstrip("/")
    try:
        u = urllib.parse.urlsplit(v)
        bon = u.scheme in ("http", "https") and u.hostname and not (u.query or u.fragment or u.username) and (u.port or True)
    except ValueError:
        bon = False
    if not bon or re.search(r"[\s;\"'<>]", v):
        raise Erreur(T("« {0} » doit être une adresse complète, comme https://films.example.org/", nom))
    return v.rstrip("/")


def publique(nom, v):
    """L'adresse qu'on ouvre dans le navigateur ; vide : pas de bouton."""
    return adresse(nom, v) + "/" * v.endswith("/") if v else ""


def commande(nom, v):
    """Une commande de relance, découpée en mots : elle ne passe pas par un shell."""
    try:
        return shlex.split(v)
    except ValueError:
        raise Erreur(T("« {0} » n'est pas une commande lisible", nom))


def les_applis(l):
    """[[appli]] : d'autres applis à surveiller, en plus des services branchés."""
    out, vus = [], {n.lower() for n in RELANCABLES.values()}
    for x in l if isinstance(l, list) else [None]:
        if not isinstance(x, dict) or set(x) - {"nom", "url", "relance", "public", "groupe", "membres"} or not all(isinstance(v, bool if k == "membres" else str) for k, v in x.items()) or not {"nom", "url"} <= set(x):
            raise Erreur(T("chaque [[appli]] a un nom, une url, et si tu veux une relance, une adresse public, un groupe, et membres = true pour la montrer à tous"))
        if not re.fullmatch(r"\w[\w .+'-]{0,39}", x["nom"]) or x["nom"].lower() in vus:
            raise Erreur(T("[[appli]] : le nom « {0} » est déjà pris ou contient un caractère inattendu", x['nom']))
        vus.add(x["nom"].lower())
        out.append({"nom": x["nom"], "url": adresse(f"appli {x['nom']}", x["url"], True), "relance": commande(f"appli {x['nom']}", x.get("relance", "")),
                    "public": publique(f"appli {x['nom']}, public", x.get("public", "")), "groupe": x.get("groupe", "").strip()[:40] or T("Serveur"), "membres": x.get("membres", False)})
    return out


def les_extensions(d, base):
    """[extensions] dossier, puis une partie [extensions.nom] pour chacune : elle dit de la charger et porte ses réglages."""
    if not d:
        return "", {}
    dossier, voulues = d.get("dossier"), {k: v for k, v in d.items() if k != "dossier"}
    if not isinstance(dossier, str) or not dossier or not all(isinstance(v, dict) and re.fullmatch(r"[a-z][a-z0-9_]{0,30}", k) for k, v in voulues.items()):
        raise Erreur(T("[extensions] a besoin de « dossier », puis d'une partie [extensions.nom] par extension, en minuscules"))
    return os.path.join(base, os.path.expanduser(dossier)), voulues


def annoncee(chemin):
    """La langue écrite dans le fichier, même s'il est mal écrit ailleurs ; sans elle, celle du code."""
    try:
        with open(chemin, encoding="utf-8", errors="replace") as f:
            m = re.search(r"""^\s*langue\s*=\s*["'](\w+)["']""", f.read(), re.M)
    except OSError:
        return None
    return m[1] if m else "fr"


def lire(chemin, env=os.environ):
    d = {}
    if (c := env.get(variable("serveur", "langue")) or annoncee(chemin)) in langue.CODES:
        langue.choisir(c)  # d'abord : les erreurs qui suivent sont dites dans cette langue
    if os.path.exists(chemin):
        try:
            with open(chemin, "rb") as f:
                d = tomllib.load(f)
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
            raise Erreur(T("{0} est mal écrit : {1}", chemin, e))
    applis, plus = d.pop("appli", []), d.pop("extensions", {})
    # une faute de frappe ne doit pas passer inaperçue
    inconnus = [p if not isinstance(v, dict) else f"{p}.{n}" for p, v in d.items() for n in (v if isinstance(v, dict) else [None]) if (p, n) not in CHAMPS]
    if inconnus:
        raise Erreur(T("réglage inconnu : {0}", ', '.join(inconnus)))
    r, manque = {}, []
    for (p, n), defaut in CHAMPS.items():
        v = env.get(variable(p, n), d.get(p, {}).get(n, defaut))
        if isinstance(defaut, bool):
            if isinstance(v, str) and v.lower() in ("true", "false", "1", "0", "oui", "non"):
                v = v.lower() in ("true", "1", "oui")
            if not isinstance(v, bool):
                raise Erreur(T("« {0}.{1} » doit être true ou false", p, n))
        elif isinstance(defaut, int):
            v = int(v) if isinstance(v, str) and v.isdigit() else v
            if type(v) is not int or not 0 <= v < 65536:
                raise Erreur(T("« {0}.{1} » doit être un nombre", p, n))
        elif defaut is None and not v:
            manque.append(f"{p}.{n}")
        elif not isinstance(v, str) or re.search(r"[\r\n]", v):
            raise Erreur(T("« {0}.{1} » doit être un texte entre guillemets, sur une ligne", p, n))
        r[f"{p}_{n}"] = v
    if r["serveur_langue"] not in langue.CODES:
        raise Erreur(T("« serveur.langue » doit être {0}", ", ".join(langue.CODES)))
    langue.choisir(r["serveur_langue"])
    if manque:
        raise Erreur(T("il manque {0} dans {1} (voir reglages.exemple.toml)", ', '.join(manque), chemin))
    for k in ("serveur_adresse", "jellyfin_url", "seerr_url") + tuple(k for k in ("jellyfin_public", "qbittorrent_url", *(f"{s}_url" for s in AVEC_CLE)) if r[k]):
        r[k] = adresse(k.replace("_", ".", 1), r[k], k.removesuffix("_url") in AVEC_CLE)
    for s in AVEC_CLE:
        if bool(r[f"{s}_url"]) != bool(r[f"{s}_cle"]):
            raise Erreur(T("« {0} » a besoin de son adresse et de sa clé, ou d'aucune des deux", s))
    for k in ("jellyfin_cle", "seerr_cle", *(f"{s}_cle" for s in AVEC_CLE if r[f"{s}_cle"])):
        if not re.fullmatch(r"[\w+/=.-]+", r[k]):
            raise Erreur(T("« {0} » contient un caractère inattendu", k.replace('_', '.', 1)))
    if not re.fullmatch(r"unix:/.+|(\[[0-9a-fA-F:]+\]|[\w.-]+):\d{1,5}", r["serveur_ecoute"]):
        raise Erreur(T("« serveur.ecoute » doit ressembler à 127.0.0.1:8787 ou unix:/chemin/app.sock"))
    try:
        r["fuseau"] = ZoneInfo(r["affichage_fuseau"])
    except (OSError, ValueError, KeyError):
        raise Erreur(T("« affichage.fuseau » inconnu : {0}, écris par exemple Europe/Paris", r["affichage_fuseau"]))
    if r["place_mesure"] not in ("", "quota") and not os.path.isabs(r["place_mesure"]):
        raise Erreur(T("« place.mesure » doit être vide, « quota », ou un dossier en entier comme /home/moi"))
    if r["livres_calibre"]:
        r["livres_calibre"] = os.path.expanduser(r["livres_calibre"]).rstrip("/")
        if not os.path.isfile(r["livres_calibre"] + "/metadata.db"):
            raise Erreur(T("« livres.calibre » doit être le dossier de la bibliothèque Calibre, celui qui contient metadata.db"))
    elif r["shelfmark_url"]:
        raise Erreur(T("« shelfmark » a besoin de « livres.calibre », là où les livres arrivent"))
    if r["courriel_serveur"] and not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+", r["courriel_de"]):
        raise Erreur(T("« courriel.de » doit être l'adresse mail qui envoie les livres"))
    u = urllib.parse.urlsplit(r["serveur_adresse"])
    r["https"], r["chemin"] = u.scheme == "https", u.path + "/"
    base = os.path.dirname(os.path.abspath(chemin))
    r["applis"] = les_applis(applis)
    for s in RELANCABLES:
        r[f"{s}_public"] = publique(f"{s}.public", r[f"{s}_public"])
    # ce qu'on peut ouvrir depuis l'app
    r["raccourcis"] = [{"nom": n, "url": r[f"{s}_public"], "groupe": GROUPES[s], "membres": s == "jellyfin"} for s, n in RELANCABLES.items() if r[f"{s}_url"] and r[f"{s}_public"]]
    r["raccourcis"] += [{"nom": x["nom"], "url": x["public"], "groupe": x["groupe"], "membres": x["membres"]} for x in r["applis"] if x["public"]]
    r["relances"] = {n: commande(f"{s}.relance", r[f"{s}_relance"]) for s, n in RELANCABLES.items() if r[f"{s}_relance"]} | {x["nom"]: x["relance"] for x in r["applis"] if x["relance"]}
    r["extensions_dossier"], r["extensions"] = les_extensions(plus if isinstance(plus, dict) else {"dossier": None}, base)
    r["donnees"] = os.path.join(base, os.path.expanduser(r["serveur_donnees"]))
    return r
