"""What qBittorrent is receiving and sending right now."""
from datetime import datetime, timezone

from .fixes import tidy

INFINITE = 8640000  # what qBittorrent answers when it cannot tell the time left


def read(qbit):
    t = qbit.json("transfer/info")
    low = [x for x in qbit.json("torrents/info?filter=downloading") if not x["state"].startswith(("stopped", "paused"))]
    top = [x for x in qbit.json("torrents/info?filter=active&sort=upspeed&reverse=true") if x["upspeed"] >= 1000]
    finished = qbit.json("torrents/info?filter=completed&sort=completion_on&reverse=true&limit=6")
    return {"upload": t["up_info_speed"], "download": t["dl_info_speed"], "connected": t["connection_status"] != "disconnected",
            "incoming": [{"title": tidy(x["name"]), "pct": int(x["progress"] * 100), "speed": x["dlspeed"], "left": x["eta"] if 0 < x["eta"] < INFINITE else None, "size": x["size"]}
                        for x in sorted(low, key=lambda x: -x["dlspeed"])[:30]],
            "outgoing": [{"title": tidy(x["name"]), "speed": x["upspeed"]} for x in top[:12]],
            "finished": [{"title": tidy(x["name"]), "at": datetime.fromtimestamp(x["completion_on"], timezone.utc).isoformat(), "size": x["size"]} for x in finished if x["completion_on"] > 0]}
