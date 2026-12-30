# Extensions

[English](EXTENSIONS.md)

Pour ajouter ce qui ne sert qu'à toi sans modifier Pantouflarr, et continuer à le mettre à jour comme tout le monde.

**Une extension a tous les droits de l'app** : tes clés, tes fichiers, tes comptes. N'installe que du code que tu as lu. Ses fichiers `page.js` et `page.css` sont servis à tout le monde, même sans compte : n'y mets ni clé ni rien de privé.

## Installer

Un dossier par extension, hors de celui de Pantouflarr, et une partie par extension dans `reglages.toml`. Seules celles qui y sont nommées sont chargées :

```toml
[extensions]
dossier = "~/mes-extensions"

[extensions.meteo]          # ~/mes-extensions/meteo/__init__.py
ville = "Brest"             # ce que tu veux : arrive dans prise.reglages
```

Il faut relancer Pantouflarr après un changement. Une extension qui échoue n'empêche pas l'app de démarrer : « À régler » le dit, et la raison est dans le journal.

## Écrire

```python
# meteo/__init__.py
from pantouflarr.services import Refus

def monter(prise):
    # des données pour la page, gardées dix minutes ; réservées aux administrateurs sans membres=True
    prise.bloc("ciel", lambda moi: {"ville": prise.reglages["ville"]}, 600, membres=True)

    # POST api/ext/meteo/changer
    def changer(moi, donnees):
        if not donnees.get("ville"):
            raise Refus("Choisis une ville.")   # cette phrase est montrée à la personne
        return {"ok": True}
    prise.action("changer", changer)

    # des lignes dans « À régler » ; genre « panne » : les administrateurs sont prévenus, « info » : non
    prise.regler(lambda: [{"cle": "vent", "genre": "info", "titre": "Vent fort", "raison": "Ce soir",
                           "choix": [("vu", "C'est noté", None, "Un instant", lambda: "Noté")]}])

    # compléter les lignes de « À régler » trouvées par l'app (ajouter un choix, par exemple)
    prise.retoucher(lambda lignes: None)

    # ajouter à ce que la page sait de la personne (D.moi) ; « raccourcis » s'affiche dans son accueil
    prise.moi(lambda moi: {"raccourcis": [{"nom": "Météo", "url": "/meteo/"}]})

    # GET renvoi/meteo/carte : rend l'adresse où envoyer la personne
    prise.renvoi("carte", lambda moi, parametres: "https://example.org/", membres=True)

    # remplacer toute une partie de l'app, « livres », « place », « famille » ou « suivi », par une classe qui hérite de la sienne
    # prise.remplacer("place", MaPlace(...))

    # une note de plus sur la fiche d'un titre ; les autres clés arrivent telles quelles dans la page
    prise.notes(lambda genre, tmdb: {"plus": [("Mon site", 4.1, "/ 5")]})

    # des titres que quelqu'un veut voir : Place ne les propose pas parce que personne ne les a lancés
    prise.proteger(lambda: {("movie", 603), ("tv", 1399)})

    # prise.demarrer(f) lance f une fois en arrière-plan ; prise.app donne accès au reste de l'app
```

`page.js` et `page.css`, dans le même dossier, sont chargés par la page s'ils existent. Ils sont lisibles sans connexion : n'y mets aucun secret.

```js
(() => {
  const vue = () => D["meteo/ciel"] ? `<section>${h2("Météo")}<p>${e(D["meteo/ciel"].ville)}</p></section>` : "";
  etendre({ou: "accueil", vue});          // ou "transferts", "applis", "famille", "profil"
  api("etat?blocs=meteo/ciel").then(d => { Object.assign(D, d); dessiner(); }).catch(() => {});
})();
```

Un onglet à elle, et ce qu'elle peut savoir d'une demande :

```js
etendre({onglet: "meteo", nom: "Météo", icone: '<path d="M4 12h16"/>', avant: "chercher", vue,
  blocs: ["meteo/ciel"],                    // rechargés tant que l'onglet est ouvert
  si: () => true,                           // montré ou non à cette personne
  fige: () => false,                        // vrai : la page ne se redessine pas, pendant une animation
  demande: (genre, tmdb) => {}});           // quelqu'un vient de demander ce titre
```

`carnets`, dans `noter.js`, liste les journaux où l'on note un film : une extension peut en ajouter un ou en changer un.

Pour une extension en plusieurs langues, donne tes traductions en haut de `page.js` avec `ajouterMots("en", {"Météo": "Weather"})`, puis écris `T("Météo")`. En Python : `from pantouflarr import langue`, puis `langue.ajouter("en", {"Choisis une ville.": "Choose a city."})` dans `monter`, et `langue.T("Choisis une ville.")`.

`e()` protège tout texte affiché ; les styles dans le HTML (`style="…"`) sont refusés par la page, passe par `page.css`.

Ce qu'une extension peut utiliser est décrit ici. Le reste du code peut changer d'une version à l'autre.
