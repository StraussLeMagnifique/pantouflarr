"""What an installation adds for itself, without touching this code. See EXTENSIONS.md.

An extension is a folder with an `__init__.py` that defines `setup(hook)`, and `page.js` and `page.css` if needed.
It has every right the app has: only the ones named in the settings are loaded.
"""
import importlib.util
import os
import re
import stat
import sys
import traceback

from .language import T
from .services import Refusal

FILES = ("page.css", "page.js")
KINDS = ("outage", "info")


class Hook:
    """What an extension receives."""

    def __init__(self, app, name, settings, folder):
        self.app, self.name, self.settings, self.folder = app, name, settings, folder
        self.blocks, self.actions, self.sources, self.starters = {}, {}, [], []
        self.adjustments, self.redirects = [], {}

    def block(self, name, f, duration=60, members=False):
        """Data for the page, under the name "extension/name". f(me); kept for `duration` seconds."""
        self.blocks[f"{self.name}/{name}"] = f, duration, members

    def action(self, name, f, members=False):
        """POST api/ext/extension/name. f(me, data) returns a dictionary; raise Refusal to say no to the person."""
        self.actions[name] = f, members

    def fixes(self, f):
        """f() returns lines for "Needs attention": {key, kind, title, reason, choices, busy}. Kind "outage": administrators are notified.
        choices: (name, button text, question or None, text during the action, function returning the final sentence)"""
        self.sources.append(f)

    def adjust(self, f):
        """f(rows) can complete the "Needs attention" lines found by the app, for example add a choice to them."""
        self.adjustments.append(f)

    def replace(self, what, replacement):
        """what: "books", "storage", "family" or "tracking". object: a class inheriting from the app's own, changing only what it needs to."""
        if what not in ("books", "storage", "family", "tracking"):
            raise Refusal(T("{0} cannot be replaced", what))
        setattr(self.app, what, replacement)

    def me(self, f):
        """f(me) returns a dictionary, added to what the page knows about the person (D.me)."""
        self.app.about_me.append(f)

    def redirect(self, name, f, members=False):
        """GET redirect/extension/name: f(me, parameters) returns the address to go to."""
        self.redirects[name] = f, members

    def ratings(self, f):
        """f(kind, tmdb) returns {"more": [(name, rating, "/ 5")]} for the page of a title; its other keys reach the page as they are."""
        self.app.extra_ratings.append(f)

    def protect(self, f):
        """f() returns {(kind, tmdb)}: titles someone wants to watch. Storage does not suggest them just because nobody has started them."""
        self.app.wanted.append(f)

    def start(self, f):
        """f() runs once, when the server starts."""
        self.starters.append(f)

    def rows(self):
        out = []
        for f in self.sources:
            for x in f():
                if x["kind"] not in KINDS:
                    raise ValueError(T("unknown kind: {0}", x['kind']))
                out.append({"choices": [], **x, "key": f"ext-{self.name}:{x['key']}"})
        return out

    def act(self, name, me, d):
        if name not in self.actions:
            return None
        f, members = self.actions[name]
        if not me["admin"] and not members:
            raise Refusal(T("Administrators only."))
        try:
            return f(me, d) or {}
        except (OSError, ValueError, LookupError) as e:
            print(f"extension {self.name}, {name}: {type(e).__name__} {e}", flush=True)
            raise Refusal(T("That didn't go through, try again in a moment."))

    def files(self):
        """[(name, version)] of what the page must load."""
        l = [(n, os.path.join(self.folder, n)) for n in FILES]
        return [(n, int(os.stat(c).st_mtime)) for n, c in l if os.path.isfile(c)]


def load(app, folder, wanted):
    """({name: Hook}, {name: reason}): a broken extension does not prevent the app from starting."""
    good, failed = {}, {}
    for name, settings in wanted.items():
        current = os.path.join(folder, name)
        entry = os.path.join(current, "__init__.py")
        try:
            if not os.path.isfile(entry):
                raise Refusal(T("{0} does not exist", entry))
            if any(os.stat(c).st_mode & stat.S_IWOTH for c in (folder, current, entry)):
                raise Refusal(T("its files can be changed by anyone"))
            module = f"pantouflarr_ext_{name}"
            s = importlib.util.spec_from_file_location(module, entry, submodule_search_locations=[current])
            m = sys.modules[module] = importlib.util.module_from_spec(s)
            s.loader.exec_module(m)
            p = Hook(app, name, settings, current)
            m.setup(p)
            good[name] = p
        except Exception as e:
            if not isinstance(e, Refusal):
                traceback.print_exc()
            print(f"extension {name}: not loaded, {e}", flush=True)
            failed[name] = str(e) if isinstance(e, Refusal) else T("Error while loading, the reason is in the log")
    return good, failed


def page(html, hooks):
    """The index, with the files of the extensions: styles after the app's own, scripts just before app.js."""
    link = lambda name, f, v: f"ext/{name}/{f}?v={v}"
    everything = [(name, f, v) for name, p in hooks.items() for f, v in p.files()]
    css = "".join(f'<link rel="stylesheet" href="{link(*x)}">\n' for x in everything if x[1].endswith(".css"))
    js = "".join(f'<script src="{link(*x)}"></script>\n' for x in everything if x[1].endswith(".js"))
    return re.sub(r'(?=<script src="app\.js)', js, re.sub(r'(?=<script src="themes\.js)', css, html, count=1), count=1)
