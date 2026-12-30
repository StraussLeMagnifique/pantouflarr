"""The settings of an installation: a TOML file, which environment variables can complete or replace."""
import os
import re
import shlex
import tomllib
import urllib.parse
from zoneinfo import ZoneInfo

from . import language
from .language import T

# (section, name): default value, None if it is mandatory
FIELDS = {("server", "language"): "en", ("server", "address"): None, ("server", "listen"): "127.0.0.1:8787", ("server", "data"): "data",
          ("jellyfin", "url"): None, ("jellyfin", "key"): None, ("jellyfin", "public"): "",
          ("seerr", "url"): None, ("seerr", "key"): None,
          ("display", "infuse"): False, ("display", "ratings"): True, ("display", "timezone"): "Europe/Paris",
          # from here on, every service is optional: without it, its screens do not exist
          ("sonarr", "url"): "", ("sonarr", "key"): "", ("radarr", "url"): "", ("radarr", "key"): "", ("prowlarr", "url"): "", ("prowlarr", "key"): "",
          ("qbittorrent", "url"): "", ("qbittorrent", "name"): "", ("qbittorrent", "password"): "", ("qbittorrent", "days"): 10,
          ("storage", "measure"): "",
          ("books", "calibre"): "", ("shelfmark", "url"): "", ("shelfmark", "key"): "",
          ("mail", "server"): "", ("mail", "port"): 587, ("mail", "name"): "", ("mail", "password"): "", ("mail", "from"): ""}
RESTARTABLE = {"jellyfin": "Jellyfin", "seerr": "Seerr", "sonarr": "Sonarr", "radarr": "Radarr", "prowlarr": "Prowlarr", "qbittorrent": "qBittorrent", "shelfmark": "Shelfmark"}
FIELDS |= {(s, k): "" for s in RESTARTABLE for k in ("restart", "public")}
GROUPS = {"jellyfin": "Watch and read", "seerr": "Watch and read", "sonarr": "Films and shows", "radarr": "Films and shows", "prowlarr": "Download", "qbittorrent": "Download", "shelfmark": "Download"}
WITH_KEY = ("sonarr", "radarr", "prowlarr", "shelfmark")


class SettingsError(Exception):
    """Setting missing or badly written."""


def variable(section, name):
    return f"PANTOUFLARR_{section}_{name}".upper()


def address(name, v, socket_ok=False):
    """An http(s) address without a trailing slash; socket_ok: or a socket, unix:/path/app.sock:/prefix."""
    if socket_ok and re.fullmatch(r"unix:/[^:\s]+(:/[\w./-]*)?", v):
        return (v if v.count(":") > 1 else v + ":").rstrip("/")
    try:
        u = urllib.parse.urlsplit(v)
        good = u.scheme in ("http", "https") and u.hostname and not (u.query or u.fragment or u.username) and (u.port or True)
    except ValueError:
        good = False
    if not good or re.search(r"[\s;\"'<>]", v):
        raise SettingsError(T("“{0}” must be a full address, such as https://films.example.org/", name))
    return v.rstrip("/")


def public(name, v):
    """The address opened in the browser; empty: no button."""
    return address(name, v) + "/" * v.endswith("/") if v else ""


def command(name, v):
    """A restart command, split into words: it does not go through a shell."""
    try:
        return shlex.split(v)
    except ValueError:
        raise SettingsError(T("“{0}” is not a readable command", name))


def read_apps(l):
    """[[app]]: other apps to watch, besides the connected services."""
    out, taken = [], {n.lower() for n in RESTARTABLE.values()}
    for x in l if isinstance(l, list) else [None]:
        if not isinstance(x, dict) or set(x) - {"name", "url", "restart", "public", "group", "members"} or not all(isinstance(v, bool if k == "members" else str) for k, v in x.items()) or not {"name", "url"} <= set(x):
            raise SettingsError(T("each [[app]] has a name, a url and, if you like, a restart command, a public address, a group, and members = true to show it to everyone"))
        if not re.fullmatch(r"\w[\w .+'-]{0,39}", x["name"]) or x["name"].lower() in taken:
            raise SettingsError(T("[[app]]: the name “{0}” is already taken or contains an unexpected character", x['name']))
        taken.add(x["name"].lower())
        out.append({"name": x["name"], "url": address(f"app {x['name']}", x["url"], True), "restart": command(f"app {x['name']}", x.get("restart", "")),
                    "public": public(f"app {x['name']}, public", x.get("public", "")), "group": x.get("group", "").strip()[:40] or T("Server"), "members": x.get("members", False)})
    return out


def read_extensions(d, base):
    """[extensions] folder, then one section [extensions.name] for each: it says to load it and carries its settings."""
    if not d:
        return "", {}
    folder, wanted = d.get("folder"), {k: v for k, v in d.items() if k != "folder"}
    if not isinstance(folder, str) or not folder or not all(isinstance(v, dict) and re.fullmatch(r"[a-z][a-z0-9_]{0,30}", k) for k, v in wanted.items()):
        raise SettingsError(T("[extensions] needs “folder”, then one [extensions.name] section per extension, in lower case"))
    return os.path.join(base, os.path.expanduser(folder)), wanted


