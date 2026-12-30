"""python3 -m pantouflarr [--reglages FICHIER] [--verifier]"""
import argparse
import os
import sys

from . import langue
from .langue import T
from . import reglages


def main():
    if not os.environ.get("LANG", "fr").startswith("fr"):
        langue.choisir("en")  # en attendant de lire celle des réglages
    a = argparse.ArgumentParser(prog="pantouflarr", description=T("L'app de la famille, par-dessus Jellyfin et Seerr."))
    a.add_argument("--reglages", default=os.environ.get("PANTOUFLARR_REGLAGES", "reglages.toml"), help=T("fichier de réglages (reglages.toml par défaut)"))
    a.add_argument("--verifier", action="store_true", help=T("essaie les réglages, puis s'arrête"))
    o = a.parse_args()
    os.umask(0o077)  # la base et les clés ne sont lisibles que par ce compte
    try:
        r = reglages.lire(o.reglages)
    except reglages.Erreur as e:
        sys.exit(T("Réglages : {0}", e))
    if os.path.isfile(o.reglages) and os.stat(o.reglages).st_mode & 0o077:
        print(T("Attention : d'autres comptes de cette machine peuvent lire tes clés. Lance : chmod 600 {0}", o.reglages), flush=True)
    from .serveur import Application, servir, verifier
    if o.verifier:
        sys.exit(0 if verifier(r) else 1)
    servir(Application(r))


if __name__ == "__main__":
    main()
