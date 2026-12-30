# Extensions

[Français](EXTENSIONS.fr.md)

To add what only you need without changing Pantouflarr, and keep updating it like everyone else.

**An extension has every right the app has**: your keys, your files, your accounts. Only install code you have read. Its `page.js` and `page.css` are served to anyone, even signed out: put no key and nothing private in them.

## Install

One folder per extension, outside Pantouflarr's, and one section per extension in `reglages.toml`. Only the ones named there are loaded:

```toml
[extensions]
dossier = "~/my-extensions"

[extensions.meteo]          # ~/my-extensions/meteo/__init__.py
ville = "Brest"             # anything you like: it arrives in prise.reglages
```

Restart Pantouflarr after a change. An extension that fails does not stop the app from starting: "Needs attention" says so, and the reason is in the log.

## Write

The names are in French, like the rest of the code.

```python
# meteo/__init__.py
from pantouflarr.services import Refus

def monter(prise):
    # data for the page, kept for ten minutes; administrators only without membres=True
    prise.bloc("ciel", lambda moi: {"ville": prise.reglages["ville"]}, 600, membres=True)

    # POST api/ext/meteo/changer
    def changer(moi, donnees):
        if not donnees.get("ville"):
            raise Refus("Choose a city.")   # this sentence is shown to the person
        return {"ok": True}
    prise.action("changer", changer)

    # lines in "Needs attention"; genre "panne": administrators are notified, "info": they are not
    prise.regler(lambda: [{"cle": "vent", "genre": "info", "titre": "Strong wind", "raison": "Tonight",
                           "choix": [("vu", "Got it", None, "One moment", lambda: "Noted")]}])

    # complete the "Needs attention" lines found by the app (add a choice, for example)
    prise.retoucher(lambda lignes: None)

    # add to what the page knows about the person (D.moi); "raccourcis" shows up on their home screen
    prise.moi(lambda moi: {"raccourcis": [{"nom": "Weather", "url": "/weather/"}]})

    # GET renvoi/meteo/carte: returns the address to send the person to
    prise.renvoi("carte", lambda moi, parametres: "https://example.org/", membres=True)

    # one more rating on a title's page; any other key reaches the page as is
    prise.notes(lambda genre, tmdb: {"plus": [("My site", 4.1, "/ 5")]})

    # titles someone wants to watch: Storage does not suggest them just because nobody has started them
    prise.proteger(lambda: {("movie", 603), ("tv", 1399)})

    # replace a whole part of the app, "livres", "place", "famille" or "suivi", with a class that inherits from its own
    # prise.remplacer("place", MyPlace(...))

    # prise.demarrer(f) runs f once in the background; prise.app gives access to the rest of the app
```

`page.js` and `page.css`, in the same folder, are loaded by the page if they exist. They can be read without signing in: put no secret in them.

```js
(() => {
  const vue = () => D["meteo/ciel"] ? `<section>${h2("Weather")}<p>${e(D["meteo/ciel"].ville)}</p></section>` : "";
  etendre({ou: "accueil", vue});          // or "transferts", "applis", "famille", "profil"
  api("etat?blocs=meteo/ciel").then(d => { Object.assign(D, d); dessiner(); }).catch(() => {});
})();
```

A tab of its own, and what it can know about a request:

```js
etendre({onglet: "meteo", nom: "Weather", icone: '<path d="M4 12h16"/>', avant: "chercher", vue,
  blocs: ["meteo/ciel"],                    // reloaded while the tab is open
  si: () => true,                           // shown to this person or not
  fige: () => false,                        // true: the page is not redrawn, during an animation
  demande: (genre, tmdb) => {}});           // someone just requested this title
```

`carnets`, in `noter.js`, lists the diaries where a film can be rated: an extension can add one or change one.

For an extension in several languages, put your translations at the top of `page.js` with `ajouterMots("en", {"Météo": "Weather"})`, then write `T("Météo")`. In Python: `from pantouflarr import langue`, then `langue.ajouter("en", {"Choisis une ville.": "Choose a city."})` in `monter`, and `langue.T("Choisis une ville.")`.

`e()` protects any text you display; styles inside the HTML (`style="…"`) are refused by the page, use `page.css`.

What an extension can use is described here. The rest of the code may change from one version to the next.
