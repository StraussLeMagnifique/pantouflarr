"""python3 -m pantouflarr [--settings FILE] [--check]"""
import argparse
import os
import signal
import sys

from . import language
from .language import T
from . import settings


def main():
    if os.environ.get("LANG", "").startswith("fr"):
        language.choose("fr")  # until the one in the settings is read
    a = argparse.ArgumentParser(prog="pantouflarr", description=T("The family app, on top of Jellyfin and Seerr."))
    a.add_argument("--settings", default=os.environ.get("PANTOUFLARR_SETTINGS", "settings.toml"), help=T("settings file (settings.toml by default)"))
    a.add_argument("--check", action="store_true", help=T("tries the settings, then stops"))
    o = a.parse_args()
    os.umask(0o077)  # the database and keys are readable only by this account
    try:
        r = settings.read(o.settings)
    except settings.SettingsError as e:
        sys.exit(T("Settings: {0}", e))
    if os.path.isfile(o.settings) and os.stat(o.settings).st_mode & 0o077:
        print(T("Warning: other accounts on this machine can read your keys. Run: chmod 600 {0}", o.settings), flush=True)
    from .server import Application, serve, check
    if o.check:
        sys.exit(0 if check(r) else 1)
    try:
        os.makedirs(r["data"], mode=0o700, exist_ok=True)
        writable = os.access(r["data"], os.W_OK | os.X_OK)
    except OSError:
        writable = False
    if not writable:
        sys.exit(T("Settings: {0}", T("account {0} cannot write in {1}", os.getuid(), r["data"])))
    signal.signal(signal.SIGTERM, lambda *a: os._exit(0))  # in a container, nothing stops without this
    serve(Application(r))


if __name__ == "__main__":
    main()
