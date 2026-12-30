"""Les services : Jellyfin (ce qui est là, les comptes) et Seerr (les titres, les demandes), dont tout dépend.
Les autres sont facultatifs : Sonarr, Radarr, Prowlarr, qBittorrent, Shelfmark."""
import http.client
import http.cookiejar
import json
import re
import secrets
import socket
import urllib.error
import urllib.parse
import urllib.request

from .langue import T


class Refus(Exception):
    """Message destiné à la personne."""


class ParSocket(urllib.request.HTTPHandler):
    """Un service qui n'écoute que sur un socket Unix : « unix:/chemin/app.sock:/prefixe »."""

    def __init__(self, chemin):
        super().__init__()
        self.chemin = chemin

    def http_open(self, req):
        def connexion(hote, timeout=None, **k):
            c = http.client.HTTPConnection(hote, timeout=timeout)

            def connecter():
                c.sock = socket.socket(socket.AF_UNIX)
                c.sock.settimeout(timeout)
                c.sock.connect(self.chemin)
            c.connect = connecter
            return c
        return self.do_open(connexion, req)


def ouvrir(req, delai):
    if not req.full_url.startswith("unix:"):
        return urllib.request.urlopen(req, timeout=delai)
    prise, _, chemin = req.full_url[5:].partition(":")
    r = urllib.request.Request("http://localhost" + (chemin or "/"), req.data, dict(req.header_items()), method=req.get_method())
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), ParSocket(prise)).open(r, timeout=delai)


def appel(methode, url, entetes, donnees=None, delai=15):
    corps, h = None, dict(entetes)
    if donnees is not None:
        corps, h["Content-Type"] = json.dumps(donnees).encode(), "application/json"
    with ouvrir(urllib.request.Request(url, corps, h, method=methode), delai) as f:
        brut = f.read()
    return json.loads(brut) if brut.strip() else None


class Jellyfin:
    def __init__(self, url, cle):
        self.url, self.cle = url, cle

    def __call__(self, methode, chemin, donnees=None, jeton=None, delai=15):
        """Avec la clé du serveur, ou avec le jeton d'une personne."""
        return appel(methode, self.url + chemin, {"Authorization": f'MediaBrowser Token="{jeton or self.cle}"'}, donnees, delai)

    def entrer(self, nom, mdp):
        h = {"Authorization": f'MediaBrowser Client="Pantouflarr", Device="Pantouflarr", DeviceId="pantouflarr-{secrets.token_hex(8)}", Version="1"'}
        return appel("POST", self.url + "/Users/AuthenticateByName", h, {"Username": nom, "Pw": mdp})

    def gens(self):
        return self("GET", "/Users")

    def affiche(self, item):
        """(type, image) ; None si ce n'est pas une image."""
        r = urllib.request.Request(f"{self.url}/Items/{item}/Images/Primary?fillWidth=360&quality=85", headers={"Authorization": f'MediaBrowser Token="{self.cle}"'})
        with urllib.request.urlopen(r, timeout=15) as f:
            genre = f.headers.get_content_type()
            return (genre, f.read(5_000_000)) if re.fullmatch(r"image/(jpeg|png|webp)", genre) else None


class Seerr:
    def __init__(self, url, cle):
        self.url, self.cle = url + "/api/v1", cle

    def __call__(self, methode, chemin, donnees=None, comme=None, delai=15):
        """comme : numéro du membre au nom duquel agir, avec ses droits à lui."""
        return appel(methode, self.url + chemin, {"X-Api-Key": self.cle, **({"X-Api-User": str(comme)} if comme else {})}, donnees, delai)


class ACle:
    """Un service qui se contente d'une clé dans l'en-tête X-Api-Key : Sonarr, Radarr, Prowlarr, Shelfmark."""

    def __init__(self, nom, url, cle, racine):
        self.nom, self.url, self.cle = nom, url + racine, cle

    def __call__(self, methode, chemin, donnees=None, delai=15, **q):
        q = urllib.parse.urlencode({k: str(v).lower() if isinstance(v, bool) else v for k, v in q.items()})
        return appel(methode, self.url + chemin + ("?" + q if q else ""), {"X-Api-Key": self.cle}, donnees, delai)


class QBit:
    def __init__(self, url, nom, mdp):
        self.url, self.nom, self.mdp = url, nom, mdp
        self.ouvreur = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def appel(self, chemin, form=None, delai=20):
        corps = None if form is None else urllib.parse.urlencode(form).encode()
        with self.ouvreur.open(urllib.request.Request(f"{self.url}/api/v2/{chemin}", corps, {"Referer": self.url}), timeout=delai) as f:
            return f.read().decode("utf-8", "replace")

    def __call__(self, chemin, form=None, delai=20):
        """La session dure le temps que qBittorrent veut : on se reconnecte au premier refus."""
        try:
            return self.appel(chemin, form, delai)
        except urllib.error.HTTPError as e:
            if e.code not in (401, 403) or not self.nom:
                raise
        if self.appel("auth/login", {"username": self.nom, "password": self.mdp}).strip() == "Fails.":
            raise PermissionError(T("qBittorrent refuse ce nom ou ce mot de passe"))
        return self.appel(chemin, form, delai)

    def json(self, chemin, delai=20):
        return json.loads(self(chemin, delai=delai))

    def torrents(self):
        return self.json("torrents/info", 40)

    def supprimer(self, hashes):
        self("torrents/delete", {"hashes": "|".join(hashes), "deleteFiles": "true"}, 60)
