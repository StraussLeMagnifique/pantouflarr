# Pantouflarr

[English](README.md)

L'app de la famille, par-dessus Jellyfin et Seerr, et tout ce que tu veux bien lui brancher. Pensée d'abord pour le téléphone : on l'ouvre, on voit ce qui vient d'arriver, on demande un film, on est prévenu quand il est là.

**État : première version, jamais installée ailleurs que sur la machine où elle est écrite.** Sa sécurité a été relue et testée (voir [Sécurité](#sécurité)), mais aucun auditeur indépendant ne l'a examinée. En français ou en anglais.

![L'accueil sur un ordinateur](captures/fr/bureau.webp)

| Accueil | Un titre | Chercher | Demandes |
|:---:|:---:|:---:|:---:|
| ![Accueil](captures/fr/accueil.webp) | ![Un titre](captures/fr/fiche.webp) | ![Chercher](captures/fr/chercher.webp) | ![Demandes](captures/fr/demandes.webp) |

| À noter | Un livre | Transferts | Place |
|:---:|:---:|:---:|:---:|
| ![À noter](captures/fr/noter.webp) | ![Un livre](captures/fr/livre.webp) | ![Transferts](captures/fr/transferts.webp) | ![Place](captures/fr/place.webp) |

Données de démonstration : les personnes et les demandes sont inventées. Les affiches et les images viennent de TMDB et d'Apple Books et appartiennent à leurs auteurs ; l'app n'est livrée avec aucun contenu.

## Ce qu'elle fait

- **Accueil** : le dernier arrivé en grand, les précédents, les demandes en cours.
- **Demandes** : où en est chaque demande. L'administrateur accepte ou refuse d'un geste.
- **Chercher** : un film ou une série, sa fiche (notes, langues, saisons, distribution), et un bouton pour le demander.
- **Notifications** sur le téléphone quand une demande est arrivée, une seule par saison.
- **Famille** (administrateur) : inviter avec un code, créer, supprimer, changer un mot de passe. Les comptes Jellyfin et Seerr sont faits ensemble.
- **À noter** : ce que chacun vient de finir, à enregistrer et noter. Refract reçoit la note directement. Pour Letterboxd, l'app ouvre celle de l'iPhone par son lien officiel, avec le film, la date et la note déjà remplis ; ailleurs, elle ouvre la page du film.
- **Raccourcis** vers tes autres applis, rangés par groupe, avec tes propres icônes si tu veux.
- Cinq apparences, claires et sombres.

Et selon ce que tu branches, tout est facultatif :

| Avec | Tu as en plus |
|---|---|
| Sonarr, Radarr | les prochaines sorties, les téléchargements bloqués à régler d'un bouton, la place sur le disque et ce qui peut partir |
| Prowlarr | les trackers en panne, avec un bouton pour réessayer |
| une commande de relance | un bouton « Relancer » pour l'appli, dans Admin puis Applis |
| qBittorrent | les transferts en direct ; supprimer un titre emporte aussi ses torrents, et rien n'est proposé avant la fin du partage demandé |
| Calibre | la bibliothèque de livres, leurs fiches, l'EPUB à ouvrir |
| Shelfmark | demander des livres ; Calibre doit ajouter tout seul ce que Shelfmark télécharge |
| un serveur mail | envoyer un livre sur sa Kindle |

Admin, Applis montre l'état de chaque service branché. Une partie `[[appli]]` en ajoute d'autres à surveiller, comme Bazarr ou Homarr.

Un service laissé vide n'apparaît nulle part. L'administrateur est prévenu quand un service branché ou un tracker tombe en panne.

Chacun entre avec son compte Jellyfin. Un administrateur de Jellyfin l'est aussi ici. Un membre ne voit que ses demandes, ce qu'il a vu, et les bibliothèques qui lui sont ouvertes. Les livres, eux, sont visibles par tous les comptes ; les prochaines sorties, par ceux à qui toutes les bibliothèques sont ouvertes.

### Ce qui peut effacer des fichiers

Un seul écran, Admin puis Place, et seulement pour l'administrateur. L'app propose les titres que personne n'a regardés, ou que tout le monde a finis, d'après l'historique de Jellyfin. Elle n'en efface aucun d'elle-même : il faut les cocher et confirmer, et le calcul est refait juste avant. Dans « À régler », « Autre version » abandonne aussi le téléchargement en cours.

### Ce qui ne sert qu'à toi

Tes propres outils se branchent par des extensions, dans un dossier à part, sans modifier ce code : voir [EXTENSIONS.fr.md](EXTENSIONS.fr.md).

### Ce qui sort de chez toi

- Rien n'est lu sur Letterboxd : l'app ne fait que l'ouvrir. Refract reçoit ce qu'elle choisit d'enregistrer, avec sa propre clé, gardée en clair dans `donnees/`.
- Avec Calibre, le titre et l'auteur des livres consultés ou cherchés partent vers Apple Books, la BnF et Wikidata.
- Les images viennent de TMDB et d'Apple, chargées par le téléphone.

## Il faut

- Python 3.11 ou plus récent (et rien d'autre à installer que `cryptography`)
- Jellyfin et Seerr reliés entre eux ; écrit pour Jellyfin 12.4 et Seerr 3.5, les versions d'avant n'ont pas été essayées
- une adresse en HTTPS pour les notifications et l'icône sur l'écran d'accueil

## Installer

```sh
git clone https://github.com/StraussLeMagnifique/pantouflarr.git
cd pantouflarr
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp reglages.exemple.toml reglages.toml && chmod 600 reglages.toml
```

Remplis `reglages.toml` : l'adresse et la clé de Jellyfin (Tableau de bord, Clés API) et de Seerr (Paramètres, Général), puis les services facultatifs que tu veux. Ensuite :

```sh
.venv/bin/python -m pantouflarr --verifier   # dit si chaque service répond
.venv/bin/python -m pantouflarr
```

Chaque réglage peut aussi venir de l'environnement, qui passe avant le fichier : `PANTOUFLARR_JELLYFIN_CLE`, `PANTOUFLARR_SEERR_URL`, etc.

### La langue

`langue = "en"` dans `[serveur]` met toute l'app en anglais, notifications comprises, pour tout le monde. Les noms des réglages, eux, restent en français. Titres et résumés sont alors demandés en anglais, et les livres cherchés dans la boutique britannique d'Apple. Les messages techniques du journal restent en français.

Pour une autre langue : copie `pantouflarr/langues/en.json`, traduis les textes de droite, et ajoute-la à la ligne `LOCALE` de `static/textes.js`. Un essai dit ce qui manque.

### Derrière nginx

À la racine d'un domaine ou dans un sous-dossier, au choix. Le préfixe doit être retiré, c'est le rôle de la barre finale :

```nginx
location /pantouflarr/ {
    proxy_pass http://127.0.0.1:8787/;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

La deuxième ligne dit à l'app d'où vient un essai de connexion : quelqu'un qui essaie des mots de passe ne bloque alors que lui-même. Si un autre proxy est déjà devant ce nginx et pose cet en-tête, enlève la ligne. Caddy et Traefik le posent tout seuls.

Avec `ecoute = "unix:/chemin/pantouflarr.sock"`, écris `proxy_pass http://unix:/chemin/pantouflarr.sock:/;`. C'est préférable sur une machine partagée, où les autres comptes peuvent joindre `127.0.0.1`.

### Lancer au démarrage

`~/.config/systemd/user/pantouflarr.service` :

```ini
[Service]
WorkingDirectory=%h/pantouflarr
ExecStart=%h/pantouflarr/.venv/bin/python -m pantouflarr
Environment=PYTHONUNBUFFERED=1 MALLOC_ARENA_MAX=4
Restart=on-failure

[Install]
WantedBy=default.target
```

## Sécurité

- Tout est fermé par défaut : sans compte, seules la connexion et l'invitation répondent ; un membre n'atteint qu'une courte liste d'adresses, écrite en haut de `serveur.py`.
- Un administrateur de Jellyfin est administrateur ici. Un droit retiré ou un compte fermé compte dans les cinq minutes, plus tard si Jellyfin ne répond pas.
- N'ouvre jamais le port de l'app sur Internet : mets un proxy HTTPS devant, et commence `adresse` par `https://` pour que le cookie de session ne circule jamais en clair.
- `donnees/` contient les jetons de session Jellyfin et les clés Refract. Une sauvegarde de ce dossier est aussi sensible que `reglages.toml`.
- D'autres applis servies **sous le même nom de domaine**, même dans un autre dossier, ne sont pas séparées de celle-ci par le navigateur : une faille chez l'une peut agir ici. Un sous-domaine à part est plus sûr.

`essais/test_securite.py` contient les attaques essayées.

## Essayer sans rien brancher

```sh
.venv/bin/python -m essais.faux   # http://127.0.0.1:8787/, compte « admin » ou « Camille », mot de passe « pantoufle »
```

De faux services, en mémoire ; `--simple` n'ouvre que Jellyfin et Seerr, `--en` met l'app en anglais. Les essais automatiques s'en servent aussi : `.venv/bin/python -m unittest`

## Où sont les choses

| Fichier | Rôle |
|---|---|
| `pantouflarr/reglages.py` | lit et vérifie les réglages |
| `pantouflarr/services.py` | parle à Jellyfin, à Seerr et aux services facultatifs |
| `pantouflarr/famille.py` | connexion, comptes, invitations |
| `pantouflarr/titres.py` | recherche, fiches, envoi d'une demande |
| `pantouflarr/arrivees.py`, `notifs.py` | repère ce qui arrive, prévient les téléphones |
| `pantouflarr/suivi.py` | ce que chacun vient de voir, Letterboxd et Refract |
| `pantouflarr/sorties.py`, `regler.py`, `place.py` | prochaines sorties, pannes et téléchargements bloqués, place sur le disque |
| `pantouflarr/transferts.py`, `extensions.py` | ce que qBittorrent fait en ce moment, chargement des extensions |
| `pantouflarr/livres.py`, `calibre.py`, `catalogue.py`, `texte.py` | demandes de livres et Kindle, bibliothèque, sites consultés, choix du bon fichier |
| `pantouflarr/langue.py`, `langues/` | la langue de l'installation et les traductions |
| `pantouflarr/serveur.py` | les adresses, et qui a le droit à quoi |
| `pantouflarr/static/` | l'app elle-même, sans étape de construction |

Les données (sessions, invitations, abonnements aux notifications, clé d'envoi) vont dans `donnees/`. Ce dossier et `reglages.toml` ne doivent jamais être partagés.

## Licence

[AGPL-3.0](LICENSE) ou ultérieure. Les polices Geist, Instrument Sans et Gabarito sont sous licence OFL, jointe dans `pantouflarr/static/polices/`.

Titres et images viennent de TMDB. Ce produit utilise l'API de TMDB mais n'est ni approuvé ni certifié par TMDB.
