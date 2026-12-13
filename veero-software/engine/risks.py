"""Veero Solutions - HSE & quality decision engine.

Pure logic, no computer-vision dependency. Every analysis tick it receives what the camera(s) saw and decides
which RISKS exist, when to alert, and when to escalate.

Detections (normalized coordinates 0..1):
    [{"cls": "person", "conf": .91, "box": (x1, y1, x2, y2), "ar": 0.42}, ...]
  * ``cls`` is a raw model class name ("person", "truck", "bottle") or ``"risk:<type>"`` when a custom model's class was
    mapped to a Veero risk type in config.yaml (for example NO-Hardhat -> "risk:no_ppe", fire -> "risk:fire").
  * ``ar`` = pixel width / height of the box (used to see a person lying down). Optional.

Zones: polygons drawn on a camera picture. Each has a ``watch`` list of the risk types to look for there, and the id of the
camera it belongs to (``camera``). With several cameras, call ``update(ts, dets, camera=<id>)`` for each camera's own detections:
only that camera's zones are evaluated, so a zone is never judged on another camera's picture.

Life cycle of a risk (per zone + type):
    seen for `confirm` s  ->  DETECTED  (alert to the HSE or the quality manager)
    seen again / not taken in charge for `escalate` s  ->  ESCALATED  (alert to the administration, once)
    not seen for `clear` s  ->  RESOLVED  (credited to the manager who tapped "pris en charge", when known)

Built-in rules that work with the stock YOLO model (no extra model needed):
    restricted    a person stands in the zone
    fall          a person lies on the ground in the zone (wide, flat box)
    vehicle       a person is close to a vehicle
    exit_blocked  an obstacle stays in front of an exit / extinguisher
    foreign       a forbidden object (phone, bottle, cup...) is inside a production / food zone
Everything else (fire, smoke, missing PPE, dirt, pests, spills...) needs a model trained for it: see MODELS.md.
"""
from __future__ import annotations

import time
from collections import deque

from . import catalog

# type -> (level, confirm s, clear s, escalate s)
PROFILE = {
    "fire": ("critical", 2, 15, 60), "smoke": ("critical", 3, 15, 60), "fall": ("critical", 4, 10, 60), "height": ("critical", 4, 10, 60),
    "no_ppe": ("warn", 5, 10, 180), "spill": ("warn", 5, 15, 300), "restricted": ("warn", 3, 8, 120), "vehicle": ("warn", 2, 5, 60),
    "exit_blocked": ("warn", 30, 10, 300), "smoking": ("warn", 3, 10, 180),
    "dirt": ("warn", 5, 15, 300), "foreign": ("warn", 3, 10, 120), "hygiene_ppe": ("warn", 5, 10, 180), "floor_product": ("warn", 5, 10, 180),
    "pest": ("warn", 3, 20, 120), "cross": ("warn", 5, 10, 180), "cold_chain": ("warn", 30, 10, 300), "waste": ("warn", 10, 30, 600),
    "surface": ("warn", 10, 30, 600), "other": ("warn", 5, 10, 180),
}
BUILTIN = ("restricted", "fall", "vehicle", "exit_blocked", "foreign")

DEFAULTS = {
    "grace": 2,                 # s a detection may flicker off without restarting the confirmation
    "down_ratio": 1.15,         # width / height of a person box above which the person is "down"
    "vehicle_distance": 0.10,   # normalized distance person <-> vehicle that counts as too close
    "vehicle_classes": ["car", "truck", "bus", "motorcycle", "forklift"],
    "forbidden_classes": ["cell phone", "bottle", "cup", "scissors", "remote"],
    "obstacle_classes": ["chair", "bench", "couch", "suitcase", "backpack", "handbag", "bicycle", "motorcycle",
                         "car", "truck", "potted plant", "bottle", "umbrella", "dining table"],
    "risk": {},                 # per-type overrides, e.g. {"fire": {"confirm": 1, "escalate": 30}}
    "keep_resolved": 8,
}


def point_in_poly(x, y, poly):
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi:
            inside = not inside
        j = i
    return inside


def centroid(poly):
    return (sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly))


