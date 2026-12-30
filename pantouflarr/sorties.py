"""Ce qui sort bientôt, d'après les calendriers de Sonarr et de Radarr."""
from datetime import datetime, timedelta, timezone

from .langue import T


def prochaines(sonarr, radarr, fuseau, bref, combien=4):
    """[(date, genre, tmdb, titre, détail, fiche)] : un titre n'apparaît qu'une fois, à sa date la plus proche."""
    auj = datetime.now(fuseau).replace(hour=0, minute=0, second=0, microsecond=0)
    iso = lambda d: d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    q, brut, pannes = {"start": iso(auj), "end": iso(auj + timedelta(days=90))}, [], []

    def series():
        for e in sonarr("GET", "/calendar", includeSeries=True, **q):
            if not e.get("hasFile") and e.get("airDateUtc"):
                brut.append((e["airDateUtc"], "tv", e["series"].get("tmdbId"), e["series"]["title"], T("Saison {0}, épisode {1}", e['seasonNumber'], e['episodeNumber'])))

    def films():
        for m in radarr("GET", "/calendar", **q):
            for k, mot in (("digitalRelease", T("Sortie numérique")), ("physicalRelease", T("Sortie en Blu-ray"))):
                if not m.get("hasFile") and m.get(k) and m[k] >= q["start"]:
                    brut.append((m[k], "movie", m.get("tmdbId"), m["title"], mot))
                    break
    voulus = [f for s, f in ((sonarr, series), (radarr, films)) if s]
    for f in voulus:
        try:
            f()
        except (OSError, ValueError) as e:
            print(f"calendrier, {f.__name__} : {type(e).__name__} {e}", flush=True)
            pannes.append(e)
    if len(pannes) == len(voulus):
        raise pannes[0]
    out, vus = [], set()
    for quand, genre, tmdb, titre, detail in sorted(brut, key=lambda b: b[0]):
        if (genre, titre) in vus or len(out) == combien:
            continue
        vus.add((genre, titre))
        try:
            f = bref(genre, tmdb) if tmdb else {}
        except (OSError, ValueError) as e:
            print(f"titre {genre}/{tmdb} : {e}", flush=True)
            f = {}
        out.append((quand, genre, tmdb, f.get("titre") or titre, detail, f))
    return out
