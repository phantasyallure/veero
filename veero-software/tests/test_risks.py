"""The HSE & quality decision engine: confirmation, escalation, resolution, built-in rules, custom-model signals."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.risks import RiskEngine  # noqa: E402

Z = [
    {"id": "A", "name": "Atelier", "domain": "hse", "polygon": [[0, 0], [.5, 0], [.5, .5], [0, .5]],
     "watch": ["fire", "no_ppe", "restricted", "fall", "vehicle"]},
    {"id": "Q", "name": "Conditionnement", "domain": "quality", "polygon": [[.5, .5], [1, .5], [1, 1], [.5, 1]],
     "watch": ["dirt", "foreign", "hygiene_ppe"]},
    {"id": "X", "name": "Sortie nord", "domain": "hse", "polygon": [[.6, 0], [1, 0], [1, .3], [.6, .3]], "watch": ["exit_blocked"]},
]


def box(cx, cy, w=.04, h=.1):
    return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)


def det(cls, cx, cy, conf=.9, ar=None, **kw):
    b = box(cx, cy, **kw)
    return {"cls": cls, "conf": conf, "box": b, "ar": ar if ar is not None else (b[2] - b[0]) / (b[3] - b[1])}


def run(e, t0, t1, dets, step=1):
    for t in range(t0, t1, step):
        e.update(t, dets(t) if callable(dets) else dets)


def engine(cfg=None):
    ev = []
    return RiskEngine(Z, cfg, ev.append), ev


def kinds(ev):
    return [(x["type"], x["risk_type"]) for x in ev]


def test_a_risk_is_only_alerted_after_it_stays_visible_long_enough():
    e, ev = engine()
    run(e, 0, 1, [det("risk:fire", .2, .2)])
    run(e, 1, 6, [])                                   # one frame only: ghost, no alert
    assert ev == [] and e.snapshot()["kpi"]["open"] == 0
    run(e, 10, 14, [det("risk:fire", .2, .2)])         # fire needs 2 s
    d = [x for x in ev if x["type"] == "detected"]
    assert len(d) == 1 and d[0]["domain"] == "hse" and d[0]["level"] == "critical" and d[0]["notify"] == "hse"
    assert d[0]["zone"] == "Atelier" and d[0]["ref"].startswith("A-fire-")


def test_flicker_is_tolerated_but_a_long_gap_restarts_the_confirmation():
    e, ev = engine({"risk": {"no_ppe": {"confirm": 5}}})
    seen = lambda t: [det("risk:no_ppe", .2, .2)] if t not in (2, 3) else []   # 2 frames lost: gap of 3 s > grace
    run(e, 0, 7, seen)
    assert ev == []
    run(e, 7, 14, [det("risk:no_ppe", .2, .2)])
    assert kinds(ev) == [("detected", "no_ppe")]


def test_resolved_after_the_clearing_delay_with_duration_and_the_manager_who_took_it_in_charge():
    e, ev = engine()
    run(e, 0, 20, [det("risk:fire", .2, .2)])
    rid = e.snapshot()["risks"][0]["id"]
    e.set_acks({rid: "Samir"})
    assert e.snapshot()["risks"][0]["ack"] is True
    run(e, 20, 30, [])                                 # 15 s needed to clear fire
    assert e.snapshot()["kpi"]["open"] == 1          # still open: 10 s of absence is not enough for fire
    run(e, 30, 40, [])
    r = [x for x in ev if x["type"] == "resolved"]
    assert len(r) == 1 and r[0]["responder"] == "Samir" and 30 <= r[0]["seconds"] <= 36 and r[0]["ref"] == rid
    k = e.snapshot()["kpi"]
    assert k["open"] == 0 and k["resolved"] == 1 and k["alerts"] == 1 and 30 <= k["avg_response"] <= 36
    assert e.snapshot()["resolved"][0]["responder"] == "Samir"


def test_unattended_risk_is_escalated_to_the_administration_once_and_an_ack_prevents_it():
    e, ev = engine()
    run(e, 0, 100, [det("risk:fire", .2, .2)])         # critical: escalates after 60 s
    esc = [x for x in ev if x["type"] == "escalated"]
    assert len(esc) == 1 and esc[0]["notify"] == "admin" and 55 <= esc[0]["seconds"] <= 62
    e2, ev2 = engine()
    run(e2, 0, 10, [det("risk:fire", .2, .2)])
    e2.set_acks({e2.snapshot()["risks"][0]["id"]: "Samir"})
    run(e2, 10, 200, [det("risk:fire", .2, .2)])
    assert not [x for x in ev2 if x["type"] == "escalated"]


def test_zones_decide_domain_state_and_level():
    e, _ = engine()
    run(e, 0, 12, [det("risk:dirt", .7, .7), det("risk:fire", .2, .2)])
    s = e.snapshot()
    zs = {z["id"]: z for z in s["zones"]}
    assert (zs["A"]["state"], zs["A"]["level"]) == ("risk", "critical") and (zs["Q"]["state"], zs["Q"]["level"]) == ("risk", "warn")
    assert zs["X"]["state"] == "ok"
    assert (s["kpi"]["open"], s["kpi"]["hse_open"], s["kpi"]["quality_open"], s["kpi"]["critical"]) == (2, 1, 1, 1)
    assert {r["domain"] for r in s["risks"]} == {"hse", "quality"}
    assert not [r for r in s["risks"] if r["type"] == "dirt" and r["zone"] != "Conditionnement"]


def test_a_signal_outside_the_zone_or_for_a_type_not_watched_there_is_ignored():
    e, ev = engine()
    run(e, 0, 20, [det("risk:fire", .8, .8), det("risk:dirt", .2, .2)])   # fire in the quality zone, dirt in the hse zone
    assert ev == []


def test_person_in_a_restricted_zone_and_person_down():
    e, ev = engine()
    run(e, 0, 5, [det("person", .2, .2)])
    assert ("detected", "restricted") in kinds(ev)
    ev.clear()
    run(e, 5, 14, [det("person", .3, .3, ar=1.8, w=.12, h=.05)])      # lying: wide and flat
    assert ("detected", "fall") in kinds(ev) and [x["level"] for x in ev if x["risk_type"] == "fall"] == ["critical"]


def test_forklift_too_close_to_a_person_only():
    e, ev = engine()
    run(e, 0, 6, [det("person", .1, .2), det("truck", .35, .2, w=.12, h=.1)])   # 0.19 apart: not close
    assert not [x for x in ev if x["risk_type"] == "vehicle"]
    run(e, 6, 12, [det("person", .1, .2), det("truck", .17, .2, w=.12, h=.1)])  # touching
    assert ("detected", "vehicle") in kinds(ev)


def test_obstacle_in_front_of_an_exit_must_stay_for_30_seconds():
    e, ev = engine()
    run(e, 0, 25, [det("chair", .8, .15)])
    assert ev == []
    run(e, 25, 40, [det("chair", .8, .15)])
    d = [x for x in ev if x["type"] == "detected"]
    assert len(d) == 1 and d[0]["risk_type"] == "exit_blocked" and d[0]["detail"] == "chair"


def test_forbidden_object_in_a_food_zone_but_not_elsewhere():
    e, ev = engine()
    run(e, 0, 8, [det("cell phone", .7, .8), det("cell phone", .2, .2)])
    f = [x for x in ev if x["risk_type"] == "foreign"]
    assert len(f) == 1 and f[0]["zone"] == "Conditionnement" and f[0]["domain"] == "quality" and f[0]["notify"] == "quality"


def test_per_type_overrides_from_thresholds():
    e, ev = engine({"risk": {"fire": {"confirm": 0, "escalate": 5, "level": "warn"}}})
    run(e, 0, 8, [det("risk:fire", .2, .2)])
    assert kinds(ev)[:2] == [("detected", "fire"), ("escalated", "fire")] and ev[0]["level"] == "warn"


def test_counters_restart_on_a_new_day():
    e, _ = engine()
    run(e, 1_700_000_000, 1_700_000_010, [det("risk:fire", .2, .2)])
    assert e.snapshot()["kpi"]["alerts"] == 1
    e.update(1_700_000_000 + 86400 * 2, [])
    assert e.snapshot()["kpi"]["alerts"] == 0


def test_with_several_cameras_a_zone_is_only_judged_on_its_own_camera():
    zones = [{"id": "A", "name": "Door", "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]], "watch": ["fire"], "camera": "CAM-01"},
             {"id": "B", "name": "Dock", "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]], "watch": ["fire"], "camera": "CAM-02"}]
    ev = []
    e = RiskEngine(zones, {"risk": {"fire": {"confirm": 0, "clear": 5}}}, ev.append)
    fire = [det("risk:fire", .5, .5)]
    for t in range(0, 6):
        e.update(t, fire, camera="CAM-01")           # fire seen by camera 1 only
        e.update(t, [], camera="CAM-02")             # camera 2 sees nothing, and must NOT clear or create anything for the other zone
    s = e.snapshot()
    assert [r["zone"] for r in s["risks"]] == ["Door"] and s["risks"][0]["camera"] == "CAM-01"
    assert {z["id"]: z["camera"] for z in s["zones"]} == {"A": "CAM-01", "B": "CAM-02"}
    for t in range(6, 14):                            # camera 2 keeps reporting nothing: the fire of camera 1 stays open
        e.update(t, [], camera="CAM-02")
    assert e.snapshot()["kpi"]["open"] == 1
    for t in range(14, 22):                           # camera 1 stops seeing it: now it resolves
        e.update(t, [], camera="CAM-01")
    assert e.snapshot()["kpi"]["open"] == 0 and [x["type"] for x in ev] == ["detected", "resolved"]
