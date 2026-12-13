"""Config loader: one file, many sites.

Top-level shared defaults + a `sites:` list (each site can override them).
A site has zones (polygons on the camera picture); each zone says which risk types to watch there.
"""
import os
import re

import yaml

from . import cameras, catalog

SHARED = ("language", "thresholds", "privacy", "camera", "telegram", "detectors")


def _merge(a, b):
    out = dict(a or {})
    out.update(b or {})
    return out


def _check_zone(sid, z):
    if not isinstance(z, dict) or not z.get("id") or len(z.get("polygon") or []) < 3:
        raise ValueError(f"site {sid}: every zone needs an id and a polygon of at least 3 points: {z!r}")
    bad = [w for w in (z.get("watch") or []) if w not in catalog.RISKS]
    if bad:
        raise ValueError(f"site {sid}, zone {z['id']}: unknown risk type {bad[0]!r}. Known: {', '.join(sorted(catalog.RISKS))}")
    if z.get("domain") not in (None, "hse", "quality"):
        raise ValueError(f"site {sid}, zone {z['id']}: domain must be hse or quality")


def load_config(path):
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    sites = raw.get("sites")
    if not sites:  # single-site file
        if not raw.get("zones"):
            raise ValueError("this config has no `sites:` list. Start from config.sites.example.yaml "
                             "(the Windows app does not need a sites list: it asks for the site ID and you draw the zones in its window)")
        sites = [{"id": raw.get("id", "main"), "name": raw.get("name", "Site"), "zones": raw.get("zones"), "demo": raw.get("demo")}]
    out, seen = [], set()
    for r in sites:
        sid = re.sub(r"[^a-z0-9_-]+", "-", str(r["id"]).lower()).strip("-")
        if not sid or sid in seen:
            raise ValueError(f"site id missing or duplicated: {r.get('id')!r}")
        if not r.get("zones"):
            raise ValueError(f"site {sid}: no zones defined")
        for z in r["zones"]:
            _check_zone(sid, z)
        seen.add(sid)
        res = {"id": sid, "name": r.get("name", sid), "zones": r["zones"], "demo": r.get("demo") or {}}
        merged = {"camera": _merge(raw.get("camera"), r.get("camera")), "cameras": r.get("cameras") or raw.get("cameras")}
        try:
            res["cameras"] = cameras.normalize(merged)
        except ValueError as e:
            raise ValueError(f"site {sid}: {e}")
        ids = {c["id"] for c in res["cameras"]}
        for z in r["zones"]:
            if z.get("camera") and ids and z["camera"] not in ids:
                raise ValueError(f"site {sid}, zone {z['id']}: camera {z['camera']!r} is not in this site's cameras ({', '.join(sorted(ids))})")
        for k in SHARED:
            base, own = raw.get(k), r.get(k)
            if isinstance(base, dict) or isinstance(own, dict):
                res[k] = _merge(base, own)
            elif k == "detectors":
                res[k] = own if own is not None else (base or [])
            else:
                res[k] = own if own is not None else base
        res["camera"] = res.get("camera") or {}
        res["language"] = res.get("language") or "fr"
        out.append(res)
    return {"sites": out, "platform_url": str(raw.get("platform_url") or "").strip().rstrip("/"), "gemini": raw.get("gemini") or {}, "access_code": str(os.environ.get("VEERO_ACCESS_CODE") or raw.get("access_code") or "")}
