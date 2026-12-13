"""Engine -> Veero platform publisher (ID + pairing code), tested against a fake server."""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from engine.cloud import Cloud  # noqa: E402
from engine.risks import RiskEngine  # noqa: E402
from fake_site import FakeSite  # noqa: E402

ZONES = [{"id": "A", "name": "Atelier", "domain": "hse", "polygon": [[0, 0], [.5, 0], [.5, .5], [0, .5]], "watch": ["fire"]}]


def snap():
    e = RiskEngine(ZONES, {"risk": {"fire": {"confirm": 0}}})
    e.update(1, [{"cls": "risk:fire", "conf": .9, "box": (.1, .1, .2, .2), "ar": 1}])
    s = e.snapshot()
    s["meta"] = {"mode": "demo", "speed": 20, "generated_at": time.time()}
    return s


def wait_for(cond, t=6):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


CODE = "ABCD-EFGH-JKLM"


def site():
    return FakeSite({"r1": {"name": "Oran Centre", "code": CODE}})


def test_register_state_and_events_reach_the_platform():
    fake = site()
    try:
        c = Cloud(fake.url, {"r1": CODE}, interval=0.3)
        assert c.register("r1", "Usine Oran")
        c.push_state("r1", "Usine Oran", snap())
        c.push_state("r1", "Usine Oran", snap())          # only the latest is kept per site
        c.push_event("r1", {"type": "detected", "domain": "hse", "risk_type": "fire", "level": "critical", "zone": "Atelier",
                            "ref": "A-fire-1", "responder": None, "seconds": 0, "notify": "hse", "detail": "not part of the contract"})
        assert wait_for(lambda: fake.state and fake.events)
        st = fake.state["r1"]
        assert st["state"]["zones"][0]["name"] == "Atelier" and st["state"]["risks"][0]["type"] == "fire"
        assert st["summary"]["name"] == "Usine Oran" and "health" in st["summary"] and st["summary"]["zones"][0]["domain"] == "hse"
        ev = fake.events[0]
        assert (ev["site_id"], ev["type"], ev["domain"], ev["risk_type"], ev["level"], ev["zone"], ev["ref"], ev["notify"]) == \
            ("r1", "detected", "hse", "fire", "critical", "Atelier", "A-fire-1", "hse")
        assert "detail" not in ev
        assert not any("site_id" in e for e in fake.raw_events)
    finally:
        fake.close()


def test_acknowledgements_come_back_with_the_state_answer():
    fake = site()
    fake.acks = [{"ref": "A-fire-1", "by": "Samir"}, {"ref": None, "by": "x"}]
    try:
        c = Cloud(fake.url, {"r1": CODE}, interval=0.2)
        c.push_state("r1", "U", snap())
        assert wait_for(lambda: c.acks.get("r1"))
        assert c.acks["r1"] == {"A-fire-1": "Samir"}
    finally:
        fake.close()


def test_register_deadlines_are_read_from_the_platform_and_a_dead_server_gives_an_empty_list():
    fake = site()
    fake.due = [{"id": "a1", "name": "Extincteur 12", "domain": "hse", "location": "Dépôt", "days": -3, "state": "expired"}]
    try:
        c = Cloud(fake.url, {"r1": CODE}, interval=5)
        assert c.due("r1")[0]["name"] == "Extincteur 12"
    finally:
        fake.close()
    assert Cloud("http://127.0.0.1:9", {"r1": CODE}, interval=5).due("r1") == []


def test_the_app_never_sends_or_needs_a_database_key():
    fake = site()
    try:
        c = Cloud(fake.url, CODE, interval=0.3)           # a single code works too
        assert c.register("r1", "R")
        c.push_state("r1", "R", snap())
        assert wait_for(lambda: fake.state)
        for op, body, headers in fake.requests:
            assert set(body) <= {"id", "code", "state", "summary", "events"}
            assert "apikey" not in {k.lower() for k in headers} and "authorization" not in {k.lower() for k in headers}
    finally:
        fake.close()


def test_wrong_code_or_dead_server_never_raises_and_events_are_retried():
    fake = site()
    try:
        c = Cloud(fake.url, {"r1": "WRONG-CODE-0000"}, interval=0.2)
        assert c.register("r1", "R") is False               # visible at startup, no crash
        assert c.refused is True
        c.push_event("r1", {"type": "resolved", "domain": "quality", "risk_type": "dirt", "zone": "Z", "seconds": 5})
        time.sleep(1.2)                                     # worker keeps running despite 401s
        assert c.sent_events == 0 and not fake.events
        c.codes["r1"] = CODE                                # administration gave the right code -> queued event is delivered
        assert wait_for(lambda: fake.events)
        assert c.refused is False
    finally:
        fake.close()
