"""The services: Jellyfin (what is there, the accounts) and Seerr (titles, requests), on which everything depends.
The others are optional: Sonarr, Radarr, Prowlarr, qBittorrent, Shelfmark."""
import http.client
import http.cookiejar
import json
import re
import secrets
import socket
import urllib.error
import urllib.parse
import urllib.request

from .language import T


class Refusal(Exception):
    """A message meant for the person."""


class SocketConnection(urllib.request.HTTPHandler):
    """A service that only listens on a Unix socket: "unix:/path/app.sock:/prefix"."""

    def __init__(self, path):
        super().__init__()
        self.path = path

    def http_open(self, req):
        def connection(host, timeout=None, **k):
            c = http.client.HTTPConnection(host, timeout=timeout)

            def connect():
                c.sock = socket.socket(socket.AF_UNIX)
                c.sock.settimeout(timeout)
                c.sock.connect(self.path)
            c.connect = connect
            return c
        return self.do_open(connection, req)


def open_url(req, timeout):
    if not req.full_url.startswith("unix:"):
        return urllib.request.urlopen(req, timeout=timeout)
    sock, _, path = req.full_url[5:].partition(":")
    r = urllib.request.Request("http://localhost" + (path or "/"), req.data, dict(req.header_items()), method=req.get_method())
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), SocketConnection(sock)).open(r, timeout=timeout)


def call(method, url, headers, data=None, timeout=15):
    body, h = None, dict(headers)
    if data is not None:
        body, h["Content-Type"] = json.dumps(data).encode(), "application/json"
    with open_url(urllib.request.Request(url, body, h, method=method), timeout) as f:
        raw = f.read()
    return json.loads(raw) if raw.strip() else None


class Jellyfin:
    def __init__(self, url, key):
        self.url, self.key = url, key

    def __call__(self, method, path, data=None, token=None, timeout=15):
        """With the server's key, or with a person's token."""
        return call(method, self.url + path, {"Authorization": f'MediaBrowser Token="{token or self.key}"'}, data, timeout)

    def sign_in(self, name, password):
        h = {"Authorization": f'MediaBrowser Client="Pantouflarr", Device="Pantouflarr", DeviceId="pantouflarr-{secrets.token_hex(8)}", Version="1"'}
        return call("POST", self.url + "/Users/AuthenticateByName", h, {"Username": name, "Pw": password})

    def people(self):
        return self("GET", "/Users")

    def poster(self, item):
        """(type, image); None if it is not an image."""
        r = urllib.request.Request(f"{self.url}/Items/{item}/Images/Primary?fillWidth=360&quality=85", headers={"Authorization": f'MediaBrowser Token="{self.key}"'})
        with urllib.request.urlopen(r, timeout=15) as f:
            kind = f.headers.get_content_type()
            return (kind, f.read(5_000_000)) if re.fullmatch(r"image/(jpeg|png|webp)", kind) else None


class Seerr:
    def __init__(self, url, key):
        self.url, self.key = url + "/api/v1", key

    def __call__(self, method, path, data=None, on_behalf=None, timeout=15):
        """on_behalf: number of the member in whose name to act, with their own rights."""
        return call(method, self.url + path, {"X-Api-Key": self.key, **({"X-Api-User": str(on_behalf)} if on_behalf else {})}, data, timeout)


class WithKey:
    """A service that only needs a key in the X-Api-Key header: Sonarr, Radarr, Prowlarr, Shelfmark."""

    def __init__(self, name, url, key, root):
        self.name, self.url, self.key = name, url + root, key

    def __call__(self, method, path, data=None, timeout=15, **q):
        q = urllib.parse.urlencode({k: str(v).lower() if isinstance(v, bool) else v for k, v in q.items()})
        return call(method, self.url + path + ("?" + q if q else ""), {"X-Api-Key": self.key}, data, timeout)


class QBit:
    def __init__(self, url, name, password):
        self.url, self.name, self.password = url, name, password
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, path, form=None, timeout=20):
        body = None if form is None else urllib.parse.urlencode(form).encode()
        with self.opener.open(urllib.request.Request(f"{self.url}/api/v2/{path}", body, {"Referer": self.url}), timeout=timeout) as f:
            return f.read().decode("utf-8", "replace")

    def __call__(self, path, form=None, timeout=20):
        """The session lasts as long as qBittorrent likes: sign in again at the first refusal."""
        try:
            return self.call(path, form, timeout)
        except urllib.error.HTTPError as e:
            if e.code not in (401, 403) or not self.name:
                raise
        if self.call("auth/login", {"username": self.name, "password": self.password}).strip() == "Fails.":
            raise PermissionError(T("qBittorrent refuses this name or password"))
        return self.call(path, form, timeout)

    def json(self, path, timeout=20):
        return json.loads(self(path, timeout=timeout))

    def torrents(self):
        return self.json("torrents/info", 40)

    def delete(self, hashes):
        self("torrents/delete", {"hashes": "|".join(hashes), "deleteFiles": "true"}, 60)
