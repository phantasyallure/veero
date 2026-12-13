"""Small per-site summary (home screen cards of the platform). Shared by the cloud publisher and the tests."""


def health(s):
    """0-100 compliance score of the site right now: open risks weigh on it, critical ones much more."""
    k = s["kpi"]
    score = 100 - 15 * k["critical"] - 6 * (k["open"] - k["critical"])
    if k.get("longest_open"):
        score -= min(15, k["longest_open"] / 60)      # a risk that stays open for long hurts the score
    return max(0, min(100, round(score)))


def summarize(rid, name, s):
    return {
        "id": rid, "name": name, "mode": s["meta"]["mode"], "speed": s["meta"].get("speed", 1),
        "health": health(s), "kpi": s["kpi"],
        "zones": [{"name": z["name"], "domain": z["domain"], "state": z["state"], "level": z["level"]} for z in s["zones"]],
    }
