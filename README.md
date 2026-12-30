# Pantouflarr

[Français](README.fr.md)

The family app, on top of Jellyfin and Seerr, plus whatever you choose to plug in. Made for the phone first: open it, see what just arrived, request a film, get a notification when it is there.

**Status: first version, never installed anywhere but on the machine it is written on.** Its security was reviewed and is tested (see [Security](#security)), but no independent auditor has looked at it. In French or English.

![Home on a computer](screenshots/en/desktop.webp)

| Home | A title | Search | Requests |
|:---:|:---:|:---:|:---:|
| ![Home](screenshots/en/home.webp) | ![A title](screenshots/en/title.webp) | ![Search](screenshots/en/search.webp) | ![Requests](screenshots/en/requests.webp) |

| To rate | A book | Transfers | Storage |
|:---:|:---:|:---:|:---:|
| ![To rate](screenshots/en/rate.webp) | ![A book](screenshots/en/book.webp) | ![Transfers](screenshots/en/transfers.webp) | ![Storage](screenshots/en/storage.webp) |

Demo data: the people and requests are made up. Posters and pictures come from TMDB and Apple Books and belong to their owners; nothing comes with the app.

## What it does

- **Home**: the latest arrival in large, the previous ones, the requests in progress.
- **Requests**: where each request stands. The administrator approves or declines in one tap.
- **Search**: a film or a show, its page (ratings, languages, seasons, cast), and a button to request it.
- **Notifications** on the phone when a request has arrived, only one per season.
- **Family** (administrator): invite with a code, create, delete, change a password. Jellyfin and Seerr accounts are made together.
- **To rate**: what each person just finished, to log and rate. Refract gets the rating directly. For Letterboxd, the iPhone app is opened through its official link, with the film, date and rating already filled in; anywhere else, the film's page is opened.
- **Shortcuts** to your other apps, sorted by group, with your own icons if you like.
- Five looks, light and dark.

And depending on what you plug in, all of it optional:

| With | You also get |
|---|---|
| Sonarr, Radarr | upcoming releases, stuck downloads to sort out with a button, disk space and what could go |
| Prowlarr | trackers that are down, with a button to try again |
| a restart command | a "Restart" button for the app, in Admin then Apps |
| qBittorrent | live transfers; deleting a title also removes its torrents, and nothing is suggested before the sharing you asked for is over |
| Calibre | the book library, a page for each book, the EPUB to open |
| Shelfmark | requesting books; Calibre must add on its own what Shelfmark downloads |
| a mail server | sending a book to a Kindle |

Admin, Apps shows the state of each service you plugged in. An `[[app]]` section adds others to watch, such as Bazarr or Homarr.

A service left empty shows up nowhere. The administrator is notified when a service or a tracker goes down.

Everyone signs in with their Jellyfin account. A Jellyfin administrator is one here too. A member only sees their own requests, what they have watched, and the libraries open to them. Books, however, are visible to every account; upcoming releases, to those who can open every library.

### What can erase files

One screen only, Admin then Storage, and only for the administrator. The app suggests titles nobody has watched, or that everyone has finished, based on the Jellyfin history. It never erases anything by itself: you have to tick titles and confirm, and everything is worked out again just before. In "Needs attention", "Another version" also drops the current download.

### What only you need

Your own tools plug in as extensions, in a separate folder, without changing this code: see [EXTENSIONS.md](EXTENSIONS.md).

### What leaves your home

- Nothing is read from Letterboxd: the app only opens it. Refract receives what each person chooses to log, with their own key, kept in plain text in `data/`.
- With Calibre, the title and author of the books people open or search for go to Apple Books, the French national library (BnF) and Wikidata.
- Images come from TMDB and Apple, loaded by the phone.

## You need

- Docker, or Python 3.11 or later (and nothing else to install but `cryptography`)
- Jellyfin and Seerr linked together; written for Jellyfin 12.4 and Seerr 3.5, earlier versions have not been tried
- an HTTPS address for notifications and the home screen icon

## Install with Docker

```sh
mkdir -p pantouflarr/config && cd pantouflarr
curl -O https://raw.githubusercontent.com/StraussLeMagnifique/pantouflarr/main/compose.yaml
curl -o config/settings.toml https://raw.githubusercontent.com/StraussLeMagnifique/pantouflarr/main/settings.example.toml
chmod 600 config/settings.toml
```

Fill in `config/settings.toml`: the address your family will open, then the address and key of Jellyfin (Dashboard, API Keys) and Seerr (Settings, General), then the optional services you want. Then:

```sh
docker compose run --rm pantouflarr --check   # says whether each service answers
docker compose up -d
```

- **Inside a container, `127.0.0.1` is the container itself.** Put Pantouflarr on the same Docker network as your services (the `networks` lines of `compose.yaml`) and use their names, such as `http://jellyfin:8096`; or write the address of the machine, such as `http://192.168.1.10:8096`.
- Everything is in `config/`: settings, data, and your extensions if you have any (`folder = "/config/extensions"`). The folder must belong to the account written after `user:` in `compose.yaml`.
- For books, mount the Calibre library, read-only: the line is ready in `compose.yaml`.
- The "Restart" button for the apps does not work from a container, which cannot command the others: leave `restart` empty.
- Update: `docker compose pull && docker compose up -d`. The image exists for x86 and ARM (Raspberry Pi 4 and 5, 64-bit).

The app listens on `127.0.0.1:8787`: put an HTTPS proxy in front, see [Behind nginx](#behind-nginx).

## Install without Docker

```sh
git clone https://github.com/StraussLeMagnifique/pantouflarr.git
cd pantouflarr
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp settings.example.toml settings.toml && chmod 600 settings.toml
```

Fill in `settings.toml`: the address and key of Jellyfin (Dashboard, API Keys) and Seerr (Settings, General), then the optional services you want. Then:

```sh
.venv/bin/python -m pantouflarr --check   # says whether each service answers
.venv/bin/python -m pantouflarr
```

Every setting can also come from the environment, which wins over the file: `PANTOUFLARR_JELLYFIN_KEY`, `PANTOUFLARR_SEERR_URL`, etc.

### Language

The app is in English. `language = "fr"` in `[server]` puts it all in French for everyone, notifications included. Titles and overviews are then requested in French, and books are searched in Apple's French store. Technical messages in the log stay in English.

For another language: copy `pantouflarr/languages/fr.json`, translate the texts on the right, and add it to the `LOCALE` line in `static/texts.js`. A test tells you what is missing.

### Behind nginx

At the root of a domain or in a subfolder, as you like. The prefix must be removed, which is what the final slash does:

```nginx
location /pantouflarr/ {
    proxy_pass http://127.0.0.1:8787/;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

The second line tells the app where a sign-in attempt comes from: someone trying passwords then only locks themselves out. If another proxy already stands in front of this nginx and sets that header, leave the line out. Caddy and Traefik set it on their own.

With `listen = "unix:/path/pantouflarr.sock"`, write `proxy_pass http://unix:/path/pantouflarr.sock:/;`. This is better on a shared machine, where other accounts can reach `127.0.0.1`.

### Start at boot

`~/.config/systemd/user/pantouflarr.service`:

```ini
[Service]
WorkingDirectory=%h/pantouflarr
ExecStart=%h/pantouflarr/.venv/bin/python -m pantouflarr
Environment=PYTHONUNBUFFERED=1 MALLOC_ARENA_MAX=4
Restart=on-failure

[Install]
WantedBy=default.target
```

## Security

- Everything is closed by default: without an account, only the sign-in and invitation pages answer; a member can only reach a short list of addresses, written at the top of `server.py`.
- An administrator of Jellyfin is an administrator here. A removed right or a closed account takes effect within five minutes, later if Jellyfin does not answer.
- Never open the app's port to the Internet: put an HTTPS proxy in front, and start `address` with `https://` so that the session cookie never travels in clear.
- `data/` holds the Jellyfin session tokens and the Refract keys. A backup of that folder is as sensitive as `settings.toml`.
- Other apps served **from the same domain name**, even in another folder, are not separated from this one by the browser: a flaw in one of them can act here. A subdomain of its own is safer.

`tests/test_security.py` holds the attacks that were tried.

## Try it without plugging anything in

```sh
.venv/bin/python -m tests.fake   # http://127.0.0.1:8787/, account "admin" or "Camille", password "slippers"
```

Fake services, in memory; `--simple` only opens Jellyfin and Seerr, `--fr` puts the app in French. The automatic tests use them too: `.venv/bin/python -m unittest`

## Where things are

| File | Role |
|---|---|
| `pantouflarr/settings.py` | reads and checks the settings |
| `pantouflarr/services.py` | talks to Jellyfin, Seerr and the optional services |
| `pantouflarr/family.py` | sign-in, accounts, invitations |
| `pantouflarr/titles.py` | search, title pages, sending a request |
| `pantouflarr/arrivals.py`, `notifications.py` | spots what arrives, notifies the phones |
| `pantouflarr/tracking.py` | what each person just watched, Letterboxd and Refract |
| `pantouflarr/releases.py`, `fixes.py`, `storage.py` | upcoming releases, failures and stuck downloads, disk space |
| `pantouflarr/transfers.py`, `extensions.py` | what qBittorrent is doing right now, loading extensions |
| `pantouflarr/books.py`, `calibre.py`, `catalog.py`, `text.py` | book requests and Kindle, library, sites consulted, picking the right file |
| `pantouflarr/language.py`, `languages/` | the language of the installation and the translations |
| `pantouflarr/server.py` | the addresses, and who is allowed what |
| `pantouflarr/static/` | the app itself, with no build step |

Data (sessions, invitations, notification subscriptions, sending key) goes in `data/`. That folder and `settings.toml` must never be shared.

## Licence

[AGPL-3.0](LICENSE) or later. The Geist, Instrument Sans and Gabarito fonts are under the OFL licence, included in `pantouflarr/static/fonts/`.

Titles and images come from TMDB. This product uses the TMDB API but is not endorsed or certified by TMDB.
