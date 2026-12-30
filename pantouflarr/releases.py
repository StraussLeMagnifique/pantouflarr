"""What comes out soon, from the calendars of Sonarr and Radarr."""
from datetime import datetime, timedelta, timezone

from .language import T


def next(sonarr, radarr, zone, brief, how_many=4):
    """[(date, kind, tmdb, title, detail, details)]: a title appears only once, at its nearest date."""
    today = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    iso = lambda d: d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    q, raw, outages = {"start": iso(today), "end": iso(today + timedelta(days=90))}, [], []

    def series():
        for e in sonarr("GET", "/calendar", includeSeries=True, **q):
            if not e.get("hasFile") and e.get("airDateUtc"):
                raw.append((e["airDateUtc"], "tv", e["series"].get("tmdbId"), e["series"]["title"], T("Season {0}, episode {1}", e['seasonNumber'], e['episodeNumber'])))

    def films():
        for m in radarr("GET", "/calendar", **q):
            for k, word in (("digitalRelease", T("Digital release")), ("physicalRelease", T("Blu-ray release"))):
                if not m.get("hasFile") and m.get(k) and m[k] >= q["start"]:
                    raw.append((m[k], "movie", m.get("tmdbId"), m["title"], word))
                    break
    wanted = [f for s, f in ((sonarr, series), (radarr, films)) if s]
    for f in wanted:
        try:
            f()
        except (OSError, ValueError) as e:
            print(f"calendar, {f.__name__}: {type(e).__name__} {e}", flush=True)
            outages.append(e)
    if len(outages) == len(wanted):
        raise outages[0]
    out, watched = [], set()
    for at, kind, tmdb, title, detail in sorted(raw, key=lambda b: b[0]):
        if (kind, title) in watched or len(out) == how_many:
            continue
        watched.add((kind, title))
        try:
            f = brief(kind, tmdb) if tmdb else {}
        except (OSError, ValueError) as e:
            print(f"title {kind}/{tmdb}: {e}", flush=True)
            f = {}
        out.append((at, kind, tmdb, f.get("title") or title, detail, f))
    return out