class Zone:
    def __init__(self, cfg):
        self.id = str(cfg["id"])
        self.name = cfg.get("name", self.id)
        self.domain = cfg.get("domain") if cfg.get("domain") in ("hse", "quality") else "hse"
        self.poly = [tuple(p) for p in cfg["polygon"]]
        self.camera = cfg.get("camera")                # camera id; None = evaluated on every update (single-camera setups)
        self.watch = [w for w in (cfg.get("watch") or []) if w in catalog.RISKS]
        self.forbidden = cfg.get("forbidden")        # optional per-zone override of the forbidden objects
        self.center = centroid(self.poly)

    def has(self, box, anchor="center"):
        x1, y1, x2, y2 = box
        return point_in_poly((x1 + x2) / 2, y2 if anchor == "feet" else (y1 + y2) / 2, self.poly)


class Track:
    __slots__ = ("zone", "type", "seen_since", "last_seen", "opened", "id", "level", "escalated", "ack_by", "detail", "domain")

    def __init__(self, zone, typ, ts):
        self.zone, self.type, self.seen_since, self.last_seen = zone, typ, ts, ts
        self.opened = None
        self.id = None
        self.level = PROFILE.get(typ, PROFILE["other"])[0]
        self.escalated = False
        self.ack_by = None
        self.detail = None
        self.domain = catalog.domain_of(typ)