def announced(path):
    """The language written in the file, even if the file is badly written elsewhere; without it, the language of the code."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            m = re.search(r"""^\s*language\s*=\s*["'](\w+)["']""", f.read(), re.M)
    except OSError:
        return None
    return m[1] if m else "en"


def read(path, env=os.environ):
    d = {}
    if (c := env.get(variable("server", "language")) or announced(path)) in language.CODES:
        language.choose(c)  # first: the errors that follow are told in this language
    if os.path.exists(path):
        try:
            with open(path, "rb") as f:
                d = tomllib.load(f)
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
            raise SettingsError(T("{0} is not written correctly: {1}", path, e))
        except OSError as e:  # a folder in place of the file, or a file of another account: common with Docker
            raise SettingsError(T("{0} cannot be read: {1}", path, e.strerror))
    apps, more = d.pop("app", []), d.pop("extensions", {})
    # a typo must not go unnoticed
    unknown = [p if not isinstance(v, dict) else f"{p}.{n}" for p, v in d.items() for n in (v if isinstance(v, dict) else [None]) if (p, n) not in FIELDS]
    if unknown:
        raise SettingsError(T("unknown setting: {0}", ', '.join(unknown)))
    r, missing = {}, []
    for (p, n), default in FIELDS.items():
        v = env.get(variable(p, n), d.get(p, {}).get(n, default))
        if isinstance(default, bool):
            if isinstance(v, str) and v.lower() in ("true", "false", "1", "0", "yes", "no"):
                v = v.lower() in ("true", "1", "yes")
            if not isinstance(v, bool):
                raise SettingsError(T("“{0}.{1}” must be true or false", p, n))
        elif isinstance(default, int):
            v = int(v) if isinstance(v, str) and v.isdigit() else v
            if type(v) is not int or not 0 <= v < 65536:
                raise SettingsError(T("“{0}.{1}” must be a number", p, n))
        elif default is None and not v:
            missing.append(f"{p}.{n}")
        elif not isinstance(v, str) or re.search(r"[\r\n]", v):
            raise SettingsError(T("“{0}.{1}” must be a text in quotes, on one line", p, n))
        r[f"{p}_{n}"] = v
    if r["server_language"] not in language.CODES:
        raise SettingsError(T("“server.language” must be one of {0}", ", ".join(language.CODES)))
    language.choose(r["server_language"])
    if missing:
        raise SettingsError(T("{0} missing from {1} (see settings.example.toml)", ', '.join(missing), path))
    for k in ("server_address", "jellyfin_url", "seerr_url") + tuple(k for k in ("jellyfin_public", "qbittorrent_url", *(f"{s}_url" for s in WITH_KEY)) if r[k]):
        r[k] = address(k.replace("_", ".", 1), r[k], k.removesuffix("_url") in WITH_KEY)
    for s in WITH_KEY:
        if bool(r[f"{s}_url"]) != bool(r[f"{s}_key"]):
            raise SettingsError(T("“{0}” needs both its address and its key, or neither", s))
    for k in ("jellyfin_key", "seerr_key", *(f"{s}_key" for s in WITH_KEY if r[f"{s}_key"])):
        if not re.fullmatch(r"[\w+/=.-]+", r[k]):
            raise SettingsError(T("“{0}” contains an unexpected character", k.replace('_', '.', 1)))
    if not re.fullmatch(r"unix:/.+|(\[[0-9a-fA-F:]+\]|[\w.-]+):\d{1,5}", r["server_listen"]):
        raise SettingsError(T("“server.listen” must look like 127.0.0.1:8787 or unix:/path/app.sock"))
    try:
        r["timezone"] = ZoneInfo(r["display_timezone"])
    except (OSError, ValueError, KeyError):
        raise SettingsError(T("unknown “display.timezone”: {0}, write for example Europe/Paris", r["display_timezone"]))
    if r["storage_measure"] not in ("", "quota") and not os.path.isabs(r["storage_measure"]):
        raise SettingsError(T("“storage.measure” must be empty, “quota”, or a full folder path such as /home/me"))
    if r["books_calibre"]:
        r["books_calibre"] = os.path.expanduser(r["books_calibre"]).rstrip("/")
        if not os.path.isfile(r["books_calibre"] + "/metadata.db"):
            raise SettingsError(T("“books.calibre” must be the Calibre library folder, the one that contains metadata.db"))
    elif r["shelfmark_url"]:
        raise SettingsError(T("“shelfmark” needs “books.calibre”, where the books arrive"))
    if r["mail_server"] and not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+", r["mail_from"]):
        raise SettingsError(T("“mail.from” must be the email address that sends the books"))
    u = urllib.parse.urlsplit(r["server_address"])
    r["https"], r["path"] = u.scheme == "https", u.path + "/"
    base = os.path.dirname(os.path.abspath(path))
    r["apps"] = read_apps(apps)
    for s in RESTARTABLE:
        r[f"{s}_public"] = public(f"{s}.public", r[f"{s}_public"])
    # what can be opened from the app
    r["shortcuts"] = [{"name": n, "url": r[f"{s}_public"], "group": T(GROUPS[s]), "members": s == "jellyfin"} for s, n in RESTARTABLE.items() if r[f"{s}_url"] and r[f"{s}_public"]]
    r["shortcuts"] += [{"name": x["name"], "url": x["public"], "group": x["group"], "members": x["members"]} for x in r["apps"] if x["public"]]
    r["restarts"] = {n: command(f"{s}.restart", r[f"{s}_restart"]) for s, n in RESTARTABLE.items() if r[f"{s}_restart"]} | {x["name"]: x["restart"] for x in r["apps"] if x["restart"]}
    r["extensions_folder"], r["extensions"] = read_extensions(more if isinstance(more, dict) else {"folder": None}, base)
    r["data"] = os.path.join(base, os.path.expanduser(r["server_data"]))
    return r
