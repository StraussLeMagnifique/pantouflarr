# Extensions

[Français](EXTENSIONS.fr.md)

To add what only you need without changing Pantouflarr, and keep updating it like everyone else.

**An extension has every right the app has**: your keys, your files, your accounts. Only install code you have read. Its `page.js` and `page.css` are served to anyone, even signed out: put no key and nothing private in them.

## Install

One folder per extension, outside Pantouflarr's, and one section per extension in `settings.toml`. Only the ones named there are loaded:

```toml
[extensions]
folder = "~/my-extensions"

[extensions.weather]         # ~/my-extensions/weather/__init__.py
city = "Brest"              # anything you like: it arrives in hook.settings
```

Restart Pantouflarr after a change. An extension that fails does not stop the app from starting: "Needs attention" says so, and the reason is in the log.

## Write

```python
# weather/__init__.py
from pantouflarr.services import Refusal

def setup(hook):
    # data for the page, kept for ten minutes; administrators only without members=True
    hook.block("sky", lambda me: {"city": hook.settings["city"]}, 600, members=True)

    # POST api/ext/weather/change
    def change(me, data):
        if not data.get("city"):
            raise Refusal("Choose a city.")   # this sentence is shown to the person
        return {"ok": True}
    hook.action("change", change)

    # lines in "Needs attention"; kind "outage": administrators are notified, "info": they are not
    hook.fixes(lambda: [{"key": "wind", "kind": "info", "title": "Strong wind", "reason": "Tonight",
                         "choices": [("seen", "Got it", None, "One moment", lambda: "Noted")]}])

    # complete the "Needs attention" lines found by the app (add a choice, for example)
    hook.adjust(lambda rows: None)

    # add to what the page knows about the person (D.me); "shortcuts" shows up on their home screen
    hook.me(lambda me: {"shortcuts": [{"name": "Weather", "url": "/weather/"}]})

    # GET redirect/weather/map: returns the address to send the person to
    hook.redirect("map", lambda me, parameters: "https://example.org/", members=True)

    # one more rating on a title's page; any other key reaches the page as is
    hook.ratings(lambda kind, tmdb: {"more": [("My site", 4.1, "/ 5")]})

    # titles someone wants to watch: Storage does not suggest them just because nobody has started them
    hook.protect(lambda: {("movie", 603), ("tv", 1399)})

    # replace a whole part of the app, "books", "storage", "family" or "tracking", with a class that inherits from its own
    # hook.replace("storage", MyPlace(...))

    # hook.start(f) runs f once in the background; hook.app gives access to the rest of the app
```

`page.js` and `page.css`, in the same folder, are loaded by the page if they exist. They can be read without signing in: put no secret in them.

```js
(() => {
  const view = () => D["weather/sky"] ? `<section>${h2("Weather")}<p>${e(D["weather/sky"].city)}</p></section>` : "";
  extend({where: "home", view});          // or "transfers", "apps", "family", "profile"
  api("state?blocks=weather/sky").then(d => { Object.assign(D, d); draw(); }).catch(() => {});
})();
```

A tab of its own, and what it can know about a request:

```js
extend({tab: "weather", name: "Weather", icon: '<path d="M4 12h16"/>', before: "search", view,
  blocks: ["weather/sky"],                    // reloaded while the tab is open
  shown: () => true,                        // shown to this person or not
  frozen: () => false,                      // true: the page is not redrawn, during an animation
  asked: (kind, tmdb) => {}});           // someone just requested this title
```

`diaries`, in `rate.js`, lists the diaries where a film can be rated: an extension can add one or change one.

For an extension in several languages, put your translations at the top of `page.js` with `addWords("fr", {"Weather": "Météo"})`, then write `T("Weather")`. In Python: `from pantouflarr import language`, then `language.add("fr", {"Choose a city.": "Choisis une ville."})` in `setup`, and `language.T("Choose a city.")`.

`e()` protects any text you display; styles inside the HTML (`style="…"`) are refused by the page, use `page.css`.

What an extension can use is described here. The rest of the code may change from one version to the next.
