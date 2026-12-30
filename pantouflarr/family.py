"""The family: sign-in with the Jellyfin account, invitations, Jellyfin and Seerr accounts.

Everyone keeps the token Jellyfin gave them: account deleted, disabled or password changed, Jellyfin cancels it and the session closes.
A Jellyfin administrator is an administrator here.
"""
import re
import secrets
import threading
import time
import unicodedata
import urllib.error

from .language import T
from .services import Refusal

CHECK = 300  # seconds between two checks of a token with Jellyfin
VALID = 7 * 86400
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # without I, O, 0 or 1
NAME = re.compile(r"[^\W_][\w .'-]{0,31}")
ADMIN, ASK, AUTOMATIC = 2, 32, 128  # Seerr permissions


def slug(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def normal(i):
    """Jellyfin and Seerr do not always write identifiers with the same dashes."""
    return (i or "").replace("-", "").lower()


def check_password(password):
    if not isinstance(password, str) or not 8 <= len(password) <= 100 or "\n" in password:
        raise Refusal(T("The password must be between 8 and 100 characters."))


class Family:
    accounts = ["Jellyfin", "Seerr"]

    def __init__(self, db, jellyfin, seerr):
        self.db, self.jellyfin, self.seerr = db, jellyfin, seerr
        self.checked, self.ids = {}, (0, {})  # token -> last check; Jellyfin account -> Seerr number
        self.lock = threading.Lock()
        self.forgotten = []  # to call when an account is deleted

    # --- sign-in
    def identifier(self, name, password):
        """{name, jf, key, admin}, or None. "zoe" finds "Zoé" if only one person matches."""
        people = self.jellyfin.people()
        l = [u for u in people if u["Name"].lower() == name.lower()] or [u for u in people if slug(name) and slug(u["Name"]) == slug(name)]
        if len(l) != 1 or not password:
            return None
        try:
            r = self.jellyfin.sign_in(l[0]["Name"], password)
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                return None
            raise
        return {"name": r["User"]["Name"], "jf": r["User"]["Id"], "key": r["AccessToken"], "admin": bool(r["User"]["Policy"]["IsAdministrator"])}

    def valid(self, s):
        """True if the session still holds. Updates s["admin"] if Jellyfin changed their rights."""
        if time.time() - self.checked.get(s["token"], 0) < CHECK:
            return True
        try:
            u = self.jellyfin("GET", "/Users/Me", token=s["key"])
        except urllib.error.HTTPError as e:
            return e.code not in (401, 403, 404)
        except OSError:
            return True  # Jellyfin is stopped: the session goes on, checked on the next pass
        if normal(u["Id"]) != normal(s["jf"]) or u["Policy"]["IsDisabled"]:
            return False
        s["admin"] = int(bool(u["Policy"]["IsAdministrator"]))
        self.db.write("UPDATE session SET admin=? WHERE token=?", s["admin"], s["token"])
        self.checked[s["token"]] = time.time()
        return True

    def close(self, q, *a):
        """Closes the chosen sessions, and the notifications that go with them."""
        for s in self.db.all(f"SELECT token FROM session WHERE {q}", *a):
            self.db.write("DELETE FROM subscriber WHERE token=?", s["token"])
            self.db.write("DELETE FROM session WHERE token=?", s["token"])
            self.checked.pop(s["token"], None)

    def sign_out(self, key):
        try:
            self.jellyfin("POST", "/Sessions/Logout", token=key)
        except OSError:
            pass

    def change_password(self, me, current, new):
        """Returns the new token of this device: Jellyfin closes every open connection."""
        check_password(new)
        x = self.identifier(me["name"], current)
        if not x or x["jf"] != me["jf"]:
            raise Refusal(T("The current password is wrong."))
        if current == new:
            raise Refusal(T("That is already your password."))
        self.set_password(me["jf"], new, True)
        n = self.identifier(me["name"], new)
        if not n:
            raise Refusal(T("Your password has been changed, sign in again."))
        return n["key"]

    def set_password(self, jf, password, himself=False):
        self.jellyfin("POST", f"/Users/Password?userId={jf}", {"NewPw": password})

    # --- Seerr
    def seerr_accounts(self):
        return {normal(u["jellyfinUserId"]): u for u in self.seerr("GET", "/user?take=1000&sort=created")["results"] if u.get("jellyfinUserId")}

    def number(self, jf):
        """The number of a person in Seerr, to request in their name and with their rights. None if they are not there."""
        if time.time() - self.ids[0] > 600 or normal(jf) not in self.ids[1] and time.time() - self.ids[0] > 15:
            self.ids = (time.time(), {k: u["id"] for k, u in self.seerr_accounts().items()})
        return self.ids[1].get(normal(jf))

    def automatic(self, jf):
        """Are their requests accepted without waiting? The same right as in Seerr."""
        try:
            return bool((self.seerr_accounts().get(normal(jf)) or {}).get("permissions", 0) & (AUTOMATIC | ADMIN))
        except (OSError, ValueError):
            return False

    def open(self, jf):
        """Does this person see every library, with no age limit? Otherwise they do not see upcoming releases, which nothing filters."""
        p = next((u["Policy"] for u in self.jellyfin.people() if u["Id"] == jf), {})
        return bool(p.get("EnableAllFolders")) and p.get("MaxParentalRating") is None and not p.get("BlockedTags")

    def link(self, jf, auto):
        """Imports the Jellyfin account into Seerr if it is not there, then sets its rights."""
        u = self.seerr_accounts().get(normal(jf))
        if not u:
            self.seerr("POST", "/user/import-from-jellyfin", {"jellyfinUserIds": [normal(jf)]}, timeout=40)
            u = self.seerr_accounts().get(normal(jf))
            if not u:
                raise Refusal(T("Seerr did not import the account. Check its connection to Jellyfin."))
        self.ids = (0, {})
        if not u["permissions"] & ADMIN:
            rights = u["permissions"] & ~AUTOMATIC | ASK | (AUTOMATIC if auto else 0)
            if rights != u["permissions"]:
                self.seerr("POST", f"/user/{u['id']}/settings/permissions", {"permissions": rights})

    # --- invitations
    def invite(self, auto):
        code = "".join(secrets.choice(LETTERS) for _ in range(12))
        self.db.write("DELETE FROM invitation WHERE ends<?", time.time() - 30 * 86400)
        self.db.write("INSERT INTO invitation VALUES(?,?,?,?,NULL,NULL)", code, time.time(), time.time() + VALID, int(bool(auto)))
        return code

    @staticmethod
    def clean(code):
        return re.sub(r"[^A-Z0-9]", "", str(code).upper())[:20]

    def invitation(self, code):
        i = self.db.one("SELECT * FROM invitation WHERE code=?", self.clean(code))
        if not i or i["used_at"] or i["ends"] < time.time():
            raise Refusal(T("This code is not valid: it has already been used, it has expired, or there is a typo."))
        return i

    def create(self, name, password, auto):
        """Creates the Jellyfin account, then the Seerr one. Returns the name kept, and what went missing afterwards or None."""
        name = re.sub(r"\s+", " ", str(name or "")).strip()
        if not NAME.fullmatch(name) or not slug(name):
            raise Refusal(T("Enter a first name made of letters, digits or spaces."))
        check_password(password)
        if slug(name) in {slug(u["Name"]) for u in self.jellyfin.people()}:
            raise Refusal(T("This name is already taken, try adding an initial."))
        try:
            u = self.jellyfin("POST", "/Users/New", {"Name": name, "Password": password}, timeout=40)
        except (OSError, ValueError) as e:
            # lost answer: the account may exist anyway
            u = None if isinstance(e, urllib.error.HTTPError) else next((u for u in self.jellyfin.people() if u["Name"] == name), None)
            if not u:
                print(f"account {name}: {type(e).__name__} {e}", flush=True)
                raise Refusal(T("The account could not be created, try again."))
        print(f"account created: {name}", flush=True)
        try:
            self.link(u["Id"], auto)
        except (OSError, ValueError, Refusal) as e:
            print(f"account {name}, Seerr: {type(e).__name__} {e}", flush=True)
            return name, T("The Jellyfin account is created, but not linked to requests yet.")
        return name, None

    def sign_up(self, code, name, password):
        """The code works only once, even if two people send it at the same time."""
        with self.lock:
            i = self.invitation(code)
            self.db.write("UPDATE invitation SET used_at=?, name=? WHERE code=?", time.time(), str(name)[:60], i["code"])
            try:
                return self.create(name, password, i["auto"])[0]
            except BaseException:
                self.db.write("UPDATE invitation SET used_at=NULL, name=NULL WHERE code=?", i["code"])
                raise

    # --- management
    def overview(self):
        try:
            s, mute = self.seerr_accounts(), False
        except (OSError, ValueError):
            s, mute = {}, True
        rights = lambda u: (s.get(normal(u["Id"])) or {}).get("permissions", 0)
        return {"members": [{"id": u["Id"], "name": u["Name"], "admin": u["Policy"]["IsAdministrator"], "disabled": u["Policy"].get("IsDisabled", False), "seen": u.get("LastActivityDate") or u.get("LastLoginDate"),
                             "auto": bool(rights(u) & (AUTOMATIC | ADMIN)), "seerr": mute or normal(u["Id"]) in s} for u in sorted(self.jellyfin.people(), key=lambda u: slug(u["Name"]))],
                "mute": mute, "accounts": self.accounts,
                "invitations": [{"code": i["code"], "ends": i["ends"], "auto": bool(i["auto"])} for i in self.db.all("SELECT * FROM invitation WHERE used_at IS NULL AND ends>? ORDER BY created DESC", time.time())]}

    def member(self, i):
        u = next((u for u in self.jellyfin.people() if u["Id"] == i), None)
        if not u or u["Policy"]["IsAdministrator"]:
            raise Refusal(T("This member cannot be found."))
        return u

    def clear(self, u):
        """Jellyfin last: if Seerr refuses, the member stays visible and one can start again."""
        s = self.seerr_accounts().get(normal(u["Id"]))
        if s and s["permissions"] & ADMIN:
            raise Refusal(T("This account is an administrator in Seerr: nothing was deleted."))
        if s:
            self.seerr("DELETE", f"/user/{s['id']}")
        self.jellyfin("DELETE", f"/Users/{u['Id']}")

    def delete(self, u):
        self.clear(u)
        self.ids = (0, {})
        self.close("jf=?", u["Id"])
        for f in self.forgotten:
            f(u["Id"])

    def otherwise(self, what, u, d):
        """An action added by an extension on a member. Returns true if it is done."""
        return False

    def act(self, d):
        what = d.get("what")
        if what == "invite":
            return {"code": self.invite(d.get("auto") is not False)}
        if what == "cancel":
            self.db.write("DELETE FROM invitation WHERE code=? AND used_at IS NULL", self.clean(d.get("code")))
            return {}
        if what == "create":
            with self.lock:
                missing = self.create(d.get("name"), d.get("password"), d.get("auto") is not False)[1]
            return {"missing": missing}
        u = self.member(d.get("id"))
        if what == "auto":
            self.link(u["Id"], d.get("on") is True)
        elif what == "password":
            check_password(d.get("password"))
            self.set_password(u["Id"], d["password"])
            self.close("jf=?", u["Id"])
        elif what == "delete":
            self.delete(u)
        elif not self.otherwise(what, u, d):
            raise Refusal(T("Unknown action."))
        print(f"family: {what} {u['Name']}", flush=True)
        return {}
