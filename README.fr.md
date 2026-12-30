# Pantouflarr

[English](README.md)

L'app de la famille, par-dessus Jellyfin et Seerr, et tout ce que tu veux bien lui brancher. Pensée d'abord pour le téléphone : on l'ouvre, on voit ce qui vient d'arriver, on demande un film, on est prévenu quand il est là.

**État : première version, jamais installée ailleurs que sur la machine où elle est écrite.** Sa sécurité a été relue et testée (voir [Sécurité](#sécurité)), mais aucun auditeur indépendant ne l'a examinée. En français ou en anglais ; le code et les noms des réglages sont en anglais.

![L'accueil sur un ordinateur](screenshots/fr/desktop.webp)

| Accueil | Un titre | Chercher | Demandes |
|:---:|:---:|:---:|:---:|
| ![Accueil](screenshots/fr/home.webp) | ![Un titre](screenshots/fr/title.webp) | ![Chercher](screenshots/fr/search.webp) | ![Demandes](screenshots/fr/requests.webp) |

| À noter | Un livre | Transferts | Place |
|:---:|:---:|:---:|:---:|
| ![À noter](screenshots/fr/rate.webp) | ![Un livre](screenshots/fr/book.webp) | ![Transferts](screenshots/fr/transfers.webp) | ![Place](screenshots/fr/storage.webp) |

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

Admin, Applis montre l'état de chaque service branché. Une partie `[[app]]` en ajoute d'autres à surveiller, comme Bazarr ou Homarr.

Un service laissé vide n'apparaît nulle part. L'administrateur est prévenu quand un service branché ou un tracker tombe en panne.

Chacun entre avec son compte Jellyfin. Un administrateur de Jellyfin l'est aussi ici. Un membre ne voit que ses demandes, ce qu'il a vu, et les bibliothèques qui lui sont ouvertes. Les livres, eux, sont visibles par tous les comptes ; les prochaines sorties, par ceux à qui toutes les bibliothèques sont ouvertes.

### Ce qui peut effacer des fichiers

Un seul écran, Admin puis Place, et seulement pour l'administrateur. L'app propose les titres que personne n'a regardés, ou que tout le monde a finis, d'après l'historique de Jellyfin. Elle n'en efface aucun d'elle-même : il faut les cocher et confirmer, et le calcul est refait juste avant. Dans « À régler », « Autre version » abandonne aussi le téléchargement en cours.

### Ce qui ne sert qu'à toi

Tes propres outils se branchent par des extensions, dans un dossier à part, sans modifier ce code : voir [EXTENSIONS.fr.md](EXTENSIONS.fr.md).

### Ce qui sort de chez toi

- Rien n'est lu sur Letterboxd : l'app ne fait que l'ouvrir. Refract reçoit ce qu'elle choisit d'enregistrer, avec sa propre clé, gardée en clair dans `data/`.
- Avec Calibre, le titre et l'auteur des livres consultés ou cherchés partent vers Apple Books, la BnF et Wikidata.
- Les images viennent de TMDB et d'Apple, chargées par le téléphone.

## Il faut

- Docker, ou Python 3.11 ou plus récent (et rien d'autre à installer que `cryptography`)
- Jellyfin et Seerr reliés entre eux ; écrit pour Jellyfin 12.4 et Seerr 3.5, les versions d'avant n'ont pas été essayées
- une adresse en HTTPS pour les notifications et l'icône sur l'écran d'accueil

## Installer avec Docker

```sh
mkdir -p pantouflarr/config && cd pantouflarr
curl -O https://raw.githubusercontent.com/StraussLeMagnifique/pantouflarr/main/compose.yaml
curl -o config/settings.toml https://raw.githubusercontent.com/StraussLeMagnifique/pantouflarr/main/settings.example.fr.toml
chmod 600 config/settings.toml
```

Remplis `config/settings.toml` : l'adresse que ta famille ouvrira, puis l'adresse et la clé de Jellyfin (Tableau de bord, Clés API) et de Seerr (Paramètres, Général), puis les services facultatifs que tu veux. Ensuite :

```sh
docker compose run --rm pantouflarr --check   # dit si chaque service répond
docker compose up -d
```

- **Dans un conteneur, `127.0.0.1` désigne le conteneur lui-même.** Mets Pantouflarr sur le même réseau Docker que tes services (les lignes `networks` de `compose.yaml`) et utilise leurs noms, comme `http://jellyfin:8096` ; ou écris l'adresse de la machine, comme `http://192.168.1.10:8096`.
- Tout est dans `config/` : réglages, données, et tes extensions si tu en as (`folder = "/config/extensions"`). Ce dossier doit appartenir au compte écrit après `user:` dans `compose.yaml`.
- Pour les livres, monte la bibliothèque Calibre en lecture seule : la ligne est prête dans `compose.yaml`.
- Le bouton « Relancer » des applis ne marche pas depuis un conteneur, qui ne peut pas commander les autres : laisse `restart` vide.
- Mettre à jour : `docker compose pull && docker compose up -d`. L'image existe pour x86 et ARM (Raspberry Pi 4 et 5, en 64 bits).

L'app écoute sur `127.0.0.1:8787` : mets un proxy HTTPS devant, voir [Derrière nginx](#derrière-nginx).

## Installer sans Docker

```sh
git clone https://github.com/StraussLeMagnifique/pantouflarr.git
cd pantouflarr
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp settings.example.fr.toml settings.toml && chmod 600 settings.toml
```

Remplis `settings.toml` : l'adresse et la clé de Jellyfin (Tableau de bord, Clés API) et de Seerr (Paramètres, Général), puis les services facultatifs que tu veux. Ensuite :

```sh
.venv/bin/python -m pantouflarr --check   # dit si chaque service répond
.venv/bin/python -m pantouflarr
```

Chaque réglage peut aussi venir de l'environnement, qui passe avant le fichier : `PANTOUFLARR_JELLYFIN_KEY`, `PANTOUFLARR_SEERR_URL`, etc.

### La langue

`language = "fr"` dans `[server]` met toute l'app en français, notifications comprises, pour tout le monde ; c'est déjà fait dans `settings.example.fr.toml`. Sans cette ligne, elle est en anglais. Titres et résumés sont demandés dans la même langue, et les livres cherchés dans la boutique française d'Apple, ou britannique en anglais. Les messages techniques du journal sont en anglais.

Pour une autre langue : copie `pantouflarr/languages/fr.json`, traduis les textes de droite, et ajoute-la à la ligne `LOCALE` de `static/texts.js`. Un essai dit ce qui manque.

### Derrière nginx

À la racine d'un domaine ou dans un sous-dossier, au choix. Le préfixe doit être retiré, c'est le rôle de la barre finale :

```nginx
location /pantouflarr/ {
    proxy_pass http://127.0.0.1:8787/;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

La deuxième ligne dit à l'app d'où vient un essai de connexion : quelqu'un qui essaie des mots de passe ne bloque alors que lui-même. Si un autre proxy est déjà devant ce nginx et pose cet en-tête, enlève la ligne. Caddy et Traefik le posent tout seuls.

Avec `listen = "unix:/chemin/pantouflarr.sock"`, écris `proxy_pass http://unix:/chemin/pantouflarr.sock:/;`. C'est préférable sur une machine partagée, où les autres comptes peuvent joindre `127.0.0.1`.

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

- Tout est fermé par défaut : sans compte, seules la connexion et l'invitation répondent ; un membre n'atteint qu'une courte liste d'adresses, écrite en haut de `server.py`.
- Un administrateur de Jellyfin est administrateur ici. Un droit retiré ou un compte fermé compte dans les cinq minutes, plus tard si Jellyfin ne répond pas.
- N'ouvre jamais le port de l'app sur Internet : mets un proxy HTTPS devant, et commence `address` par `https://` pour que le cookie de session ne circule jamais en clair.
- `data/` contient les jetons de session Jellyfin et les clés Refract. Une sauvegarde de ce dossier est aussi sensible que `settings.toml`.
- D'autres applis servies **sous le même nom de domaine**, même dans un autre dossier, ne sont pas séparées de celle-ci par le navigateur : une faille chez l'une peut agir ici. Un sous-domaine à part est plus sûr.

`tests/test_security.py` contient les attaques essayées.

## Essayer sans rien brancher

```sh
.venv/bin/python -m tests.fake --fr   # http://127.0.0.1:8787/, compte « admin » ou « Camille », mot de passe « slippers »
```

De faux services, en mémoire ; `--simple` n'ouvre que Jellyfin et Seerr, et sans `--fr` l'app est en anglais. Les essais automatiques s'en servent aussi : `.venv/bin/python -m unittest`

## Où sont les choses

| Fichier | Rôle |
|---|---|
| `pantouflarr/settings.py` | lit et vérifie les réglages |
| `pantouflarr/services.py` | parle à Jellyfin, à Seerr et aux services facultatifs |
| `pantouflarr/family.py` | connexion, comptes, invitations |
| `pantouflarr/titles.py` | recherche, fiches, envoi d'une demande |
| `pantouflarr/arrivals.py`, `notifications.py` | repère ce qui arrive, prévient les téléphones |
| `pantouflarr/tracking.py` | ce que chacun vient de voir, Letterboxd et Refract |
| `pantouflarr/releases.py`, `fixes.py`, `storage.py` | prochaines sorties, pannes et téléchargements bloqués, place sur le disque |
| `pantouflarr/transfers.py`, `extensions.py` | ce que qBittorrent fait en ce moment, chargement des extensions |
| `pantouflarr/books.py`, `calibre.py`, `catalog.py`, `text.py` | demandes de livres et Kindle, bibliothèque, sites consultés, choix du bon fichier |
| `pantouflarr/language.py`, `languages/` | la langue de l'installation et les traductions |
| `pantouflarr/server.py` | les adresses, et qui a le droit à quoi |
| `pantouflarr/static/` | l'app elle-même, sans étape de construction |

Les données (sessions, invitations, abonnements aux notifications, clé d'envoi) vont dans `data/`. Ce dossier et `settings.toml` ne doivent jamais être partagés.

## Licence

[AGPL-3.0](LICENSE) ou ultérieure. Les polices Geist, Instrument Sans et Gabarito sont sous licence OFL, jointe dans `pantouflarr/static/fonts/`.

Titres et images viennent de TMDB. Ce produit utilise l'API de TMDB mais n'est ni approuvé ni certifié par TMDB.
