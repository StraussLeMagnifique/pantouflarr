"""Ce que qBittorrent reçoit et envoie en ce moment."""
from datetime import datetime, timezone

from .regler import propre

INFINI = 8640000  # ce que qBittorrent répond quand il ne sait pas dire le temps restant


def lire(qbit):
    t = qbit.json("transfer/info")
    bas = [x for x in qbit.json("torrents/info?filter=downloading") if not x["state"].startswith(("stopped", "paused"))]
    haut = [x for x in qbit.json("torrents/info?filter=active&sort=upspeed&reverse=true") if x["upspeed"] >= 1000]
    finis = qbit.json("torrents/info?filter=completed&sort=completion_on&reverse=true&limit=6")
    return {"envoi": t["up_info_speed"], "reception": t["dl_info_speed"], "connecte": t["connection_status"] != "disconnected",
            "descend": [{"titre": propre(x["name"]), "pct": int(x["progress"] * 100), "vitesse": x["dlspeed"], "reste": x["eta"] if 0 < x["eta"] < INFINI else None, "taille": x["size"]}
                        for x in sorted(bas, key=lambda x: -x["dlspeed"])[:30]],
            "monte": [{"titre": propre(x["name"]), "vitesse": x["upspeed"]} for x in haut[:12]],
            "finis": [{"titre": propre(x["name"]), "quand": datetime.fromtimestamp(x["completion_on"], timezone.utc).isoformat(), "taille": x["size"]} for x in finis if x["completion_on"] > 0]}
