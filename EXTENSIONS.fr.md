# Extensions

[English](EXTENSIONS.md)

Pour ajouter ce qui ne sert qu'à toi sans modifier Pantouflarr, et continuer à le mettre à jour comme tout le monde.

**Une extension a tous les droits de l'app** : tes clés, tes fichiers, tes comptes. N'installe que du code que tu as lu. Ses fichiers `page.js` et `page.css` sont servis à tout le monde, même sans compte : n'y mets ni clé ni rien de privé.

## Installer

Un dossier par extension, hors de celui de Pantouflarr, et une partie par extension dans `settings.toml`. Seules celles qui y sont nommées sont chargées :

```toml
[extensions]
folder = "~/mes-extensions"

[extensions.weather]         # ~/mes-extensions/weather/__init__.py
city = "Brest"              # ce que tu veux : arrive dans hook.settings
```

Il faut relancer Pantouflarr après un changement. Une extension qui échoue n'empêche pas l'app de démarrer : « À régler » le dit, et la raison est dans le journal.

## Écrire

```python
# weather/__init__.py
from pantouflarr.services import Refusal

def setup(hook):
    # des données pour la page, gardées dix minutes ; réservées aux administrateurs sans members=True
    hook.block("sky", lambda me: {"city": hook.settings["city"]}, 600, members=True)

    # POST api/ext/weather/change
    def change(me, data):
        if not data.get("city"):
            raise Refusal("Choisis une ville.")   # cette phrase est montrée à la personne
        return {"ok": True}
    hook.action("change", change)

    # des lignes dans « À régler » ; kind « outage » : les administrateurs sont prévenus, « info » : non
    hook.fixes(lambda: [{"key": "wind", "kind": "info", "title": "Vent fort", "reason": "Ce soir",
                         "choices": [("seen", "C'est noté", None, "Un instant", lambda: "Noté")]}])

    # compléter les lignes de « À régler » trouvées par l'app (ajouter un choix, par exemple)
    hook.adjust(lambda rows: None)

    # ajouter à ce que la page sait de la personne (D.me) ; « shortcuts » s'affiche dans son accueil
    hook.me(lambda me: {"shortcuts": [{"name": "Météo", "url": "/meteo/"}]})

    # GET redirect/weather/map : rend l'adresse où envoyer la personne
    hook.redirect("map", lambda me, parameters: "https://example.org/", members=True)

    # remplacer toute une partie de l'app, « books », « storage », « family » ou « tracking », par une classe qui hérite de la sienne
    # hook.replace("storage", MaPlace(...))

    # une note de plus sur la fiche d'un titre ; les autres clés arrivent telles quelles dans la page
    hook.ratings(lambda kind, tmdb: {"more": [("Mon site", 4.1, "/ 5")]})

    # des titres que quelqu'un veut voir : Place ne les propose pas parce que personne ne les a lancés
    hook.protect(lambda: {("movie", 603), ("tv", 1399)})

    # hook.start(f) lance f une fois en arrière-plan ; hook.app donne accès au reste de l'app
```

`page.js` et `page.css`, dans le même dossier, sont chargés par la page s'ils existent. Ils sont lisibles sans connexion : n'y mets aucun secret.

```js
(() => {
  const view = () => D["weather/sky"] ? `<section>${h2("Météo")}<p>${e(D["weather/sky"].city)}</p></section>` : "";
  extend({where: "home", view});          // ou "transfers", "apps", "family", "profile"
  api("state?blocks=weather/sky").then(d => { Object.assign(D, d); draw(); }).catch(() => {});
})();
```

Un onglet à elle, et ce qu'elle peut savoir d'une demande :

```js
extend({tab: "weather", name: "Météo", icon: '<path d="M4 12h16"/>', before: "search", view,
  blocks: ["weather/sky"],                    // rechargés tant que l'onglet est ouvert
  shown: () => true,                        // montré ou non à cette personne
  frozen: () => false,                      // vrai : la page ne se redessine pas, pendant une animation
  asked: (kind, tmdb) => {}});           // quelqu'un vient de demander ce titre
```

`diaries`, dans `rate.js`, liste les journaux où l'on note un film : une extension peut en ajouter un ou en changer un.

Pour une extension en plusieurs langues, donne tes traductions en haut de `page.js` avec `addWords("fr", {"Weather": "Météo"})`, puis écris `T("Weather")`. En Python : `from pantouflarr import language`, puis `language.add("fr", {"Choose a city.": "Choisis une ville."})` dans `setup`, et `language.T("Choose a city.")`.

`e()` protège tout texte affiché ; les styles dans le HTML (`style="…"`) sont refusés par la page, passe par `page.css`.

Ce qu'une extension peut utiliser est décrit ici. Le reste du code peut changer d'une version à l'autre.