class RiskEngine:
    def __init__(self, zones, cfg=None, on_event=None, camera="CAM-01"):
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self.zones = [Zone(z) for z in zones]
        self.on_event = on_event
        self.camera = camera
        self.tracks: dict[tuple, Track] = {}
        self.events = deque(maxlen=200)
        self.resolved = deque(maxlen=self.cfg["keep_resolved"])
        self.now = 0.0
        self._day = None
        self._reset_day()

    # ----------------------------------------------------------------- rules
    def rule(self, typ):
        level, confirm, clear, escalate = PROFILE.get(typ, PROFILE["other"])
        o = (self.cfg.get("risk") or {}).get(typ) or {}
        return o.get("level", level), o.get("confirm", confirm), o.get("clear", clear), o.get("escalate", escalate)

    def _observe(self, typ, z, dets):
        """-> (present, detail) for one risk type in one zone."""
        c = self.cfg
        signals = [d for d in dets if d["cls"] == "risk:" + typ and z.has(d["box"])]
        label = ", ".join(sorted({d.get("label") or typ for d in signals})) or None
        if typ == "restricted":
            hit = [d for d in dets if d["cls"] == "person" and z.has(d["box"], "feet")]
            n = len(hit)
            return bool(signals or hit), (f"×{n}" if hit and not signals else label)
        if typ == "fall":
            hit = [d for d in dets if d["cls"] == "person" and z.has(d["box"]) and self._is_down(d)]
            return bool(signals or hit), label
        if typ == "vehicle":
            veh = [d for d in dets if d["cls"] in c["vehicle_classes"]]
            near = any(_dist(p["box"], v["box"]) <= c["vehicle_distance"] for p in dets if p["cls"] == "person" and z.has(p["box"], "feet")
                       for v in veh)
            return bool(signals or near), label
        if typ == "exit_blocked":
            hit = [d for d in dets if d["cls"] in c["obstacle_classes"] and z.has(d["box"], "feet")]
            return bool(signals or hit), (", ".join(sorted({d["cls"] for d in hit})) or label)
        if typ == "foreign":
            bad = set(z.forbidden if z.forbidden is not None else c["forbidden_classes"])
            hit = [d for d in dets if d["cls"] in bad and z.has(d["box"])]
            return bool(signals or hit), (", ".join(sorted({d["cls"] for d in hit})) or label)
        return bool(signals), label

    def _is_down(self, d):
        ar = d.get("ar")
        if ar is None:
            x1, y1, x2, y2 = d["box"]
            ar = (x2 - x1) / max(1e-6, y2 - y1)
        return ar >= self.cfg["down_ratio"]

    # ------------------------------------------------------------------ main
    def update(self, ts, dets, camera=None):
        self.now = ts
        self._roll_day(ts)
        grace = self.cfg["grace"]
        for z in self.zones:
            if camera is not None and z.camera is not None and z.camera != camera:
                continue                                 # this zone belongs to another camera: it is judged on that camera's update
            for typ in z.watch:
                key = (z.id, typ)
                present, detail = self._observe(typ, z, dets)
                t = self.tracks.get(key)
                _, confirm, clear, escalate = self.rule(typ)
                if present:
                    if t is None:
                        t = self.tracks[key] = Track(z, typ, ts)
                        t.level = self.rule(typ)[0]
                    elif t.opened is None and ts - t.last_seen > grace:
                        t.seen_since = ts          # the detection was lost for too long: start confirming again
                    t.last_seen = ts
                    t.detail = detail or t.detail
                    if t.opened is None and ts - t.seen_since >= confirm:
                        self._open(t, ts)
                elif t is not None:
                    if t.opened is None:
                        if ts - t.last_seen > grace:
                            del self.tracks[key]
                    elif ts - t.last_seen >= clear:
                        self._close(key, t, ts)
        for t in self.tracks.values():
            if t.opened is not None and not t.escalated and t.ack_by is None:
                if ts - t.opened >= self.rule(t.type)[3]:
                    t.escalated = True
                    self._emit(ts, "escalated", t, seconds=ts - t.opened, notify="admin")

    def set_acks(self, acks):
        """acks: {risk_id: manager name} as returned by the platform. Stops escalation and credits the manager."""
        for t in self.tracks.values():
            if t.opened is not None and t.id in acks and t.ack_by is None:
                t.ack_by = acks[t.id] or "?"

    # ------------------------------------------------------------ life cycle
    def _open(self, t, ts):
        t.opened = ts
        t.id = f"{t.zone.id}-{t.type}-{int(ts)}"[:60]
        self.alerts += 1
        self._emit(ts, "detected", t, notify=t.domain)

    def _close(self, key, t, ts):
        secs = ts - t.opened
        self.n_resolved += 1
        self.secs_resolved += secs
        self.resolved.appendleft({"domain": t.domain, "type": t.type, "zone": t.zone.name, "seconds": round(secs, 1), "responder": t.ack_by})
        self._emit(ts, "resolved", t, seconds=secs, responder=t.ack_by)
        del self.tracks[key]

    def _emit(self, ts, typ, t, seconds=0.0, notify=None, responder=None):
        ev = {"ts": ts, "type": typ, "domain": t.domain, "risk_type": t.type, "level": t.level, "zone": t.zone.name, "zone_id": t.zone.id,
              "responder": responder, "seconds": round(seconds, 1), "notify": notify, "ref": t.id, "detail": t.detail}
        self.events.append(ev)
        if self.on_event:
            self.on_event(ev)

    def _reset_day(self):
        self.alerts = self.n_resolved = 0
        self.secs_resolved = 0.0

    def _roll_day(self, ts):
        day = time.strftime("%Y-%m-%d", time.localtime(ts))
        if self._day is not None and day != self._day:
            self._reset_day()
        self._day = day

    # -------------------------------------------------------------- snapshot
    def snapshot(self, ts=None):
        ts = ts if ts is not None else self.now
        open_ = [t for t in self.tracks.values() if t.opened is not None]
        risks = [{"id": t.id, "domain": t.domain, "type": t.type, "zone": t.zone.name, "level": t.level, "seconds": round(ts - t.opened, 1),
                  "camera": t.zone.camera or self.camera, "detail": t.detail, "ack": t.ack_by is not None} for t in sorted(open_, key=lambda t: t.opened)]
        zones = []
        for z in self.zones:
            zr = [t for t in open_ if t.zone is z]
            level = "critical" if any(t.level == "critical" for t in zr) else "warn" if zr else "ok"
            zones.append({"id": z.id, "name": z.name, "domain": z.domain, "camera": z.camera, "state": "risk" if zr else "ok", "level": level,
                          "open": len(zr), "center": z.center, "polygon": z.poly})
        crit = sum(r["level"] == "critical" for r in risks)
        return {
            "now": ts, "zones": zones, "risks": risks, "resolved": list(self.resolved),
            "events": [{**e, "ts": int(e["ts"] * 1000)} for e in list(self.events)[-40:]],
            "kpi": {
                "open": len(risks), "hse_open": sum(r["domain"] == "hse" for r in risks), "quality_open": sum(r["domain"] == "quality" for r in risks),
                "critical": crit, "alerts": self.alerts, "resolved": self.n_resolved,
                "avg_response": round(self.secs_resolved / self.n_resolved, 1) if self.n_resolved else None,
                "longest_open": max([r["seconds"] for r in risks] + [0]),
            },
        }


def _dist(a, b):
    """Normalized distance between two boxes (0 when they touch or overlap)."""
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return max(dx, dy)
